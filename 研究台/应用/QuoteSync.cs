using MarketSync;
using System.Text.Json;

namespace XYResearch;

internal sealed record SyncState(bool Running, string Market, int Added, long Target, string Message);

// Only public GET routes for candles, marks and realized funding. Writes stay in the local overlay.
internal sealed class QuoteSync(MarketArchive archive, Action<string,FrameBook?> publish, CancellationToken stopping)
{
    const long M = Candle.Minute;
    internal const string Pair = "BTC-ETH-SWAP";
    internal static string[] Targets(string market) => market == Pair
        ? ["BTC-USDT-SWAP","ETH-USDT-SWAP"] : [MarketArchive.Validate(market)];
    static readonly int[] RetryDelaysMs = [300, 800, 1600];
    static readonly HttpClient Http = CreateHttpClient();

    static HttpClient CreateHttpClient()
    {
        var client = new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            PooledConnectionLifetime = TimeSpan.FromMinutes(5)
        }) { Timeout = TimeSpan.FromSeconds(15) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("XYResearch/"+typeof(QuoteSync).Assembly.GetName().Version!.ToString(3));
        return client;
    }

    internal static async Task<HttpResponseMessage> GetWithRetryAsync(HttpClient client, string url, CancellationToken token)
    {
        for (int attempt = 0; ; attempt++)
        {
            token.ThrowIfCancellationRequested();
            TimeSpan delay;
            try
            {
                var response = await client.GetAsync(url, token);
                int status = (int)response.StatusCode;
                if (status is 429 or 500 or 502 or 503 or 504)
                {
                    if (attempt < RetryDelaysMs.Length)
                    {
                        delay = response.Headers.RetryAfter?.Delta is { } delta && delta >= TimeSpan.Zero
                            ? TimeSpan.FromMilliseconds(Math.Min(delta.TotalMilliseconds, 5000))
                            : TimeSpan.FromMilliseconds(RetryDelaysMs[attempt]);
                        response.Dispose();
                    }
                    else
                    {
                        try
                        {
                            if (status == 429) throw new InvalidDataException("公开行情接口请求频繁，请稍后重试");
                            response.EnsureSuccessStatusCode();
                            return response;
                        }
                        catch
                        {
                            response.Dispose();
                            throw;
                        }
                    }
                }
                else
                {
                    try
                    {
                        response.EnsureSuccessStatusCode();
                        return response;
                    }
                    catch
                    {
                        response.Dispose();
                        throw;
                    }
                }
            }
            catch (HttpRequestException) when (attempt < RetryDelaysMs.Length && !token.IsCancellationRequested)
            {
                delay = TimeSpan.FromMilliseconds(RetryDelaysMs[attempt]);
            }
            catch (OperationCanceledException) when (attempt < RetryDelaysMs.Length && !token.IsCancellationRequested)
            {
                delay = TimeSpan.FromMilliseconds(RetryDelaysMs[attempt]);
            }
            await Task.Delay(delay, token);
        }
    }
    readonly object gate = new();
    CancellationTokenSource? active;
    volatile SyncState state = new(false,"",0,0,"未启动");
    internal SyncState State => state;

    internal SyncState Start(string market)
    {
        string[] targets = Targets(market);
        lock (gate)
        {
            if (state.Running) throw new ArgumentException("已有同步任务，请等待完成");
            active = CancellationTokenSource.CreateLinkedTokenSource(stopping);
            var running = new SyncState(true,market,0,FrameBook.Now,"正在核对本地分钟线");
            state = running;
            var source = active;
            _ = Task.Run(() => Update(running,targets,source));
            return running;
        }
    }

    internal void Stop() { lock(gate) active?.Cancel(); }

    async Task Update(SyncState job, string[] targets, CancellationTokenSource source)
    {
        int added=0;
        var token = source.Token;
        var notes = new List<string>();
        foreach (string id in targets)
        {
            if (token.IsCancellationRequested) { notes.Add("已停止，已补齐部分保留"); break; }
            string prefix=targets.Length>1 ? id[..3]+" " : "";
            int prior=added;
            FrameBook? check=null;
            void Progress(string message) => state=job with { Added=added, Message=prefix+message };
            try
            {
                Progress("正在核对本地分钟线");
                check=await UpdateMarket(id,job.Target,token,Progress,count=>added+=count);
                var supplemental=id.EndsWith("-SWAP",StringComparison.Ordinal)
                    ?await new SettlementSync(archive,Http).Update(id,check.End,token,Progress)
                    :"";
                notes.Add(prefix+(check.End==job.Target && check.Gaps.Length==0
                    ? $"已核对至 {TapeReport.Time(check.End)}，新增 {added-prior} 根"
                    : $"最后收盘 {TapeReport.Time(check.End)}，仍有缺口")+supplemental);
            }
            catch (OperationCanceledException) when(token.IsCancellationRequested)
            { notes.Add(prefix+"已停止，已补齐部分保留"); break; }
            catch (OperationCanceledException) { notes.Add(prefix+"行情接口超时，使用本地行情"); }
            catch (Exception e) { notes.Add(prefix+"同步未完成 · "+e.Message); }
            // Publish the exact verified snapshot, or discard an old snapshot after a partial write.
            finally { publish(id,check); }
        }
        lock(gate)
        {
            state=job with { Running=false, Message=string.Join(" ｜ ",notes), Added=added };
            source.Dispose();
            active=null;
        }
    }

    async Task<FrameBook> UpdateMarket(string id,long target,CancellationToken token,Action<string> progress,Action<int> add)
    {
        var info = archive.Info(id,target);
        var gaps = new List<MinuteGap>();
        if (info.Last != null)
        {
            var data = archive.Load(id,target,token);
            gaps.AddRange(data.Gaps);
            if (data.End < target) gaps.Add(new(data.End,target));
            if (gaps.Count==0) return data;
        }
        else
        {
            if (info.Problem != "暂无收盘行情") throw new InvalidDataException(info.Problem);
            gaps.Add(new(target-30*MarketArchive.Day,target));
        }
        foreach (var gap in gaps)
        {
            long start = gap.Start;
            while (start < gap.End)
            {
                token.ThrowIfCancellationRequested();
                progress("补齐 "+TapeReport.Time(start)+" 起的公开分钟线");
                long end = Math.Min(start+300*M,gap.End);
                var bars = new List<Candle>();
                foreach (var route in new[]{"candles","history-candles"})
                {
                    if (route=="candles" && target-start > 1200*M) continue;
                    var rows = await Fetch(route,id,start,end,token);
                    foreach (var bar in rows)
                    {
                        if (bar.Time != start + bars.Count*M) break;
                        bars.Add(bar);
                    }
                    if (bars.Count!=0) break;
                }
                if (bars.Count==0) throw new InvalidDataException(TapeReport.Time(start)+" 起尚无连续收盘，保留已有数据");
                token.ThrowIfCancellationRequested();
                archive.Append(id,bars,target);
                add(bars.Count);
                start += bars.Count*M;
                if (start<gap.End) await Task.Delay(160,token);
            }
        }
        return archive.Load(id,target,token);
    }

    static async Task<Candle[]> Fetch(string endpoint,string market,long start,long end,CancellationToken token)
    {
        string url=$"https://www.okx.com/api/v5/market/{endpoint}?instId={market}&bar=1m&limit=300&after={end}&before={start-M}";
        using var response=await GetWithRetryAsync(Http,url,token);
        using var json=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));
        var root=json.RootElement;
        if (root.GetProperty("code").GetString()!="0") throw new InvalidDataException("公开行情接口未返回成功状态");
        var rows=root.GetProperty("data").EnumerateArray()
            .Select(x=>Candle.FromOkx(x,market.EndsWith("-SWAP",StringComparison.Ordinal)))
            .Where(c=>c.Closed && c.Time>=start && c.Time<end).OrderBy(c=>c.Time).ToArray();
        if (rows.DistinctBy(c=>c.Time).Count()!=rows.Length) throw new InvalidDataException("接口返回重复分钟");
        return rows;
    }
}

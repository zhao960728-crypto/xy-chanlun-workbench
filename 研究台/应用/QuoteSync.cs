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
    static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
        { Timeout = TimeSpan.FromSeconds(15) };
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
        using var response=await Http.GetAsync(url,token);
        response.EnsureSuccessStatusCode();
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

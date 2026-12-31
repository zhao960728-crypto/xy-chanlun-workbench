using MarketSync;

namespace XYResearch;

internal sealed record PulseSync(long Through,int Added,string? Issue);
internal sealed record EnvironmentUpdate(long Through,int Added,string[] Updated,string[] Missing,long? FirstVisible,PulseSync Quarter);

// 同步由用户点击触发。只访问固定的公开地址，不上传回放位置、研究参数或本地行情。
internal sealed class EnvironmentSync(MarketArchive archive)
{
    static readonly HttpClient Http=new(new SocketsHttpHandler
    {
        AllowAutoRedirect=false,UseCookies=false,PooledConnectionLifetime=TimeSpan.FromMinutes(5),
        AutomaticDecompression=System.Net.DecompressionMethods.GZip|System.Net.DecompressionMethods.Deflate
    }){Timeout=TimeSpan.FromSeconds(14),MaxResponseContentBufferSize=3_000_000};
    static EnvironmentSync()=>
        Http.DefaultRequestHeaders.UserAgent.ParseAdd("XYResearch/"+typeof(EnvironmentSync).Assembly.GetName().Version!.ToString(3));

    readonly SemaphoreSlim gate=new(1,1);
    volatile MarketEnvironment? loaded;
    readonly object locker=new();
    internal MarketEnvironment Current
    {
        get { lock(locker) return loaded??=MarketEnvironment.Load(archive); }
    }
    internal void Invalidate(){lock(locker)loaded=null;}
    static bool Recoverable(Exception e)=>MarketEnvironment.IsDataError(e)||e is HttpRequestException or
        InvalidOperationException or OperationCanceledException or KeyNotFoundException or System.Text.RegularExpressions.RegexMatchTimeoutException;

    static async Task<string> Fetch(string url,CancellationToken ct)
    {
        using var res=await Http.GetAsync(url,ct);
        res.EnsureSuccessStatusCode();
        return await res.Content.ReadAsStringAsync(ct);
    }

    static async Task<(string Key,OutsideReading? Reading)> Outside(string key,CancellationToken token)
    {
        try
        {
            var now=DateTimeOffset.UtcNow;
            string url=key switch
            {
                "VIX"=>EnvironmentSources.Vix, "BROAD"=>EnvironmentSources.Broad,
                "FNG"=>EnvironmentSources.Mood, "US10Y"=>EnvironmentSources.Yield(now.Year),
                _=>throw new ArgumentException("外部指标未知")
            };
            bool newYear=key=="US10Y" && now.DayOfYear<10;
            string body;
            try{body=await Fetch(url,token);}
            catch(HttpRequestException ex) when(newYear && ex.StatusCode==System.Net.HttpStatusCode.NotFound)
            {body="Date,10 Yr\n";}
            long seen=(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()+Candle.Minute-1)/Candle.Minute*Candle.Minute;
            OutsideReading row;
            try
            {
                row=key switch
                {
                    "BROAD"=>EnvironmentSources.Dollar(body,seen),
                    "FNG"=>EnvironmentSources.Sentiment(body,seen),
                    _=>EnvironmentSources.Daily(key,body,seen)
                };
            }
            catch(InvalidDataException) when(newYear)
            {
                string prior=await Fetch(EnvironmentSources.Yield(now.Year-1),token);
                seen=(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()+Candle.Minute-1)/Candle.Minute*Candle.Minute;
                row=EnvironmentSources.Daily(key,body,seen,prior);
            }
            return (key,row);
        }
        catch(Exception e) when(Recoverable(e)){token.ThrowIfCancellationRequested();return (key,null);}
    }

    internal static async Task<List<MarketPoint>> ReadSeries(MarketEnvironment current,string key,bool oi,long until,
        CancellationToken token,Func<string,CancellationToken,Task<string>>? read=null)
    {
        long width=MarketEnvironment.Width;
        long prior=current.SeedEnd(oi);
        var records=new SortedDictionary<long,MarketPoint>();
        long cursor=until;
        for(int n=0;cursor>prior && n<50;n++)
        {
            token.ThrowIfCancellationRequested();
            while(cursor>prior && current.Has(key,oi,cursor))cursor-=width;
            if(cursor<=prior)break;
            string route=oi?$"rubik/stat/contracts/open-interest-history?instId={key}-USDT-SWAP&period=4H&limit=100&end={cursor}":
                $"market/history-candles?instId={key}-USDT&bar=4H&limit=300&after={cursor}";
            if(read==null)await Task.Delay(oi?520:160,token);
            var body=await (read??Fetch)("https://www.okx.com/api/v5/"+route,token);
            var points=EnvironmentSources.FourHours(body,key,oi,cursor);
            if(points.Length==0)break;
            foreach(var p in points)
            {
                if(p.Closed<=prior || current.Has(key,oi,p.Closed))continue;
                if(!records.TryAdd(p.Closed,p))throw new InvalidDataException("同步窗口重叠");
            }
            long next=points[0].Closed-width;
            if(next>=cursor)throw new InvalidDataException("同步未前进");
            cursor=next;
        }
        return records.Values.ToList();
    }

    // 一次补最近七天所需的连续数据，过旧的长缺口按页分批恢复。不得用五币填充六币记录。
    internal static async Task<PulseSync> UpdateQuarters(MarketArchive archive,long target,
        CancellationToken token,Func<string,CancellationToken,Task<string>>? read=null)
    {
        var current=PulseMarket.Load(archive,true);
        const long width=PulseMarket.Width;
        long cursor=target;
        var merged=new List<PulseQuarter>();
        for(int n=0;cursor>PulseMarket.SeedEnd && n<6;n++)
        {
            token.ThrowIfCancellationRequested();
            while(cursor>PulseMarket.SeedEnd && current.At(cursor)!=null)cursor-=width;
            if(cursor<=PulseMarket.SeedEnd)break;
            var pages=new List<Dictionary<long,(long Closed,decimal Price,decimal Turnover)>>();
            foreach(string symbol in PulseMarket.Symbols)
            {
                if(read==null)await Task.Delay(260,token);
                string url=$"https://www.okx.com/api/v5/market/history-candles?instId={symbol}-USDT&bar=15m&limit=300&after={cursor}";
                var page=EnvironmentSources.Quarters(await (read??Fetch)(url,token),cursor);
                if(page.Length==0)break;
                pages.Add(page.ToDictionary(p=>p.Closed));
            }
            if(pages.Count!=6)break;
            long oldest=pages.Max(p=>p.Keys.Min());
            for(long at=cursor;at>=oldest && at>PulseMarket.SeedEnd;at-=width)
            {
                if(current.At(at)!=null || pages.Any(p=>!p.ContainsKey(at)))continue;
                var values=pages.Select(p=>p[at]).ToArray();
                merged.Add(new(at,values.Select(v=>(double)v.Price).ToArray(),
                    (double)values.Take(2).Sum(v=>v.Turnover),(double)values.Skip(2).Sum(v=>v.Turnover)));
            }
            if(oldest>cursor)throw new InvalidDataException("六币同步未前进");
            cursor=oldest-width;
        }
        token.ThrowIfCancellationRequested();
        var result=merged.Count==0 ? current : new PulseMarket(current.Tail.Concat(merged).OrderBy(t=>t.Closed).ToArray());
        if(merged.Count>0)result.Save(archive);
        bool complete=Enumerable.Range(0,673).All(k=>result.At(target-k*width)!=null);
        return new(target,merged.Count,complete?null:"15 分钟六币未收齐，保留低频对照");
    }

    internal async Task<EnvironmentUpdate> Update(CancellationToken token)
    {
        if(!await gate.WaitAsync(0,token))throw new ArgumentException("市场环境正在更新");
        try
        {
            Directory.CreateDirectory(archive.Workspace);
            using var lease=new FileStream(EnvironmentTail.PathOf(archive)+".lock",FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
            var current=MarketEnvironment.Load(archive,true);
            long clock=FrameBook.Now;
            var latest=MarketEnvironment.CloseAt(clock);
            long quarter=FrameBook.Floor(clock,15);
            var changes=new List<string>();
            var missing=new List<string>();
            var prices=current.Tail.Spot.ToList();
            var oi=current.Tail.Interest.ToList();
            var outside=current.Tail.Outside.ToList();
            int added=0;
            long? visible=null;
            var tasks=MarketEnvironment.OutsideKeys.Select(k=>Outside(k,token)).ToArray();
            foreach(var (name,reading) in await Task.WhenAll(tasks))
            {
                if(reading==null){missing.Add(name);continue;}
                var prev=outside.Where(x=>x.Key==name).OrderBy(x=>x.Date).ThenBy(x=>x.Seen).LastOrDefault();
                if(prev!=null && (prev.Date>reading.Date || prev.Seen>reading.Seen)){missing.Add(name+" 数据回退");continue;}
                if(prev==null || (prev with {Seen=reading.Seen})!=reading)
                {
                    outside.Add(reading);
                    added++;
                    visible=Math.Max(visible??0,reading.Seen);
                }
                changes.Add(name);
            }
            foreach(bool positions in new[]{false,true})
            {
                foreach(string k in positions?MarketEnvironment.Core:MarketEnvironment.Coins)
                {
                    string name=k+(positions?" 持仓量":" 现货");
                    try
                    {
                        var points=await ReadSeries(current,k,positions,latest,token);
                        (positions?oi:prices).AddRange(points);
                        added+=points.Count;
                        var received=points.Select(x=>x.Closed).ToHashSet();
                        bool Known(long t)=>received.Contains(t) || current.Has(k,positions,t);
                        if(!Known(latest))missing.Add(name);
                        else if(Enumerable.Range(1,positions?6:42).Any(i=>!Known(latest-i*MarketEnvironment.Width)))
                            missing.Add(name+" 部分缺档");
                        else changes.Add(name);
                    }
                    catch(Exception e) when(Recoverable(e)){token.ThrowIfCancellationRequested();missing.Add(name);}
                }
            }
            token.ThrowIfCancellationRequested();
            var tail=new EnvironmentTail(prices.ToArray(),oi.ToArray(),outside.ToArray());
            _=new MarketEnvironment(archive,tail);
            if(added>0)
            {
                tail.Save(archive);
                // 后续六币请求可能取消，已完成的低频收盘仍应能及时读到。
                Invalidate();
            }
            PulseSync fast;
            try { fast=await UpdateQuarters(archive,quarter,token); }
            catch(Exception e) when(Recoverable(e))
            {
                token.ThrowIfCancellationRequested();
                fast=new(quarter,0,"15 分钟六币更新失败，保留原记录");
            }
            Invalidate();
            return new(latest,added,changes.ToArray(),missing.ToArray(),visible,fast);
        }
        finally{gate.Release();}
    }
}

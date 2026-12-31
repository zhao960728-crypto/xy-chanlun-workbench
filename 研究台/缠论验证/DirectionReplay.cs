using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using MarketSync;

// 独立研究入口。只通过本项目的公开 CSV 契约或固定仓库底本读取行情，不读桌面缓存。
internal static class DirectionReplay
{
    const int Tf=5;
    const long W=Tf*60_000;
    static long Utc(string d)=>new DateTimeOffset(DateTime.ParseExact(d,"yyyy-MM-dd",CultureInfo.InvariantCulture),
        TimeSpan.Zero).ToUnixTimeMilliseconds();
    static string Hash(string path)
    {
        using var f=File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(f));
    }

    // 单独从收盘底稿重建桌面输出。只读 OHLCV 与区间，不读取价格结果或命中标签。
    internal static void Board(string input,string output,bool background=false)
    {
        using var settings=JsonDocument.Parse(File.ReadAllBytes(Path.Combine(input,"design.json")));
        var cfg=settings.RootElement;
        if(cfg.GetProperty("direction").GetString()!=ChanPriceAlerts.Version || cfg.GetProperty("tf").GetInt32()!=Tf)
            throw new InvalidDataException("盘面对照需要本版本的五分钟底稿");
        long start=cfg.GetProperty("start").GetInt64(),end=cfg.GetProperty("end").GetInt64();
        if(Directory.Exists(output) && Directory.EnumerateFileSystemEntries(output).Any())
            throw new IOException("盘面对照请另选空目录");
        Directory.CreateDirectory(output);
        foreach(string market in MarketArchive.Markets)
        {
            var bars=new List<PriceBar>();
            Append(bars,Path.Combine(input,market[..3]+"_bars.csv"),5,start,end);
            var frame=new TimeFrame(market,5,bars.ToArray());
            var log=ChanPriceView.Read(frame,start,end)!;
            if(log.Notices.Any(x=>x.Seen>x.At || x.At>end || x.Trained>=x.At ||
                x.Formal && (x.Watch || x.Selected || x.Quick || x.Origin!=null)))
                throw new InvalidDataException("盘面事件时钟或分层有误");
            using var file=new FileStream(Path.Combine(output,market[..3]+".json"),FileMode.CreateNew);
            JsonSerializer.Serialize(file,log,new JsonSerializerOptions(JsonSerializerDefaults.Web));
            if(background)
            {
                using var context=new FileStream(Path.Combine(output,market[..3]+"_context.json"),FileMode.CreateNew);
                JsonSerializer.Serialize(context,ChanRegimes.Read(frame,log),new JsonSerializerOptions(JsonSerializerDefaults.Web));
                using var timing=new FileStream(Path.Combine(output,market[..3]+"_timing.json"),FileMode.CreateNew);
                JsonSerializer.Serialize(timing,ChanTiming.Read(frame,start,end),new JsonSerializerOptions(JsonSerializerDefaults.Web));
            }
            Console.WriteLine($"{market} 盘面事件 {log.Notices.Length}，方向观察 {log.Notices.Count(r=>r.Watch)}，正式同向 {log.Notices.Count(r=>r.Aligned)}");
        }
    }

    internal static void Run(string[] args)
    {
        if (args.Length!=4 || args[1] is not ("develop" or "replicate" or "december" or "2020-09-01" or "2024-01-01" or "2025-01-01" or "2025-08-18" or "2026-12-01" or "2026-12-26"))
            throw new ArgumentException("direction develop|replicate|december|2020-09-01|2024-01-01|2025-01-01|2025-08-18|2026-12-01|2026-12-26 本地或外部行情目录 新输出目录");
        string folder=Path.GetFullPath(args[3]);
        bool frozen=args[0]=="direction-frozen";
        if(Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
            throw new IOException("复算请另建输出目录");
        Directory.CreateDirectory(folder);
        var local=args[1] is "develop" or "replicate" or "december";
        string input=Path.TrimEndingDirectorySeparator(Path.GetFullPath(args[2]));
        string venue=local?"OKX":Path.GetFileName(input);
        if (venue is not ("OKX" or "Binance")) throw new ArgumentException("单一研究来源目录名须为 OKX 或 Binance");
        long end=args[1] switch { "develop"=>Replay.Lock,"replicate"=>Replay.End,"december"=>Utc("2026-12-26"),_=>Utc(args[1]) };
        string[] limits=args[1] switch {
            "2020-09-01"=>["2020-01-01","2020-09-01"],
            "2026-12-01"=>["2025-08-18","2026-12-01"],
            "2026-12-26"=>["2025-08-18","2026-12-01","2026-12-26"],
            _=>["2020-09-01","2024-01-01","2025-01-01","2025-08-18"]
        };
        long start=local?Replay.Start:Utc(limits[0]);
        var inputs=new List<object>();
        foreach(var market in MarketArchive.Markets)
        {
            string code=market[..3];
            TimeFrame f;
            if(local)
            {
                var a=new MarketArchive(input,Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
                var book=a.Load(market,end,default);
                if (book.Begin!=start || book.End!=end || book.Gaps.Length!=0)
                    throw new InvalidDataException(market+" 的仓库分钟序列有误");
                inputs.Add(new {market,minutes=book.Minutes.Length,sha256=book.Fingerprint(end)});
                f=book.Frame(Tf);
            }
            else
            {
                var bars=new List<PriceBar>();
                for(int i=1;i<limits.Length && Utc(limits[i])<=end;i++)
                {
                    var manifest=Path.Combine(input,$"manifest_{limits[i-1]}_{limits[i]}.json");
                    using var doc=JsonDocument.Parse(File.ReadAllBytes(manifest));
                    var m=doc.RootElement;
                    int unit=m.GetProperty("unit").GetInt32();
                    if(m.GetProperty("venue").GetString()!=venue || m.GetProperty("start").GetString()!=limits[i-1] ||
                       m.GetProperty("end").GetString()!=limits[i] || unit!=(venue=="OKX"?5:1))
                        throw new InvalidDataException("公开行情来源不符");
                    string name=$"{code}_{unit}m_{limits[i-1]}_{limits[i]}.csv";
                    var item=m.GetProperty("inputs").EnumerateArray().Single(x=>x.GetProperty("symbol").GetString()==code);
                    string file=Path.Combine(input,name);
                    string hash=Hash(file);
                    if(item.GetProperty("file").GetString()!=name || item.GetProperty("gaps").GetArrayLength()!=0 ||
                       item.GetProperty("count").GetInt32()!=(Utc(limits[i])-Utc(limits[i-1]))/(unit*60_000L) ||
                       !hash.Equals(item.GetProperty("sha256").GetString(),StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("需要连续公开行情且指纹匹配 "+name);
                    inputs.Add(new {market,name,sha256=hash,unit});
                    Append(bars,file,unit,Utc(limits[i-1]),Utc(limits[i]));
                }
                f=new TimeFrame(market,Tf,bars.ToArray());
            }
            if(f.Bars.Length!=(end-start)/W || f.Bars[0].Time!=start || f.Bars[^1].Time+W!=end)
                throw new InvalidDataException("不完整的五分钟序列");
            // 为复核只重建当初的五分钟输入，避免再复制与分型无关的全部策略试算。
            bool barsOnly=args[0]=="direction-bars";
            if(barsOnly){ExportBars(f,folder,false);continue;}
            Replay.Export(f,end,folder);
            ExportBars(f,folder,true);
            HtfExport.Write(f,folder);
            ExportScores(f,folder,frozen);
        }
        File.WriteAllText(Path.Combine(folder,"design.json"),JsonSerializer.Serialize(new {
            version=ChanAlerts.Version,direction=frozen?ChanPriceAlerts.FrozenVersion:ChanPriceAlerts.Version,mode=args[1],venue,inputs,start,end,tf=Tf,horizon=Replay.Horizon,
            clock="UTC ms. Only completed, contiguous price bars. Price test from next open, zero fees and slippage, no orders."
        },new JsonSerializerOptions{WriteIndented=true}));
    }

    static void ExportScores(TimeFrame f,string folder,bool frozen)
    {
        using var scores=new StreamWriter(Path.Combine(folder,f.Market[..3]+"_scores.csv"));
        scores.WriteLine("id,follow,version,at,quickAt,quickVersion,trainedThrough,samples,clearance,score,extension,released");
        int seen=0,sent=0;
        var watch=System.Diagnostics.Stopwatch.StartNew();
        foreach(var r in ChanPriceAlerts.Trace(f,frozen))
        {
            var p=r.Reading.Signal;
            if(r.TrainedThrough>=r.At || r.QuickAt>r.At || r.Reading.Source.ObservedAt>r.At)
                throw new InvalidDataException("方向时钟越界");
            scores.WriteLine($"{p.Id},{p.FollowLevel},{r.Reading.Source.Version},{r.At},{r.QuickAt},{r.QuickVersion},{r.TrainedThrough},{r.Samples},{r.Clearance},{r.Score},{(r.Extension?1:0)},{(r.Released?1:0)}");
            seen++;
            if(r.Released)sent++;
        }
        Console.WriteLine($"{f.Market} · 五分钟快验在途 {seen} · 方向首发 {sent} · 用时 {watch.Elapsed.TotalSeconds:F2}s");
    }

    // 流式聚合，避免为数百万分钟柱建立完整的指标数组。
    static void Append(List<PriceBar> bars,string path,int unit,long start,long end)
    {
        using var f=new StreamReader(path);
        if(f.ReadLine()!="open_ms,open,high,low,close,base_volume")throw new InvalidDataException("字段不符");
        long next=start;
        PriceBar bucket=default;
        while(f.ReadLine() is {} line)
        {
            var p=line.Split(',');
            if(p.Length!=6 || long.Parse(p[0])!=next || next>=end)throw new InvalidDataException("时序异常 "+next);
            decimal D(int i)=>decimal.Parse(p[i],NumberStyles.Float,CultureInfo.InvariantCulture);
            PriceBar b=new(next,D(1),D(2),D(3),D(4),D(5));
            if(b.Low<=0 || b.Low>Math.Min(b.Open,b.Close) || b.High<Math.Max(b.Open,b.Close) || b.Volume<0)
                throw new InvalidDataException("OHLCV 异常 "+next);
            bucket=next%W==0?b:bucket.Extend(b);
            next+=unit*60_000L;
            if(next%W==0)bars.Add(bucket);
        }
        if(next!=end)throw new InvalidDataException("文件提前结束");
    }

    static void ExportBars(TimeFrame f,string folder,bool contextNeeded)
    {
        using var bars=new StreamWriter(Path.Combine(folder,f.Market[..3]+"_bars.csv"));
        using var context=contextNeeded?new StreamWriter(Path.Combine(folder,f.Market[..3]+"_context.csv")):null;
        bars.WriteLine("open_ms,open,high,low,close,base_volume");
        context?.WriteLine("at,atr,rsi,adx,di,rv,ema20,ema50,ema200,macd,mid,outerLow,outerHigh");
        for(int i=0;i<f.Bars.Length;i++)
        {
            var b=f.Bars[i];
            bars.WriteLine($"{b.Time},{b.Open},{b.High},{b.Low},{b.Close},{b.Volume}");
            if(context==null)continue;
            var t=f.Indicators[i];
            long at=b.Time+W;
            var z=f.Structure.Center(at);
            if(z is { Interrupted:true } or { EndTime:not null })z=null;
            if(z?.ChangedAt>at || t.ClosedAt!=at)throw new InvalidDataException("时钟异常");
            context.WriteLine($"{at},{t.ATR},{t.Rsi14},{t.ADX},{t.PlusDI-t.MinusDI},{t.RelativeVolume},{t.Ema20},{t.Ema50},{t.Ema200},{f.Macd[i].Histogram},{z?.Midpoint},{z?.Range.Low},{z?.Range.High}");
        }
    }
}

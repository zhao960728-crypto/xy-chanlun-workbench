using MarketSync;
using System.IO.Compression;
using System.Text;
using System.Text.Json;

// 将实际桌面首报与未来兑现分开写列，供外部逐号核验。shift=0 经过桌面缓存。
internal static class CloseBoard
{
    const long M=Candle.Minute;
    internal static void Run(string[] args)
    {
        if(args.Length!=7 || args[2] is not ("BTC" or "ETH") || args[5].Length==0 || args[5].Any(c=>c<'0'||c>'4'))
            throw new ArgumentException("close-board 分钟清单.json BTC|ETH 开始毫秒 结束毫秒 起点串 新目录");
        var paths=JsonSerializer.Deserialize<string[]>(File.ReadAllBytes(args[1]))!;
        long begin=long.Parse(args[3]),end=long.Parse(args[4]);
        if(begin%(5*M)!=0 || end%M!=0 || end<=begin || paths.Length==0)throw new ArgumentException("无效时段");
        Directory.CreateDirectory(args[6]);
        var minutes=MinuteBoard.ReadMinutes(paths,begin,end);
        var data=new FrameBook(args[2]+"-USDT-SWAP",minutes);
        foreach(var ch in args[5])
        {
            Export(data,args[2],ch-'0',args[6],args[0]=="close-flow-board");
            GC.Collect();
        }
    }

    static void Export(FrameBook market,string coin,int shift,string home,bool withFlow)
    {
        CloseTrialLog log;
        CloseFlowPoint[]? flow=null;
        if(shift==0)
        {
            log=ChanCloseTrial.Read(market,market.Begin,market.End);
            if(withFlow)flow=market.CloseFlow;
        }
        else
        {
            var ticks=market.Minutes;
            var bars=new PriceBar[(ticks.Length-shift)/5];
            for(int i=0;i<bars.Length;i++)
            {
                int a=i*5+shift;
                var b=ticks[a];
                for(int j=1;j<5;j++)b=b.Extend(ticks[a+j]);
                bars[i]=b;
            }
            var f=new TimeFrame(market.Id,5,bars);
            var records=ChanCloseTrial.Build(market,f);
            log=ChanCloseTrial.Window(market,f,records,market.Begin,market.End);
            if(withFlow)flow=ChanCloseFlow.Build(ticks,records);
        }
        if(flow!=null)WriteFlow(Path.Combine(home,$"{shift}-{coin}-flow.csv.gz"),log,flow);
        var outcomes=log.Outcomes.ToDictionary(x=>x.Key);
        var paths=log.Paths.ToDictionary(x=>x.Key);
        using var file=new FileStream(Path.Combine(home,$"{shift}-{coin}.csv.gz"),FileMode.CreateNew,FileAccess.Write);
        using var gz=new GZipStream(file,CompressionLevel.Fastest);
        using var w=new StreamWriter(gz,new UTF8Encoding(false),65_536){NewLine="\n"};
        w.WriteLine("key,at,mainAt,seen,id,kind,side,follow,version,extreme,price,close,ready,quick,trial,last,formal,extension,used,standardHigh,standardLow,high,low,atr,distance,margin,volumeRatio,status,end,known,entry,finish");
        foreach(var r in log.Notices)
        {
            var m=r.Measures;
            var o=outcomes.GetValueOrDefault(r.Key);
            var p=paths.GetValueOrDefault(r.Key);
            w.WriteLine(string.Join(",",new object?[]{r.Key,r.At,r.MainAt,r.Seen,r.Id,r.Kind,r.Side,r.Follow,r.Version,
                r.Extreme,r.Price,r.Close,r.Ready?1:0,r.Quick?1:0,r.Trial?1:0,r.Last?1:0,r.Formal?1:0,r.Extension?1:0,
                m?.Used,m?.StandardHigh,m?.StandardLow,m?.High,m?.Low,m?.Atr,m?.Distance,m?.Margin,m?.VolumeRatio,
                o?.Status,o?.At,p?.At,p?.Entry,p?.Finish}));
        }
        Console.WriteLine($"{coin} {shift} 全部 {log.Notices.Length} 逐分 {log.Notices.Count(r=>r.Trial && !r.Quick)} 余一分钟 {log.Notices.Count(r=>r.Last && !r.Quick)}");
    }

    static void WriteFlow(string path,CloseTrialLog log,CloseFlowPoint[] values)
    {
        if(log.Notices.Length!=values.Length)throw new InvalidDataException("临收逐根数量不一致");
        using var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write);
        using var gz=new GZipStream(file,CompressionLevel.Fastest);
        using var w=new StreamWriter(gz,new UTF8Encoding(false),65_536){NewLine="\n"};
        w.WriteLine("key,at,include,shift,quarter,samples,first,last,score,t15,t60,t240,m15,m60,m240,volume,recent,brief,slow,activity");
        foreach(var r in log.Notices)
        {
            var v=values[r.Key];
            if(!r.Quick && !r.Trial)
            {
                if(v!=default)throw new InvalidDataException("非首报混入量价试算");
                continue;
            }
            var h=v.Reading;
            var m=h?.Measures;
            w.WriteLine(string.Join(",",new object?[]{r.Key,r.At,v.Include?1:0,h?.Shift,h?.Quarter,h?.Samples,
                h?.First,h?.Last,h?.Score,m?.Closed15,m?.Closed60,m?.Closed240,m?.Move15,m?.Move60,m?.Move240,
                m?.VolumeRatio,m?.RecentVolumeRatio,m?.Efficiency6,m?.Efficiency36,m?.Activity}));
        }
    }
}

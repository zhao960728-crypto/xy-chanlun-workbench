using MarketSync;
using System.Diagnostics;
using System.IO.Compression;
using System.Text;
using System.Text.Json;

// 不读取 Python 预测表。分钟从第一根开始重建，0 相位直接取面板使用的 FrameBook 缓存。
internal static class FlowBoard
{
    const long M=Candle.Minute;
    const long W=5*M;

    internal static void Run(string[] args)
    {
        if(args.Length!=7 || args[2] is not ("BTC" or "ETH") || args[5].Any(x=>x<'0' || x>'4'))
            throw new ArgumentException("flow-board 分钟清单.json BTC|ETH 开始毫秒 结束毫秒 起点串 新目录");
        var paths=JsonSerializer.Deserialize<string[]>(File.ReadAllBytes(args[1]))!;
        long start=long.Parse(args[3]),last=long.Parse(args[4]);
        if(start%W!=0 || last%M!=0 || last<=start || paths.Length==0 || args[5].Length==0)
            throw new ArgumentException("时间范围或输入无效");
        Directory.CreateDirectory(args[6]);
        var tape=MinuteBoard.ReadMinutes(paths,start,last);
        foreach(char ch in args[5])
        {
            Export(args[2],tape,ch-'0',args[6]);
            // 批量错相时及时交还上一市场的大数组，桌面端不走此入口。
            GC.Collect();
        }
    }

    static void Export(string coin,PriceBar[] tape,int shift,string folder)
    {
        var sw=Stopwatch.StartNew();
        string id=coin+"-USDT-SWAP";
        using var file=new FileStream(Path.Combine(folder,$"{shift}-{coin}.csv.gz"),FileMode.CreateNew,FileAccess.Write);
        using var gz=new GZipStream(file,CompressionLevel.Fastest);
        using var writer=new StreamWriter(gz,new UTF8Encoding(false),65_536){NewLine="\n"};
        writer.WriteLine("at,id,follow,version,extreme,price,side,formal,quarter,since,through,samples,score,limit,absolute,peer,n,right,low,high,selected,favorable,last,t15,t60,t240,m15,m60,m240,volume,recent,brief,slow,activity");
        int count=0;
        void Add(FlowReading r,string name,int follow,int version,long extreme,decimal price,int side,bool formal)
        {
            var h=r.Prior;
            var v=r.Measures;
            writer.WriteLine(string.Join(",",new object?[]{
                r.At,name,follow,version,extreme,price,side,formal?1:0,r.Quarter,r.Since,r.Through,r.Samples,
                r.Score,r.Limit,r.MarketBand,r.PeerBand,h?.Count,h?.Positive,h?.Low,h?.High,h?.InBand,h?.InBandPositive,
                h?.Last,v?.Closed15,v?.Closed60,v?.Closed240,v?.Move15,v?.Move60,v?.Move240,v?.VolumeRatio,
                v?.RecentVolumeRatio,v?.Efficiency6,v?.Efficiency36,v?.Activity}));
            count++;
        }
        if(shift==0)
        {
            var series=new FrameBook(id,tape);
            var frame=series.Frame(5);
            var log=ChanPriceView.Read(frame,series.Begin,frame.Bars[^1].Time+W)!;
            var data=ChanFlow.Read(series,log)!;
            var notices=log.Notices.ToDictionary(c=>c.Key);
            foreach(var row in data.Items)
            {
                var r=notices[row.Key];
                Add(row,r.Id,r.Follow,r.Version,r.Extreme,r.Price,r.Side,r.Formal);
            }
        }
        else
        {
            var bars=new PriceBar[(tape.Length-shift)/5];
            for(int i=0;i<bars.Length;i++)
            {
                int p=shift+5*i;
                var v=tape[p];
                for(int k=1;k<5;k++)v=v.Extend(tape[p+k]);
                bars[i]=v;
            }
            var f=new TimeFrame(id,5,bars);
            var items=ChanAlerts.Trace(f).Where(a=>a.Quick)
                .Select(a=>(Index:a.Reading.Index,Source:a.Reading.Source,Formal:false))
                .Concat(f.Structure.Changes(0,bars[^1].Time+W)
                .Where(r=>r.Phase==SignalPhase.Confirmed && r.Signal.Valid)
                .Select(r=>(Index:f.Visible(r.ObservedAt)-1,Source:r,Formal:true)))
                .OrderBy(x=>x.Index).ThenBy(x=>x.Formal).ToArray();
            if(items.Any(x=>x.Index<0 || x.Formal && bars[x.Index].Time+W!=x.Source.ObservedAt))
                throw new InvalidDataException("错相正式点没有对应的完整主柱");
            var signals=items.Select((x,k)=>new ChanFlow.Point(k,x.Index,x.Source.Signal.Side,
                x.Source.Signal.FollowLevel>0?4:x.Source.Signal.Kind,x.Formal)).ToArray();
            var readings=ChanFlow.Compute(bars,tape,signals,signals.Length);
            foreach(var row in readings)
            {
                var item=items[row!.Key];
                var s=item.Source.Signal;
                Add(row,s.Id,s.FollowLevel,item.Source.Version,s.ExtremeTime,s.Price,s.Side,item.Formal);
            }
        }
        Console.WriteLine($"{coin} {shift} 分钟 {tape.Length} 提示 {count} 耗时 {sw.Elapsed.TotalSeconds:F3}s");
    }
}

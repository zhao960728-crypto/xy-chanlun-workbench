using System.Globalization;
using System.Text;
using System.Text.Json;
using MarketSync;

// 分离当下的候选快照、正式点与事后处置，便于独立截断输入。原判断均由桌面内核产生。
internal static class RegimeReplay
{
    const long W = 300_000L;
    const string Header = "seq,index,at,id,kind,side,follow,version,seen,extreme,price,close,legStart,eligible,span,extending,opposite,crosses,move,wait,age,clearance,first,selected,firstSelected,quick,firstQuick,atr,adx,plusDI,minusDI,ema20,ema50,ema200,macd,visibleTail,rangeBased,priorExtreme,entryArea,exitArea,retraceRate,referencePrice,relatedTime,firstLegStart,firstConfirmedAt,retestLow,retestHigh,centerLow,centerHigh,centerStart,centerFormed,departureConfirmed,brokeOuter,departureDiverged,thirdRetraceRate,reversalThird,edgeBufferRatio,centerUnits,fromRecombined,outerEdge,momentumRatio,confluentSecond";
    static int? B(bool? b) => b.HasValue ? (b.Value ? 1 : 0) : null;
    static StreamWriter Create(string path) => new(new FileStream(path, FileMode.CreateNew, FileAccess.Write),
        new UTF8Encoding(false), 65536) { NewLine = "\n" };

    static PriceBar[] Load(string path, long until)
    {
        using var input = new StreamReader(path);
        if(input.ReadLine() != "open_ms,open,high,low,close,base_volume")
            throw new InvalidDataException("需要连续五分钟底稿");
        var bars = new List<PriceBar>();
        long next = 0;
        while((bars.Count==0 || next<until) && input.ReadLine() is {} line)
        {
            var data = line.Split(',');
            if(data.Length != 6)throw new InvalidDataException("行情字段不符");
            long at = long.Parse(data[0]);
            // 允许研究用的错开一分钟的完整五分桶，始终保留真实 UTC。
            if(at % 60_000L != 0 || bars.Count>0 && at!=next || at+W>until)
                throw new InvalidDataException("五分钟时间不连续");
            decimal Value(int i) => decimal.Parse(data[i], NumberStyles.Float, CultureInfo.InvariantCulture);
            var bar = new PriceBar(at,Value(1),Value(2),Value(3),Value(4),Value(5));
            if(bar.Low<=0 || bar.Low>Math.Min(bar.Open,bar.Close) || bar.High<Math.Max(bar.Open,bar.Close) || bar.Volume<0)
                throw new InvalidDataException("价量不符");
            bars.Add(bar);
            next = at+W;
        }
        if(bars.Count==0 || until!=long.MaxValue && next!=until)
            throw new InvalidDataException("行情未到指定截止时间");
        return bars.ToArray();
    }

    // 只累计从极值后开始且在本根收盘前可见的连续同向柱簇。
    static double Tail(TimeFrame f, int end, long extreme, int sign)
    {
        int i = f.Visible(extreme + W)-1;
        if(i<0 || i>end || f.Bars[i].Time!=extreme || f.Macd[i].Histogram*sign<=0)return 0;
        double sum=0;
        for(i++;i<=end;i++)
        {
            double x=f.Macd[i].Histogram*sign;
            if(x<=0)break;
            sum+=x;
        }
        return sum;
    }

    internal static void Export(string[] args)
    {
        if(args.Length is not (3 or 4))throw new ArgumentException("regime-stream BTC_bars.csv 新目录 [UTC截止毫秒]");
        var input = Path.GetFullPath(args[1]);
        var coin = Path.GetFileName(input) switch
        {
            "BTC_bars.csv"=>"BTC","ETH_bars.csv"=>"ETH",_=>throw new ArgumentException("未知合约或周期")
        };
        long until = args.Length==4 ? long.Parse(args[3]) : long.MaxValue;
        var bars = Load(input,until);
        var market = MarketArchive.Markets.Single(x=>x.StartsWith(coin+"-",StringComparison.Ordinal));
        var f = new TimeFrame(market,5,bars);
        long last = bars[^1].Time + W;
        string folder=Path.GetFullPath(args[2]);
        Directory.CreateDirectory(folder);
        string name=Path.Combine(folder,coin);
        string[] suffixes=[".csv","_outcomes.csv","_formal.csv",".ready"];
        if(suffixes.Any(s=>File.Exists(name+s)))throw new IOException("目标含同一合约，请使用新输出目录");
        int count=0, strict=0, first=0, early=0;
        using(var snapshots = Create(name+".csv"))
        using(var labels = Create(name+"_outcomes.csv"))
        using(var formal = Create(name+"_formal.csv"))
        {
            snapshots.WriteLine(Header);
            labels.WriteLine("seq,at,status,resolved");
            formal.WriteLine("at,id,kind,side,follow,version,extreme,price,close,legStart");
            foreach(var r in f.Structure.Changes(0,last))
            {
                if(r.Phase!=SignalPhase.Confirmed || !r.Signal.Valid)continue;
                var p=r.Signal;
                int i=f.Visible(r.ObservedAt)-1;
                if(i<0 || bars[i].Time+W!=r.ObservedAt)throw new InvalidDataException("正式时点错位");
                formal.WriteLine($"{r.ObservedAt},{p.Id},{p.Kind},{p.Side},{p.FollowLevel},{r.Version},{p.ExtremeTime},{p.Price},{bars[i].Close},{p.LegStart}");
                strict++;
            }
            foreach(var item in ChanAlerts.Trace(f))
            {
                var b=item.Reading;
                var p=b.Signal;
                var t=b.Turn;
                var h=f.Indicators[b.Index];
                var z=p.ThirdOrigin;
                if(b.At!=bars[b.Index].Time+W || b.Source.ObservedAt>b.At || p.ExtremeTime+W>b.At ||
                    h.ClosedAt!=b.At || p.FirstConfirmedAt>b.At || z?.CenterFormed>b.At || z?.DepartureConfirmed>b.At)
                    throw new InvalidDataException("候选时钟越界");
                object?[] fields = [
                    count,b.Index,b.At,p.Id,p.Kind,p.Side,p.FollowLevel,b.Source.Version,b.Source.ObservedAt,
                    p.ExtremeTime,p.Price,bars[b.Index].Close,p.LegStart,B(b.Eligible),t.Span,B(t.Extending),B(t.Opposite),
                    B(t.Crosses),b.Move,b.Wait,b.Age,t.Clearance,B(item.First),B(b.Selected),B(item.Selected),
                    B(b.Quick),B(item.Quick),h.ATR,h.ADX,h.PlusDI,h.MinusDI,h.Ema20,h.Ema50,h.Ema200,
                    f.Macd[b.Index].Histogram,Tail(f,b.Index,p.ExtremeTime,-p.Side),B(p.RangeBased),
                    p.PriorExtreme,p.EntryArea,p.ExitArea,p.RetraceRate,p.ReferencePrice,p.RelatedTime,
                    p.FirstLegStart,p.FirstConfirmedAt,p.RetestBand?.Low,p.RetestBand?.High,p.Center?.Low,p.Center?.High,
                    z?.CenterStart,z?.CenterFormed,z?.DepartureConfirmed,B(z?.BrokeOuter),B(z?.DepartureDiverged),
                    z?.RetraceRate,B(z?.ReversalThird),z?.EdgeBufferRatio,z?.CenterUnits,B(z?.FromRecombined),z?.OuterEdge,
                    z?.MomentumRatio,B(z?.ConfluentSecond)
                ];
                if(count==0 && fields.Length!=Header.Split(',').Length)throw new InvalidDataException("快照列有误");
                snapshots.WriteLine(string.Join(",",fields));
                var o=f.Structure.Outcome(b.Source,Math.Min(last,b.At+48*W));
                if(o.At<=b.At || o.At>last || o.At>b.At+48*W)throw new InvalidDataException("处置时钟越界");
                labels.WriteLine($"{count},{b.At},{o.Status},{o.At}");
                count++;
                if(item.First)first++;
                if(item.Quick)early++;
            }
        }
        string summary=JsonSerializer.Serialize(new {contract=market,version=ChanAlerts.Version,firstOpen=bars[0].Time,
            lastClose=last,bars=bars.Length,count,first,quick=early,formal=strict});
        using var done=Create(name+".ready");
        done.WriteLine(summary);
        Console.WriteLine(summary);
    }
}

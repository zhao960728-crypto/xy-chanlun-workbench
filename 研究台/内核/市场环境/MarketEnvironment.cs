namespace MarketSync;

// 现货横截面以四小时收盘为时钟。BTC、ETH 单列，统计广度时不再重复计数。
internal sealed record MarketBreadth(long Closed, double? Btc, double? Eth, int Up, int Flat, int Down,
    int Available, int? Regime, int Direction, string Label);
internal sealed record SpotReading(string Symbol, decimal? Close, double? Day, double? Week);
internal sealed record FundingReading(string Symbol, long? At, decimal? Rate);
internal sealed record InterestReading(string Symbol, long Closed, decimal? Coins, double? Day);
internal sealed record OutsideReading(string Key, long Date, long PriorDate, long? Release, long Seen,
    decimal Value, decimal Prior);
internal sealed record RegimeStudy(int Total, int Known, int Matched, int Clocks, int Upper, int Inside, int Lower,
    int Reversed, int[] Indices, double? P10, double? P90);
internal sealed record EnvironmentReading(string Version, long At, MarketBreadth Breadth, SpotReading[] Spot,
    FundingReading[] Funding, InterestReading[] Interest, OutsideReading[] Outside, RegimeStudy? Comparable,
    string? Issue);

internal sealed partial class MarketEnvironment
{
    internal const string Version="environment-1.0";
    internal const long Width=240*Candle.Minute, Day=MarketArchive.Day;
    internal static readonly string[] Coins=["BTC","ETH","SOL","XRP","DOGE","ADA","LINK","AVAX","LTC","BCH"];
    internal static readonly string[] Core=Coins[..2];
    internal static readonly string[] OutsideKeys=["VIX","US10Y","BROAD","FNG"];
    static readonly Lazy<MarketPoint[]> SeedPrices=new(()=>Seed("okx-spot4h.csv",Coins));
    static readonly Lazy<MarketPoint[]> SeedInterest=new(()=>Seed("okx-oi4h.csv",Core));
    readonly Dictionary<string,SortedDictionary<long,decimal>> spot=new(),interest=new();
    readonly Dictionary<string,FundingReading[]> funding=new();
    readonly Dictionary<long,MarketBreadth> breadth=new();
    readonly OutsideReading[] observations;
    readonly string? issue;
    internal readonly EnvironmentTail Tail;

    internal static long CloseAt(long at)=>at/Width*Width;
    static double? Change(SortedDictionary<long,decimal> data,long t,long span)
    {
        return data.TryGetValue(t,out decimal price) && data.TryGetValue(t-span,out decimal prior)
            ? (double)(price/prior-1) : null;
    }

    internal static MarketBreadth Describe(long t, double? btc, double? eth, double?[] others)
    {
        int up=others.Count(v=>v>0),down=others.Count(v=>v<0),flat=others.Count(v=>v==0);
        int count=up+down+flat;
        if (count!=8 || btc==null || eth==null)
            return new(t,btc,eth,up,flat,down,count,null,0,"现货样本不全");
        int pair=btc>0&&eth>0?1:btc<0&&eth<0?-1:0;
        int spread=up>=6?1:down>=6?-1:0;
        int direction=pair*spread<0 ? 0 : pair;
        string label=(pair,spread) switch
        {
            (1,1)=>"大盘普涨", (-1,-1)=>"大盘普跌",
            (1,-1)=>"双币涨，广度偏弱", (-1,1)=>"双币跌，广度偏强",
            (1,0)=>"双币偏强", (-1,0)=>"双币偏弱",
            (0,1)=>"双币分化，多数上涨", (0,-1)=>"双币分化，多数下跌",
            _=>"大盘方向分化"
        };
        return new(t,btc,eth,up,flat,down,count,(pair+1)*3+spread+1,direction,label);
    }

    MarketBreadth Compute(long t)=>Describe(t,Change(spot["BTC"],t,Day),Change(spot["ETH"],t,Day),
        Coins.Skip(2).Select(k=>Change(spot[k],t,Day)).ToArray());

    internal MarketBreadth Badge(long at)
    {
        long t=CloseAt(at);
        return breadth.TryGetValue(t,out var b)?b:new(t,null,null,0,0,0,0,null,0,"大盘收盘缺失");
    }

    // 在已经选定的窗口上二次分组，保持原有推演、参数和样本排序不变。
    RegimeStudy? SameGroup(MarketBreadth current,Projection p,decimal price,double atr)
    {
        if (current.Regime==null) return null;
        var items=p.Samples.Select((s,i)=>(s,i,b:Badge(s.Start))).ToArray();
        var subset=items.Where(x=>x.b.Regime==current.Regime).ToArray();
        var ends=subset.Select(x=>x.s.Steps[^1]).Order().ToArray();
        bool enough=p.Warning==null && ends.Length>=p.Minimum;
        double? Level(double q)=>enough ? (double)price+atr*PathStudy.Quantile(ends,q):null;
        double? lo=Level(.1);
        return new(items.Length,items.Count(x=>x.b.Regime!=null),subset.Length,subset.Select(x=>x.b.Closed).Distinct().Count(),
            subset.Count(x=>x.s.First>0),subset.Count(x=>x.s.First==0),subset.Count(x=>x.s.First<0),
            subset.Count(x=>x.s.Reset!=null),subset.Select(x=>x.i).ToArray(),
            lo>0?lo:null,lo>0?Level(.9):null);
    }

    // 只认该时钟以前已经在本机收到的快照。每项独立过期，日历日期不能代替已知时间。
    internal static bool Available(OutsideReading x,long at) =>
        x.Seen<=at && x.Date<=x.Seen && (x.Release==null || x.Release<=x.Seen) &&
        at-x.Date <= (x.Key switch {"BROAD"=>13, "FNG"=>2, _=>6})*Day;

    internal EnvironmentReading Read(long at, Projection? projection=null, decimal price=0, double atr=0)
    {
        var b=Badge(at);
        long t=b.Closed;
        decimal? Value(SortedDictionary<long,decimal> a)=>a.TryGetValue(t,out var v)?v:null;
        var assets=Coins.Select(k=>new SpotReading(k,Value(spot[k]),Change(spot[k],t,Day),Change(spot[k],t,7*Day))).ToArray();
        var positions=Core.Select(k=>new InterestReading(k,t,Value(interest[k]),Change(interest[k],t,Day))).ToArray();
        var charges=Core.Select(k=>funding[k].LastOrDefault(x=>x.At<at && x.At>=at-8*60*Candle.Minute)
                ?? new FundingReading(k,null,null)).ToArray();
        var outside=observations.Where(x=>Available(x,at)).GroupBy(x=>x.Key)
            .Select(g=>g.OrderBy(x=>x.Date).ThenBy(x=>x.Seen).Last()).OrderBy(x=>x.Key,StringComparer.Ordinal).ToArray();
        return new(Version,at,b,assets,charges,positions,outside,
            projection==null?null:SameGroup(b,projection,price,atr),issue);
    }
}

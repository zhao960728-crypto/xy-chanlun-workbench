using System.Globalization;
using System.Text.Json.Serialization;

namespace MarketSync;

// 五分钟主结构外，逐个已收分钟独立试算反转和收盘越界。时间不能回填到前一根主柱。
internal sealed record MinuteClock(ChanSnapshot First, ChanSnapshot Main, int MinuteIndex,
    long At, string Action, decimal? Peak=null, decimal? Edge=null);
internal sealed record MinuteNotice(int Key,long At,long Seen,string Id,string Name,int Side,int Kind,int Follow,
    int Version,long Extreme,decimal Price,decimal Close,bool Ready,string Action,long EarlyAt,int EarlyVersion,
    bool EarlyExtension,decimal EarlyClose,double EarlyAtr,long MainAt,decimal? Peak,decimal? Edge,
    decimal MinuteHigh,decimal MinuteLow)
{
    public string Plan { get; init; }="minute";
    [JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)]
    public decimal? StandardHigh { get; init; }
    [JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)]
    public decimal? StandardLow { get; init; }
    // 回放左缘可能只有已发出的分钟记录，行情仍按原快验之前的收盘计算。
    public string EarlyRegime { get; init; }="未预热";
}
internal sealed record DelayedPath(int Key,long At,decimal Entry,decimal Same,decimal Finish);
internal sealed record MinuteLog(string Version,MinuteNotice[] Notices,PriceOutcome[] Outcomes,
    PricePath[] Paths,DelayedPath[] Delayed);
internal sealed record MinuteOrigin(long At,string Id,string Name,int Side,int Follow,int Version,
    long Extreme,decimal Price,decimal Close,bool Extension,string Regime);
internal sealed record MinuteTape(MinuteOrigin[] Early,MinuteLog Clock,MinuteLog Edge);

internal static class ChanMinuteTiming
{
    internal const string Version="chan-minute-1.0";
    internal const string EdgeVersion="chan-edge-1.0";
    const int EdgeStart=int.MinValue/2;
    const long M=Candle.Minute;
    const long Day=86_400_000;

    sealed class Track(ChanSnapshot first,decimal atr)
    {
        internal readonly ChanSnapshot First=first;
        internal readonly decimal Atr=atr;
        internal long Last=first.At;
        internal bool Active=true;
        internal decimal Peak,Edge;
    }

    // 买卖换成同向坐标后，峰值、前一分钟下沿、回落幅度在同一坐标中判断。
    internal static bool Reversed(decimal high,decimal close,decimal peak,decimal edge,decimal atr) =>
        high<peak && close<edge && 2*(peak-close)>=atr;

    // 买点由最后的上升标准柱向下回落，卖点镜像。标准柱取主钟收盘时的实际版本。
    // 新柱尚未收完，只对已收分钟逐次判断。碰到标准柱另一端会破坏严格高低关系。
    internal static int EdgeIndex(ChanSnapshot now,PriceBar[] bars,int start)
    {
        if(!now.Selected || now.Turn.Clearance<=0)return -1;
        bool buy=now.Signal.Side>0;
        var high=now.Turn.StandardHigh;
        var low=now.Turn.StandardLow;
        var price=now.Signal.Price;
        for(int j=1;j<5 && start+j<bars.Length;j++)
        {
            ref readonly var b=ref bars[start+j];
            if(b.Time+M!=now.At+j*M)break;
            if(buy ? b.Low<=price || b.High>=high : b.High>=price || b.Low<=low)break;
            if(buy ? b.Close<low : b.Close>high)return start+j;
        }
        return -1;
    }

    internal static MinuteClock[] Build(FrameBook market,bool boundary=false)
    {
        var frame=market.Frame(5);
        var bars=market.Minutes;
        Dictionary<(string Id,int Follow),Track> pending=[];
        List<MinuteClock> result=[];
        foreach(var x in frame.TraceAlerts)
        {
            var now=x.Reading;
            var s=now.Signal;
            var key=(s.Id,s.FollowLevel);
            var side=s.Side;
            Track p;
            if(x.Quick)
            {
                if(!now.Selected)
                {
                    result.Add(new(now,now,market.Cut(now.At)-1,now.At,"原生分型"));
                    continue;
                }
                var atr=decimal.Parse(frame.Indicators[now.Index].ATR.ToString("R",CultureInfo.InvariantCulture),
                    NumberStyles.Float,CultureInfo.InvariantCulture);
                p=new(now,atr);
                pending.Add(key,p);
            }
            else
            {
                if(!pending.TryGetValue(key,out var prior))continue;
                p=prior;
                var old=p.First;
                p.Active=p.Active && p.Last+frame.Width==now.At && now.Eligible &&
                    now.Source.Version==old.Source.Version && s.ExtremeTime==old.Signal.ExtremeTime &&
                    s.Price==old.Signal.Price;
                p.Last=now.At;
                if(!p.Active && !now.Quick)continue;
            }

            int start=market.Cut(now.At)-1;
            if(!p.Active || now.Turn.Opposite)
            {
                result.Add(new(p.First,now,start,now.At,p.Active?"延伸后分型":"重新达标"));
                pending.Remove(key);
                continue;
            }
            if(boundary)
            {
                int hit=EdgeIndex(now,bars,start);
                if(hit>=0)
                {
                    result.Add(new(p.First,now,hit,bars[hit].Time+M,"分钟收破"));
                    pending.Remove(key);
                }
                continue;
            }

            // j=0 是刚收的五分钟的末分，主钟已先复核。第 1 至 4 分钟只使用各自结束时的价。
            bool blocked=false;
            for(int j=0;j<5 && start+j<bars.Length;j++)
            {
                ref readonly var b=ref bars[start+j];
                if(b.Time+M!=now.At+j*M)break;
                decimal high=side>0?b.High:-b.Low, low=side>0?b.Low:-b.High;
                if(j==0 && x.Quick)
                {
                    p.Peak=high;
                    p.Edge=low;
                    continue;
                }
                bool touch=low<=side*s.Price;
                blocked=j>0 && (blocked || touch);
                if(!blocked && !touch && Reversed(high,side*b.Close,p.Peak,p.Edge,p.Atr))
                {
                    result.Add(new(p.First,now,start+j,b.Time+M,"分钟反转",side*p.Peak,side*p.Edge));
                    pending.Remove(key);
                    break;
                }
                p.Peak=Math.Max(p.Peak,high);
                p.Edge=low;
            }
        }
        return result.OrderBy(m=>m.At).ToArray();
    }

    internal static MinuteLog? Read(FrameBook data,long from,long through,PriceLog? quick,TimingLog? wait)
    {
        if(quick==null || wait==null)return null;
        return Window(data,from-ChanPriceView.Days90-48*FrameBook.Width(5),through,quick,wait);
    }

    internal static MinuteLog ReadEdge(FrameBook data,long from,long through) =>
        Window(data,from-ChanPriceView.Days90-48*FrameBook.Width(5),through,null,null,boundary:true);

    // 一分钟图按真实分钟截止，五分钟结构只推进到已完整收盘处。
    // 首报从五分钟独立账本取，不能用以后是否触发分钟反转来确定首报是否出现。
    internal static MinuteTape Tape(FrameBook data,long from,long through)
    {
        var cutoff=from-7*Day;
        var f=data.Frame(5);
        if(f.Bars.Length==0 || f.Bars[0].Time+f.Width>through)
            return new([],new(Version,[],[],[],[]),new(EdgeVersion,[],[],[],[]));
        var items=f.Alerts;
        int lo=HistoryIndex.After(items,cutoff,v=>v.At),hi=HistoryIndex.After(items,through,v=>v.At);
        List<MinuteOrigin> early=[];
        for(int j=lo;j<hi;j++)
        {
            var x=items[j];
            if(!x.Quick)continue;
            var r=x.Reading;
            var s=r.Signal;
            early.Add(new(r.At,s.Id,s.Name,s.Side,s.FollowLevel,r.Source.Version,s.ExtremeTime,s.Price,
                f.Bars[r.Index].Close,r.Selected,ChanRegimes.Before(f,r.Index,j).Regime));
        }
        return new(early.ToArray(),Window(data,cutoff,through,null,null),
            Window(data,cutoff,through,null,null,boundary:true));
    }

    static MinuteLog Window(FrameBook data,long cutoff,long through,PriceLog? quick,TimingLog? wait,bool boundary=false)
    {
        var f=data.Frame(5);
        var bars=data.Minutes;
        var items=boundary?data.EdgeClocks:data.MinuteClocks;
        int lo=HistoryIndex.After(items,cutoff,v=>v.At),hi=HistoryIndex.After(items,through,v=>v.At);
        var notices=new MinuteNotice[hi-lo];
        List<PriceOutcome> outcomes=[];
        List<PricePath> paths=[];
        List<DelayedPath> delayed=[];
        void Late(int key,long at,int i)
        {
            if(at+32*M>through || i+32>=bars.Length || bars[i+32].Time+M!=at+32*M)return;
            delayed.Add(new(key,at+32*M,bars[i+3].Open,bars[i+30].Close,bars[i+32].Close));
        }
        // Q 的键非负，分档和纯等从 -1 递减。两个分钟方案分别使用独立的负数区间。
        if(quick!=null)
            foreach(var r in quick.Notices)
                if(r.Quick)Late(r.Key,r.At,data.Cut(r.At)-1);
        if(wait!=null)
            foreach(var r in wait.Notices)Late(r.Key,r.At,data.Cut(r.At)-1);
        for(int j=lo;j<hi;j++)
        {
            var x=items[j];
            var main=x.Main;
            var s=main.Signal;
            var first=x.First;
            int i=x.MinuteIndex,key=(boundary?EdgeStart:int.MinValue)+j;
            var b=bars[i];
            long begin=f.Bars[main.Index+1-f.Indicators[main.Index].Count].Time+f.Width;
            bool ready=(x.At/Day+3)/7-(begin/Day+3)/7>=ChanPriceModel.MinGroups;
            notices[j-lo]=new(key,x.At,main.Source.ObservedAt,s.Id,s.Name,s.Side,s.Kind,s.FollowLevel,
                main.Source.Version,s.ExtremeTime,s.Price,b.Close,ready,x.Action,first.At,first.Source.Version,
                first.Selected,f.Bars[first.Index].Close,f.Indicators[first.Index].ATR,
                main.At,x.Peak,x.Edge,b.High,b.Low)
                {
                    EarlyRegime=ChanRegimes.Before(f,first.Index,key).Regime,
                    Plan=boundary?"edge":"minute",
                    StandardHigh=boundary && x.At>main.At?main.Turn.StandardHigh:null,
                    StandardLow=boundary && x.At>main.At?main.Turn.StandardLow:null
                };
            var resolution=f.Structure.Outcome(main.Source,Math.Min(through,x.At+240*M));
            if(resolution.At is long t)
            {
                if(t<=x.At)throw new InvalidDataException("分钟预报不能晚于原版处置");
                outcomes.Add(new(key,t,resolution.Status,resolution.Note));
            }
            if(x.At+30*M<=through && i+30<bars.Length && bars[i+30].Time+M==x.At+30*M)
            {
                decimal entry=bars[i+1].Open,finish=bars[i+30].Close;
                paths.Add(new(key,x.At+30*M,entry,finish,(finish/entry-1)*s.Side));
            }
            Late(key,x.At,i);
        }
        return new(boundary?EdgeVersion:Version,notices,outcomes.OrderBy(v=>v.At).ToArray(),paths.ToArray(),
            delayed.OrderBy(v=>v.At).ToArray());
    }
}

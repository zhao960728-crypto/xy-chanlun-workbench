namespace MarketSync;

// 临收第一条逐分机会才有量价读数。即便未通过，也留在判定明细中。
// Samples 只计实际进入本期训练区间的普通五分钟收盘，First / Last 是首尾样本时刻。
internal sealed record CloseDirection(int Shift,long Quarter,int Samples,long? First,long? Last,
    double? Score,FlowMeasures? Measures);
internal readonly record struct CloseFlowPoint(bool Include,CloseDirection? Reading);
internal sealed record CloseFlowEntry(int Key,bool Include,CloseDirection? Reading);
internal sealed record CloseFlowLog(string Version,string Market,int Tf,long At,long Begin,
    CloseTrialLog Trial,CloseFlowEntry[] Items);

internal sealed partial class FrameBook
{
    CloseFlowPoint[]? closeFlow;
    object? closeFlowGate;
    internal CloseFlowPoint[] CloseFlow =>
        LazyInitializer.EnsureInitialized(ref closeFlow,ref closeFlowGate,()=>ChanCloseFlow.Build(Minutes,CloseEvents));
}

internal static class ChanCloseFlow
{
    internal const string Version="chan-close-flow-1.0";
    const long M=Candle.Minute,W=5*M;
    internal readonly record struct Point(int Key,long At,int Side);

    internal static CloseFlowLog Read(FrameBook market,int tf,long at)
    {
        if(tf is not (1 or 5))throw new ArgumentException("量价同向补报只用于一分钟和五分钟");
        market.Cut(at);
        if(tf==5 && (at%W!=0 || market.Frame(5).LastClosed(at)<0))
            throw new ArgumentException("请使用当前图中已完整收盘的时刻");
        var log=ChanCloseTrial.Window(market,market.Frame(5),market.CloseEvents,at-ChanPriceView.Days90,at);
        // 返回同一行情快照的原始读数与选择结果，以免切换方案时刚好更新了行情。
        var items=log.Notices.Where(r=>r.Quick || r.Trial).Select(r=>
        {
            var f=market.CloseFlow[r.Key];
            return new CloseFlowEntry(r.Key,f.Include,f.Reading);
        }).ToArray();
        return new(Version,market.Id,tf,at,market.Begin,log,items);
    }

    internal static CloseFlowPoint[] Build(PriceBar[] minutes,CloseEvent[] events)
    {
        var points=new List<Point>();
        for(int i=0;i<events.Length;i++)
        {
            var e=events[i];
            if(e.Trial && !e.Quick)points.Add(new(i,e.At,e.Source.Signal.Side));
        }
        var values=Compute(minutes,points,events.Length);
        Select(events,values);
        return values;
    }

    // 在全序列上按编号与跟随层取首次，避免左边界外已报过的提示在窗口内重发。
    // 量价不支持时继续等原快验。不会改走第四分钟重试或在失效后换用之后的原快验。
    internal static void Select(CloseEvent[] events,CloseFlowPoint[] values)
    {
        var sent=new HashSet<(string,int)>();
        for(int i=0;i<events.Length;i++)
        {
            var e=events[i];
            if(!e.Quick && !(e.Trial && values[i].Reading?.Score>0))continue;
            var p=e.Source.Signal;
            values[i]=values[i] with { Include=sent.Add((p.Id,p.FollowLevel)) };
        }
    }

    internal static CloseFlowPoint[] Compute(PriceBar[] minutes,IReadOnlyList<Point> points,int size)
    {
        var values=new CloseFlowPoint[size];
        var assigned=new HashSet<int>();
        foreach(var p in points)
            if((uint)p.Key>=(uint)size || !assigned.Add(p.Key) || p.Side is not (1 or -1) || p.At<=0 || p.At%M!=0)
                throw new InvalidDataException("临收方向索引无效");
        ParallelRun.ForEach(points.GroupBy(p=>(int)(p.At/M%5)), group =>
            ScorePhase(minutes,group.OrderBy(p=>p.At).ToArray(),group.Key,values));
        return values;
    }

    static CloseFlowPoint Cold(Point p,int shift) =>
        new(false,new(shift,ChanFlowFit.QuarterOf(p.At),0,null,null,null,null));

    static void ScorePhase(PriceBar[] minutes,Point[] points,int shift,CloseFlowPoint[] values)
    {
        long offset=shift*M,end=points[^1].At;
        int limit=HistoryIndex.After(minutes,end-M,m=>m.Time);
        var five=new PriceBar[limit/5];
        int n=0;
        // 按真实 UTC 起点合成截至本分钟的完整五分钟。首条行情可以从任意分钟开始。
        for(int i=0;i+5<=limit;)
        {
            var b=minutes[i];
            if(b.Time%W!=offset || minutes[i+4].Time!=b.Time+4*M){i++;continue;}
            int stop=i+5;
            while(++i<stop)b=b.Extend(minutes[i]);
            five[n++]=b;
        }
        int cursor=0;
        for(int first=0;first<n && cursor<points.Length;)
        {
            int stop=first+1;
            while(stop<n && five[stop].Time==five[stop-1].Time+W)stop++;
            int from=cursor;
            while(cursor<points.Length && points[cursor].At<=five[stop-1].Time+W)cursor++;
            if(cursor>from)Segment(five,minutes,first,stop,points,from,cursor,shift,values);
            first=stop;
        }
        for(;cursor<points.Length;cursor++)values[points[cursor].Key]=Cold(points[cursor],shift);
    }

    static void Segment(PriceBar[] five,PriceBar[] minutes,int first,int stop,Point[] points,int lo,int hi,
        int shift,CloseFlowPoint[] values)
    {
        long initial=five[first].Time+W;
        ChanFlowFeatures? data=null;
        ChanFlowFit? model=null;
        Span<double> x=stackalloc double[ChanFlowFeatures.Size];
        for(int j=lo;j<hi;j++)
        {
            var p=points[j];
            int i=checked((int)((p.At-initial)/W));
            if(i<ChanFlowFeatures.Warm)
            {
                values[p.Key]=Cold(p,shift);
                continue;
            }
            if(p.At!=five[first+i].Time+W)throw new InvalidDataException("临收方向与收盘不一致");
            data??=new ChanFlowFeatures(five,minutes,first,stop);
            model??=new ChanFlowFit(data,directionOnly:true);
            model.Advance(p.At);
            if(model.LastRow+ChanFlowFit.Guard>=model.Quarter || model.Quarter>p.At)
                throw new InvalidDataException("临收方向训练越界");
            data.Fill(i,x);
            var reading=new CloseDirection(shift,model.Quarter,model.Rows,model.FirstRow,model.LastRow,
                model.Score(x,p.Side),data.Describe(i,p.Side,x));
            values[p.Key]=new(false,reading);
        }
    }
}

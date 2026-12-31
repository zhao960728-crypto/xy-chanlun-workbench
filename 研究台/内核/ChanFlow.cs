namespace MarketSync;

// 分档只作观察。快验在首次发报收盘取数。正式按自身确认收盘重算。
// 不改原信号，不向盘面提供未来的达标、撤销与分层结果。
internal sealed record FlowPrior(int Count,int Positive,double? Low,double? High,
    int? InBand,int? InBandPositive,long? Last);
internal sealed record FlowReading(int Key,long At,long Quarter,long Since,long? Through,int Samples,
    double? Score,double? Limit,string MarketBand,string PeerBand,FlowMeasures? Measures,FlowPrior? Prior);
internal sealed record FlowLog(string Version,FlowReading[] Items);

internal static class ChanFlow
{
    internal const string Version="chan-flow-1.0";
    internal const int Minimum=60;
    internal const string Cold="未分档";
    internal readonly record struct Point(int Key,int Index,int Side,int Family,bool Formal);
    readonly record struct History(int Index,int Side,long At,double Score);
    readonly record struct Bucket(long Quarter,int Family,bool Formal);
    sealed record Cut(double Low,double High,FlowPrior[] Counts);
    static readonly string[] Names=["下档","中档","上档"];

    static int Band(double x,double low,double high)=>x>high?2:x<low?0:1;

    static Cut? Learn(ChanFlowFeatures data,ChanFlowFit model,List<History> past,out FlowPrior fallback)
    {
        // 读数来自它当年的拟合。只在本季度开始时给已经成熟的旧记录接价格。
        var records=past.Where(t=>t.At>=model.WindowStart && t.At+ChanFlowFit.Guard<model.Quarter).ToArray();
        int n=records.Length;
        fallback=new(n,0,null,null,null,null,n==0?null:records[^1].At);
        if(n==0)return null;
        var sorted=records.Select(r=>r.Score).Order().ToArray();
        double low=ChanFlowFit.Quantile(sorted,1.0/3),high=ChanFlowFit.Quantile(sorted,2.0/3);
        int[] count=new int[3],wins=new int[3];
        int all=0;
        foreach(var r in records)
        {
            int j=Band(r.Score,low,high);
            count[j]++;
            if(data.Label(r.Index)*r.Side>0){wins[j]++;all++;}
        }
        if(n<Minimum)
        {
            fallback=fallback with{Positive=all};
            return null;
        }
        FlowPrior[] fields=new FlowPrior[3];
        for(int i=0;i<3;i++)fields[i]=new(n,all,low,high,count[i],wins[i],records[^1].At);
        return new(low,high,fields);
    }

    internal static FlowReading?[] Build(FrameBook market)
    {
        var frame=market.Frame(5);
        var sources=frame.PriceSources;
        var points=new List<Point>();
        for(int k=0;k<sources.Length;k++)
        {
            ref readonly var item=ref sources[k];
            if(!item.Quick && !item.Formal)continue;
            var p=item.Version.Signal;
            points.Add(new(k,item.Index,p.Side,p.FollowLevel>0?4:p.Kind,item.Formal));
        }
        return Compute(frame.Bars,market.Minutes,points,sources.Length);
    }

    internal static FlowReading?[] Compute(PriceBar[] bars,PriceBar[] minutes,IReadOnlyList<Point> points,int size)
    {
        var values=new FlowReading?[size];
        int cursor=0;
        for(int begin=0;begin<bars.Length && cursor<points.Count;)
        {
            int end=begin+1;
            while(end<bars.Length && bars[end-1].Time+ChanFlowFeatures.W==bars[end].Time)end++;
            int lo=cursor;
            while(cursor<points.Count && points[cursor].Index<end)cursor++;
            if(cursor>lo)Segment(bars,minutes,begin,end,points,lo,cursor,values);
            begin=end;
        }
        if(cursor!=points.Count)throw new InvalidDataException("量价索引缺少收盘");
        return values;
    }

    static void Segment(PriceBar[] bars,PriceBar[] minutes,int begin,int end,IReadOnlyList<Point> points,
        int lo,int hi,FlowReading?[] results)
    {
        var data=new ChanFlowFeatures(bars,minutes,begin,end);
        var model=new ChanFlowFit(data);
        var history=new Dictionary<(int,bool),List<History>>();
        var groups=new Dictionary<Bucket,(Cut? Cut,FlowPrior Empty)>();
        Span<double> x=stackalloc double[ChanFlowFeatures.Size];
        for(int k=lo;k<hi;k++)
        {
            var p=points[k];
            int i=p.Index-begin;
            if(i<0 || (k>lo && points[k-1].Index>p.Index) || results[p.Key]!=null || Math.Abs(p.Side)!=1)
                throw new InvalidDataException("量价信号重复或倒序");
            long at=bars[p.Index].Time+ChanFlowFeatures.W;
            if(i<ChanFlowFeatures.Warm)
            {
                long q=ChanFlowFit.QuarterOf(at);
                results[p.Key]=new(p.Key,at,q,DateTimeOffset.FromUnixTimeMilliseconds(q).AddYears(-2).ToUnixTimeMilliseconds(),
                    null,0,null,null,Cold,Cold,null,null);
                continue;
            }
            model.Advance(at);
            data.Fill(i,x);
            double? s=model.Score(x,p.Side);
            string raw=Cold,relative=Cold;
            FlowPrior? prior=null;
            if(s is double score && model.Boundary is double boundary)
            {
                raw=Names[Band(score,-boundary,boundary)];
                var family=(p.Family,p.Formal);
                if(!history.TryGetValue(family,out var prev))history[family]=prev=[];
                var group=new Bucket(model.Quarter,p.Family,p.Formal);
                if(!groups.TryGetValue(group,out var lookup))
                {
                    var band=Learn(data,model,prev,out var limited);
                    groups[group]=lookup=(band,limited);
                }
                if(lookup.Cut is {} cut)
                {
                    int id=Band(score,cut.Low,cut.High);
                    relative=Names[id];
                    prior=cut.Counts[id];
                }
                else prior=lookup.Empty;
                prev.Add(new(i,p.Side,at,score));
            }
            results[p.Key]=new(p.Key,at,model.Quarter,model.WindowStart,model.Through,model.Rows,
                s,model.Boundary,raw,relative,data.Describe(i,p.Side,x),prior);
        }
    }

    internal static FlowLog? Read(FrameBook market,PriceLog? log)
    {
        if(log==null)return null;
        var events=log.Notices.Where(r=>r.Formal || r.Quick).Select(r=>
        {
            var value=market.Flow[r.Key];
            if(value==null || value.At!=r.At || value.Key!=r.Key || value.Through+ChanFlowFit.Guard>=value.Quarter ||
               value.Prior?.Last+ChanFlowFit.Guard>=value.Quarter)
                throw new InvalidDataException("量价记录和盘面收盘不一致");
            return value;
        }).ToArray();
        return new(Version,events);
    }
}

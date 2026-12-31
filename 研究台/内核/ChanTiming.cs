using System.Globalization;

namespace MarketSync;

// 研究对照。两套时钟以原快验为最早起点，原快验、原正式账本和策略没有指向此层的依赖。
internal sealed record TimingSource(ChanSnapshot Now,ChanSnapshot First,string Plan,string Action,int? Limit);
internal sealed record TimingNotice(int Key,long At,long Seen,string Id,string Name,int Side,int Kind,int Follow,
    int Version,long Extreme,decimal Price,decimal Close,bool Ready,string Plan,string Action,int? Limit,
    long EarlyAt,int EarlyVersion,bool EarlyExtension,decimal EarlyClose,double EarlyAtr);
internal sealed record TimingLog(string Version,TimingNotice[] Notices,PriceOutcome[] Outcomes,PricePath[] Paths);

internal static class ChanTiming
{
    internal const string Version="chan-timing-1.0";
    internal const string Tier="tier",Turn="turn";

    // 只读原快验之前的方向和原快验点型，等待期间不重分组。
    internal static int Limit(SignalEvent p,double? z)
    {
        if(z is not double value)return 0;
        var signed=p.Side*value;
        if(signed>=1)return p.FollowLevel>0?1:0;
        if(p.FollowLevel>0)return 2;
        if(p.Kind==2 || signed> -1)return 1;
        return 2;
    }

    sealed class Pending(ChanSnapshot first,int limit,bool tier)
    {
        internal readonly ChanSnapshot First=first;
        internal readonly int Limit=limit;
        internal bool TierDue=tier;
        internal long Previous=first.At;
        internal bool Continuous=true;
    }

    // Trace 依次交付每个已完成收盘内最后有效的版本，不能从后续处置记录提前判定是否等候。
    internal static TimingSource[] Build(TimeFrame f)
    {
        if(f.Period!=5)return [];
        var pending=new Dictionary<(string Id,int Follow),Pending>();
        var output=new List<TimingSource>();
        foreach(var x in f.TraceAlerts)
        {
            var now=x.Reading;
            var s=now.Signal;
            var key=(s.Id,s.FollowLevel);
            if(x.Quick)
            {
                if(!now.Selected)
                {
                    output.Add(new(now,now,Tier,"原生分型",0));
                    output.Add(new(now,now,Turn,"原生分型",null));
                    continue;
                }
                int cap=Limit(s,ChanRegimes.Before(f,now.Index,0).Z);
                if(cap==0)output.Add(new(now,now,Tier,"原生延伸",cap));
                pending.Add(key,new(now,cap,cap>0));
                continue;
            }
            if(!pending.TryGetValue(key,out var p))continue;
            var early=p.First;
            p.Continuous=p.Continuous && p.Previous+f.Width==now.At && now.Eligible &&
                now.Source.Version==early.Source.Version && s.ExtremeTime==early.Signal.ExtremeTime &&
                s.Price==early.Signal.Price;
            p.Previous=now.At;
            bool retry=!p.Continuous;
            if(retry && !now.Quick)continue;
            int lag=now.Index-early.Index;
            bool opp=now.Turn.Opposite;
            if(p.TierDue)
            {
                decimal atr=decimal.Parse(f.Indicators[early.Index].ATR.ToString("R",CultureInfo.InvariantCulture),
                    NumberStyles.Float,CultureInfo.InvariantCulture);
                bool fell=(f.Bars[early.Index].Close-f.Bars[now.Index].Close)*4*s.Side>=atr;
                string? cause=retry?"重新达标":opp?(lag==p.Limit?"分型与到期同根":"延伸后分型"):
                    lag>=p.Limit?"到期":fell?"幅度回落":null;
                if(cause!=null)
                {
                    output.Add(new(now,early,Tier,cause,p.Limit));
                    p.TierDue=false;
                }
            }
            if(retry || opp)
            {
                output.Add(new(now,early,Turn,retry?"重新达标":"延伸后分型",null));
                pending.Remove(key);
            }
        }
        return output.ToArray();
    }

    internal static TimingLog? Read(TimeFrame f,long from,long through)
    {
        if(f.Period!=5)return null;
        var raw=f.TimingSources;
        int lo=HistoryIndex.After(raw,from-ChanPriceView.Days90-48*f.Width,n=>n.Now.At);
        int hi=HistoryIndex.After(raw,through,n=>n.Now.At);
        var notices=new TimingNotice[hi-lo];
        List<PriceOutcome> events=[];
        List<PricePath> paths=[];
        for(int j=lo;j<hi;j++)
        {
            var src=raw[j];
            var x=src.Now;
            var first=src.First;
            int i=x.Index,key=-1-j;
            var s=x.Signal;
            var early=f.Bars[first.Index];
            long begin=f.Bars[i+1-f.Indicators[i].Count].Time+f.Width;
            const long day=86_400_000;
            bool ready=(x.At/day+3)/7-(begin/day+3)/7>=ChanPriceModel.MinGroups;
            notices[j-lo]=new(key,x.At,x.Source.ObservedAt,s.Id,s.Name,s.Side,s.Kind,s.FollowLevel,
                x.Source.Version,s.ExtremeTime,s.Price,f.Bars[i].Close,ready,src.Plan,src.Action,src.Limit,
                first.At,first.Source.Version,first.Selected,early.Close,f.Indicators[first.Index].ATR);
            var outcome=f.Structure.Outcome(x.Source,Math.Min(through,x.At+48*f.Width));
            if(outcome.At is long resolved)events.Add(new(key,resolved,outcome.Status,outcome.Note));
            const int n=ChanPriceModel.Horizon;
            long closeAt=x.At+n*f.Width;
            if(closeAt<=through && i+n<f.Bars.Length && f.Bars[i+n].Time+f.Width==closeAt)
            {
                decimal entry=f.Bars[i+1].Open,finish=f.Bars[i+n].Close;
                paths.Add(new(key,closeAt,entry,finish,(finish/entry-1)*s.Side));
            }
        }
        return new(Version,notices,events.OrderBy(v=>v.At).ToArray(),paths.ToArray());
    }
}

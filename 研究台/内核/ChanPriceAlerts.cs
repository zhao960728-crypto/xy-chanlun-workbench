namespace MarketSync;

internal readonly record struct PriceCheck(ChanSnapshot Reading,long QuickAt,int QuickVersion,
    long? TrainedThrough,int Samples,double Clearance,double? Score,bool Released)
{
    internal long At=>Reading.At;
    internal bool Immediate=>QuickAt==At;
    internal bool Extension=>Reading.Selected;
}

internal static class ChanPriceAlerts
{
    internal const string Version="chan-price-1.0.1",FrozenVersion="chan-price-1.0";
    internal const double MinimumClearance=.25;
    internal static bool Accept(double clearance,double? score,bool frozen=false)=>
        clearance>=MinimumClearance && double.IsFinite(clearance) && score is double z &&
        double.IsFinite(z) && (z>0 || frozen && z==0);

    // 跟随当根仍生效的快验条件。方向观察独立取首发，修订不能继承旧价或覆盖原先的时钟。
    internal static IEnumerable<PriceCheck> Trace(TimeFrame f,bool frozen=false)
    {
        if(f.Period!=5)yield break;
        var model=new ChanPriceModel(f,frozen);
        foreach(var item in Evaluate(f,ChanAlerts.Trace(f),model.Read,frozen))yield return item;
    }

    internal static IEnumerable<PriceCheck> Evaluate(TimeFrame f,IEnumerable<ChanAlert> events,
        Func<int,ChanPriceModel.Estimate?> forecast,bool frozen=false)
    {
        var origins=new Dictionary<(long Leg,int Kind,int Side,int Follow),(long At,int Version)>();
        var sent=new HashSet<(long Leg,int Kind,int Side,int Follow)>();
        foreach(var item in events)
        {
            var b=item.Reading;
            if(!b.Quick)continue;
            var p=b.Signal;
            var key=(p.LegStart??p.ExtremeTime,p.Kind,p.Side,p.FollowLevel);
            if(item.Quick)origins.Add(key,(b.At,b.Source.Version));
            var origin=origins[key];
            var prediction=forecast(b.Index);
            double? score=prediction?.Value*p.Side;
            double clearance=(double)b.Turn.Clearance/f.Indicators[b.Index].ATR;
            bool triggered=Accept(clearance,score,frozen) && sent.Add(key);
            yield return new(b,origin.At,origin.Version,prediction?.Through,prediction?.Samples??0,
                clearance,score,triggered);
        }
    }
}

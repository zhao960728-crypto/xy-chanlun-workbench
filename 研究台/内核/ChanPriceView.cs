namespace MarketSync;

internal readonly record struct PriceSource(int Index,SignalRevision Version,bool Selected,bool Quick,
    bool Formal,PriceCheck? Check,ChanPriceModel.Estimate? FormalScore=null,long? PriorTurn=null);
internal sealed record PriceNotice(int Key,long At,long Seen,string Id,string Name,int Side,int Kind,int Follow,
    int Version,long Extreme,decimal Price,decimal Close,bool Selected,bool Quick,bool Watch,bool Formal,
    bool Ready,bool? Extension,long? Origin,int? OriginVersion,double? Clearance,double? Score,long? Trained,int? Samples,
    ChanPriceModel.SplitScore? Split)
{
    public bool Aligned=>Formal && Score>0;
}
internal sealed record PriceOutcome(int Key,long At,string Status,string Reason);
internal sealed record PricePath(int Key,long At,decimal Entry,decimal Finish,decimal Move);
internal sealed record PriceLog(string Version,long First,PriceNotice[] Notices,PriceOutcome[] Outcomes,PricePath[] Paths)
{
    public string SplitVersion=>ChanPriceModel.SplitVersion;
}

internal static class ChanPriceView
{
    internal const long Days90=90*86_400_000L;

    // 只建一次时间索引。不同阶段同柱同版合并，正式点与预判始终分列。
    internal static PriceSource[] Build(TimeFrame f)
    {
        if(f.Period!=5)return [];
        // 合并需要取数的收盘时刻。正式点只在自身可见当根另作对照，不能继承预判的分数。
        // 分型形态可能早于幅度达标。只在本版首次快验上附当时已发生的形态，不能从后续版本回找。
        var prior=new Dictionary<(string Id,int Follow,int Version),long>();
        var firstTurn=new Dictionary<(int Index,SignalRevision Source),long>();
        var active=new List<ChanAlert>();
        foreach(var x in f.TraceAlerts)
        {
            var b=x.Reading;
            if(b.Eligible && b.Turn.Opposite)
            {
                var key=(b.Signal.Id,b.Signal.FollowLevel,b.Source.Version);
                if(!b.Quick)prior.TryAdd(key,b.At);
                if(x.Quick && !b.Selected && prior.TryGetValue(key,out long at) && at<b.At)
                    firstTurn.Add((b.Index,b.Source),at);
            }
            if(b.Quick)active.Add(x);
        }
        var candidates=active.ToArray();
        var strict=f.Structure.Changes(0,long.MaxValue)
            .Where(r=>r.Phase==SignalPhase.Confirmed && r.Signal.Valid)
            .Select(r=>(Index:f.LastClosed(r.ObservedAt),Revision:r)).ToArray();
        if(strict.Any(x=>x.Index<0))throw new InvalidDataException("正式确认缺少收盘");
        var model=new ChanPriceModel(f,withSplit:true);
        var predictions=candidates.Select(x=>x.Reading.Index).Concat(strict.Select(x=>x.Index))
            .Distinct().Order().ToDictionary(i=>i,model.Read);
        var cues=ChanPriceAlerts.Evaluate(f,candidates,i=>predictions[i]).Where(c=>c.Immediate || c.Released)
            .ToDictionary(c=>(c.Reading.Index,c.Reading.Source));
        var rows=new List<PriceSource>();
        foreach(var x in f.Alerts)
        {
            if(!x.Selected && !x.Quick)continue;
            var b=x.Reading;
            bool contains=cues.Remove((b.Index,b.Source),out var c);
            rows.Add(new(b.Index,b.Source,x.Selected,x.Quick,false,contains?c:null,
                PriorTurn:firstTurn.TryGetValue((b.Index,b.Source),out long first)?first:null));
        }
        foreach(var c in cues.Values)
        {
            if(!c.Released || c.Immediate)throw new InvalidDataException("快验首发索引不一致");
            rows.Add(new(c.Reading.Index,c.Reading.Source,false,false,false,c));
        }
        foreach(var (i,r) in strict)
            rows.Add(new(i,r,false,false,true,null,predictions[i]));
        return rows.OrderBy(x=>x.Index).ThenBy(x=>x.Formal).ThenBy(x=>x.Version.Signal.Kind)
            .ThenByDescending(x=>x.Version.Signal.Side).ThenBy(x=>x.Version.Signal.FollowLevel).ToArray();
    }

    // 三条时间流分开返回。统计窗口以光标为准，不能让右侧的标签提前进入统计。
    internal static PriceLog? Read(TimeFrame f,long from,long through)
    {
        if(f.Period!=5)return null;
        var rows=f.PriceSources;
        long Time(PriceSource x)=>f.Bars[x.Index].Time+f.Width;
        // 窗口左缘的正式点也要能回查此前 48 根。统计本身仍按所选时间范围截取。
        int start=HistoryIndex.After(rows,from-Days90-48*f.Width,x=>Time(x));
        int end=HistoryIndex.After(rows,through,x=>Time(x));
        var notices=new PriceNotice[end-start];
        List<PriceOutcome> changes=[];
        List<PricePath> paths=[];
        for(int j=start;j<end;j++)
        {
            var src=rows[j];
            var r=src.Version;
            var p=r.Signal;
            var c=src.Check;
            int i=src.Index;
            long at=Time(src);
            long segment=f.Bars[i+1-f.Indicators[i].Count].Time+f.Width;
            const long day=86_400_000;
            bool ready=(at/day+3)/7-(segment/day+3)/7>=ChanPriceModel.MinGroups;
            notices[j-start]=new(j,at,r.ObservedAt,p.Id,p.Name,p.Side,p.Kind,p.FollowLevel,r.Version,
                p.ExtremeTime,p.Price,f.Bars[i].Close,src.Selected,src.Quick,c?.Released==true,src.Formal,
                ready,c?.Extension,c?.QuickAt,c?.QuickVersion,c?.Clearance,c?.Score??src.FormalScore?.Value*p.Side,
                c?.TrainedThrough??src.FormalScore?.Through,c?.Samples??src.FormalScore?.Samples,
                src.FormalScore?.Split?.Signed(p.Side));
            if(!src.Formal)
            {
                var o=f.Structure.Outcome(r,Math.Min(through,at+48*f.Width));
                if(o.At is long resolved)changes.Add(new(j,resolved,o.Status,o.Note));
            }
            const int n=ChanPriceModel.Horizon;
            long known=at+n*f.Width;
            if(known<=through && i+n<f.Bars.Length && f.Bars[i+n].Time+f.Width==known)
            {
                decimal entry=f.Bars[i+1].Open,close=f.Bars[i+n].Close;
                paths.Add(new(j,known,entry,close,(close/entry-1)*p.Side));
            }
        }
        return new(ChanPriceAlerts.Version,f.Bars[0].Time+f.Width,notices,changes.OrderBy(o=>o.At).ToArray(),paths.ToArray());
    }
}

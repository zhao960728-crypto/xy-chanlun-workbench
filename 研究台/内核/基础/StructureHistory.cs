namespace MarketSync;

internal enum CenterRelation { First, Up, Down, CoreOverlap, RangeOverlap, Touch }
internal readonly record struct RecombinedCenter(long Start,long FormedAt,ZoneBand Core,ZoneBand Range,int ShiftDirection);
internal readonly record struct CenterReading(long Start,long Formed,long ChangedAt,ZoneBand Core,ZoneBand Range,
    int Units,CenterRelation Relation,ZoneBand? PreviousCore,ZoneBand? PreviousRange,int Departure,long? EndTime,int ExitSide,bool Interrupted)
{
    internal CenterMergeMode MergeMode {get;init;}
    internal bool ToleratedGap {get;init;}
    internal RecombinedCenter? Recombined {get;init;}
    internal string FormationLabel=>ToleratedGap?"奔走容忍 · 三单元无正宽交集":MergeMode switch{
        CenterMergeMode.OuterEnvelope=>"外围包络并枢",
        CenterMergeMode.RunningTolerant=>"奔走容忍模式下的常规重叠",
        _=>"核心固定"
    };
    public string Shape=>Relation switch{CenterRelation.Up=>"同级上移",CenterRelation.Down=>"同级下移",
        CenterRelation.CoreOverlap=>"核心重叠",CenterRelation.RangeOverlap=>"仅外围重叠",CenterRelation.Touch=>"外围边界相接",_=>"本链首个中枢"};
    internal ZoneBand? CoreOverlap=>PreviousCore is {} prior && Intersection(Core,prior) is {} overlap &&
        overlap.Low<overlap.High?overlap:null;
    public string Phase=>Interrupted?"数据断点":EndTime.HasValue?(ExitSide>0?"向上离开":"向下离开"):
        Departure>0?"上离待回试":Departure<0?"下离待反抽":Units==3?"初成":"延伸中";
    public decimal Midpoint=>(Core.Low+Core.High)/2;
    public string Location(decimal close)
    {
        string phase=Interrupted?"断点前":EndTime.HasValue?"已结束":"活动";
        string side=close>Core.High?"核心上方":close<Core.Low?"核心下方":close==Core.Low||close==Core.High?"核心边界":"核心内";
        return $"{phase}中枢 · {side}  ZD {Core.Low:0.######} / ZG {Core.High:0.######} · 中轴 {Midpoint:0.######} · 外围 DD {Range.Low:0.######} / GG {Range.High:0.######}";
    }
    public ZoneBand? Overlap=>PreviousRange is ZoneBand prev?Intersection(Range,prev):null;
    static ZoneBand? Intersection(ZoneBand a,ZoneBand b)
    {var r=new ZoneBand(Math.Max(a.Low,b.Low),Math.Min(a.High,b.High));return r.Low<=r.High?r:null;}
    public static CenterRelation Compare(ZoneBand core,ZoneBand outer,ZoneBand? prevCore,ZoneBand? prevRange)
    {
        if(prevCore is not ZoneBand pc || prevRange is not ZoneBand pr)return CenterRelation.First;
        if(outer.Low>pr.High)return CenterRelation.Up;
        if(outer.High<pr.Low)return CenterRelation.Down;
        if(Intersection(core,pc) is ZoneBand z && z.High>z.Low)return CenterRelation.CoreOverlap;
        var overlap=Intersection(outer,pr)!.Value;
        return overlap.High>overlap.Low?CenterRelation.RangeOverlap:CenterRelation.Touch;
    }
}
internal readonly record struct DivergenceEvent(bool Trending,int Side,long CenterStart,long LegStart,long ExtremeTime,
    long ConfirmedAt,decimal Price,decimal PriorExtreme,double Incoming,double Outgoing)
{
    internal long? EntryEnd {get;init;}
    internal bool InsideRange {get;init;}
    public string Name=>InsideRange?(Side>0?"枢内底盘背观察":"枢内顶盘背观察"):(Trending?"趋势":"盘整")+(Side>0?"底背驰":"顶背驰");
    public double Ratio=>Outgoing/Incoming;
}
internal readonly record struct ActiveCenter(ZoneBand Band,int Departure,int Trend,long Formed);
internal readonly record struct UpgradedCenter(long Start,long FormedAt,ZoneBand Core,ZoneBand Range,
    int SourceCount,bool FromNineUnits,long? EndTime=null,int EndSide=0);
internal enum SignalRejection { None, EndGuard, FirstGuard, CoreTouch, InternalExtreme, MomentumResumed }
internal readonly record struct SignalEvent(int Kind,int Side,long ExtremeTime,long ConfirmedAt,decimal Price,bool Valid,
    ZoneBand? Center=null,long? RelatedTime=null,decimal? ReferencePrice=null,double? EntryArea=null,double? ExitArea=null,decimal? PriorExtreme=null,SignalRejection Rejection=SignalRejection.None,long? LegStart=null,EventScope Scope=default,
    int FollowLevel=0,decimal? RetraceRate=null,long? FirstLegStart=null,long? FirstConfirmedAt=null,ZoneBand? RetestBand=null)
{
    internal ThirdPointOrigin? ThirdOrigin {get;init;}
    internal CenterAnchor? FirstOrigin {get;init;}
    internal StrokeMark? EarlierExtreme {get;init;}
    internal (long ConfirmedAt,decimal Price)? ReplacedFirst {get;init;}
    internal DivergenceAlgo Measure {get;init;}
    internal double? ConfirmedExitArea {get;init;}
    internal string MomentumReason=>$"到本次核对收盘，同向柱簇面积已从 {ExitArea:0.##} 增至 {ConfirmedExitArea:0.##}，达到比较段的 {EntryArea:0.##}，背驰未确认。";
    internal bool RangeBased {get;init;}
    internal bool SamePointType(SignalEvent other)=>Kind==other.Kind && RangeBased==other.RangeBased &&
        (FollowLevel>0)==(other.FollowLevel>0);
    internal string PointClockLabel=>FrameBook.Name(Scope.Minutes)+Scope.Depth.Label()+Name+"　确认 "+TapeReport.Time(ConfirmedAt);
    internal string ExtremePlace=>EarlierExtreme is {} m && m.Time>LegStart?"离开段内":"本次离开前";
    internal string ExtremeClass=>ExtremePlace=="离开段内"?"段内未创新极值":"离开前已有同向极值";
    internal string InternalReason=>EarlierExtreme is {} m?$"{ExtremePlace}已有{(Scope.Depth-1).Unit()}级{(Side>0?"低点":"高点")} {TapeReport.P(m.Price)}，极值 {TapeReport.Time(m.Time)}，确认 {TapeReport.Time(m.ConfirmedAt)}。本端点 {TapeReport.P(Price)} 未再次创{(Side>0?"新低":"新高")}。":"";
    public string Id=>$"{Scope.Prefix}/{LegStart??ExtremeTime}/{(RangeBased?"R":"")}{Kind}{(FollowLevel>0?"S":"")}{(Side>0?"B":"S")}";
    public int FilterBit=>RangeBased?16:FollowLevel>0?8:1<<(Kind-1);
    public string? FirstSignalId=>FirstLegStart is long start?$"{Scope.Prefix}/{start}/{(RangeBased?"R1":"1")}{(Side>0?"B":"S")}":null;
    public string Name=>(RangeBased?(Kind==1?"盘背":"盘背二"):Kind switch{1=>"一",2 when FollowLevel>0=>"类二",2=>"二",_=>"三"})+(Side>0?"买":"卖");
    public string Evidence=>Kind switch
    {
        1 when Rejection==SignalRejection.InternalExtreme=>InternalReason,
        1 when Rejection==SignalRejection.MomentumResumed=>MomentumReason,
        1=>$"{(RangeBased?"盘整背驰":"趋势背驰")}，离开单元{(Side>0?"创新低":"创新高")}，越过 {PriorExtreme:0.########}。进入与离开单元的同向{ChanEngineProfile.MeasureLabel(Measure)} {EntryArea:G6} → {ExitArea:G6}"+
            (ReplacedFirst is {} previous?$"。同枢上次{Name} {TapeReport.P(previous.Price)}（{TapeReport.Time(previous.ConfirmedAt)} 确认）已失守，本次使用新的离开端点。":""),
        2=>(RangeBased?"盘背首次回试":FollowLevel==0?"首次回试":$"第 {FollowLevel} 次延续回试，重叠区 {RetestBand?.Low:0.########}–{RetestBand?.High:0.########}")+
            (FollowLevel==0?$"。回撤 {RetraceRate:P2}":$"。相对首轮反向单元回撤 {RetraceRate:P2}")+$"，要求{(Side>0?(RangeBased?"守住盘背买低点":"守住一买低点"):(RangeBased?"守住盘背卖高点":"守住一卖高点"))} {ReferencePrice:0.########}"+
            (FirstConfirmedAt is long at?$"。关联 {FirstSignalId}，确认 {DateTimeOffset.FromUnixTimeMilliseconds(at).ToOffset(TimeSpan.FromHours(8)):yyyy-MM-dd HH:mm}（北京）":""),

        _=>$"{(Side>0?"向上离枢后回踩，回试低点须严格高于 ZG":"向下离枢后反抽，回试高点须严格低于 ZD")} {(Side>0?Center?.High:Center?.Low):0.########}。回试极值 {Price:0.########}，离开端点至确认收盘逐柱核对枢边。"
    };
}

internal sealed class Timeline<T>
{
    readonly List<(long Time,T Value)> changes=new();
    public void Set(long time,T value)
    {
        if(changes.Count>0)
        {
            var last=changes[^1];
            if(EqualityComparer<T>.Default.Equals(last.Value,value))return;
            if(last.Time==time){changes[^1]=(time,value);return;}
        }
        changes.Add((time,value));
    }
    internal long? FirstTime(Func<T,bool> reached,long through){
        int lo=0,hi=changes.Count;
        while(lo<hi){int mid=lo+(hi-lo)/2;if(reached(changes[mid].Value))hi=mid;else lo=mid+1;}
        return lo<changes.Count && changes[lo].Time<=through?changes[lo].Time:null;
    }
    public T? At(long time)
    {
        int lo=0,hi=changes.Count;
        while(lo<hi){int mid=lo+(hi-lo)/2;if(changes[mid].Time<=time)lo=mid+1;else hi=mid;}
        return lo==0?default:changes[lo-1].Value;
    }
}

// 各递归层使用相同规则，在本层独立保留中枢、背驰及信号的历史。
internal sealed class CenterEngine(
    Func<StrokeMark,StrokeMark,int,double> energy,Func<long,long,ZoneBand?> rawRangeAfter,EventScope scope=default,CenterMergeMode centerMode=CenterMergeMode.CoreFixed,DivergenceAlgo metric=DivergenceAlgo.MacdArea)
{
    sealed class Center(int first,long start,long formed,ZoneBand band,bool toleratedGap)
    {
        public readonly int First=first;
        public readonly Timeline<CenterReading?> History=new();
        public readonly long Start=start,Formed=formed;
        public readonly ZoneBand Band=band;
        public readonly bool ToleratedGap=toleratedGap;
        public decimal OuterLow=decimal.MaxValue,OuterHigh=decimal.MinValue;
        public decimal SeenLow=decimal.MaxValue,SeenHigh=decimal.MinValue;
        public int Units=3,Departure;
        public SignalEvent? LastFirst,LastRangeBuy,LastRangeSell;
        public SignalEvent? LastRange(int side)=>side>0?LastRangeBuy:LastRangeSell;
        public long? DepartureDivergedTime;
        public ZoneBand? PendingOuter;
        public long EndTime=long.MaxValue,EndKnown=long.MaxValue;
        public int EndSide;
        public RecombinedCenter? LastRecombined;
        public void Include(ZoneBand range)
        {OuterLow=Math.Min(OuterLow,range.Low);OuterHigh=Math.Max(OuterHigh,range.High);}
    }
    sealed class UpgradedZone(long start,int entryMarkIndex,long formedAt,ZoneBand core,ZoneBand range,
        decimal seenLow,decimal seenHigh,int sourceCount,bool fromNineUnits)
    {
        public readonly long Start=start;
        public readonly int EntryMarkIndex=entryMarkIndex;
        public readonly long FormedAt=formedAt;
        public readonly ZoneBand Core=core;
        public ZoneBand Range=range;
        public decimal SeenLow=seenLow,SeenHigh=seenHigh;
        public int SourceCount=sourceCount;
        public readonly bool FromNineUnits=fromNineUnits;
        public long EndTime=long.MaxValue,EndKnown=long.MaxValue;
        public int EndSide;
        public SignalEvent? LastFirst,LastRangeBuy,LastRangeSell;
        public SignalEvent? LastRange(int side)=>side>0?LastRangeBuy:LastRangeSell;
        public readonly Timeline<UpgradedCenter?> History=new();
    }

    readonly List<Center> zones=new();
    readonly List<UpgradedZone> upgradedZones=new();
    readonly Timeline<ActiveCenter?> states=new();
    readonly Timeline<int> signalFloor=new(),zoneFloor=new(),rangeSignalFloor=new(),upgradedFloor=new();
    readonly List<DivergenceEvent> divergences=new();
    internal readonly List<SignalEvent> FirstPointChecks=new();
    internal readonly record struct PowerComparison(long ExtremeTime,long Known,int Side,double Entry,double Exit);
    internal readonly List<PowerComparison> WeakRangeDepartures=new();
    public readonly List<SignalEvent> RangeSignals=new();
    readonly Timeline<SignalEvent?> buyRetest=new(),sellRetest=new(),rangeBuyRetest=new(),rangeSellRetest=new();
    public SignalEvent? WaitingSecond(long at)
    {
        var buy=buyRetest.At(at);var sell=sellRetest.At(at);
        return sell is {} s && (buy==null || s.ConfirmedAt>buy.Value.ConfirmedAt)?sell:buy;
    }
    public SignalEvent? WaitingRangeSecond(long at)
    {
        var buy=rangeBuyRetest.At(at);var sell=rangeSellRetest.At(at);
        return sell is {} s && (buy==null || s.ConfirmedAt>buy.Value.ConfirmedAt)?sell:buy;
    }
    public readonly List<SignalEvent> Signals=new();
    public readonly SignalLedger Ledger=new();
    public readonly SignalLedger RangeLedger=new();
    Center? current,previous,priorPrevious;
    UpgradedZone? activeUpgraded,priorUpgraded;
    SignalEvent? leadRangeBuy,leadRangeSell;
    Sketch? lastDraft;int lastCount=-1,lastLowerCount=-1;
    int seedStart,firstBuy=-1,firstSell=-1,rangeBuy=-1,rangeSell=-1;
    readonly record struct Retest(int First,int Second,ZoneBand? Band);
    readonly Retest?[] retests=new Retest?[2];
    internal Func<long,long,long,bool>? CrossesParent {get;set;}
    internal Func<long,long,int,double>? HistogramTail {get;set;}
    internal IReadOnlyList<StrokeMark>? LowerMarks {get;set;}
    // 从进入原枢的比较端点往后检查，以免下一离开单元重新使用已经被越过的结构价。
    internal static StrokeMark? CompetingExtreme(IReadOnlyList<StrokeMark>? marks,long start,StrokeMark end)
    {
        if(marks==null)return null;
        StrokeMark? best=null;
        for(int i=HistoryIndex.After(marks,start,static m=>m.Time);i<marks.Count;i++){
            var prior=marks[i];
            if(prior.Time>=end.Time || prior.ConfirmedAt>end.ConfirmedAt)break;
            if(prior.Chain!=end.Chain || prior.Side!=end.Side || (prior.Price-end.Price)*end.Side<=0)continue;
            if(best==null || (prior.Price-best.Value.Price)*end.Side>0)best=prior;
        }
        return best;
    }
    internal const decimal MaxRetrace=0.9999m;

    internal static (decimal Rate,ZoneBand? Band)? CheckRetest(StrokeMark first,StrokeMark impulse,
        StrokeMark pullbackStart,StrokeMark end,ZoneBand? previousBand)
    {
        var amplitude=Math.Abs(impulse.Price-first.Price);
        if(amplitude==0 || (first.Side<0?end.Price<=first.Price:end.Price>=first.Price))return null;
        var rate=Math.Abs(end.Price-impulse.Price)/amplitude;
        if(rate>MaxRetrace)return null;
        if(previousBand is not ZoneBand b)return (rate,null);
        decimal low=Math.Max(b.Low,Math.Min(pullbackStart.Price,end.Price));
        decimal high=Math.Min(b.High,Math.Max(pullbackStart.Price,end.Price));
        return low<high?(rate,new(low,high)):null;
    }

    static ZoneBand Range(IReadOnlyList<StrokeMark> points,int end)
    {
        decimal a=points[end-1].Price,b=points[end].Price;
        return new(Math.Min(a,b),Math.Max(a,b));
    }
    static int Departure(StrokeMark p,ZoneBand band) =>
        p.Side>0&&p.Price>band.High?1:p.Side<0&&p.Price<band.Low?-1:0;
    CenterRelation Relation(Center c)=>CenterReading.Compare(c.Band,new(c.OuterLow,c.OuterHigh),previous?.Band,
        previous is Center before?new(before.OuterLow,before.OuterHigh):null);
    void Publish(Center c,long known,bool interrupted=false)
    {
        bool ended=c.EndKnown<=known;
        c.History.Set(known,new(c.Start,c.Formed,known,c.Band,new(c.OuterLow,c.OuterHigh),c.Units,Relation(c),
            previous?.Band,previous is Center old?new(old.OuterLow,old.OuterHigh):null,c.Departure,ended?c.EndTime:null,c.EndSide,interrupted)
            {MergeMode=centerMode,ToleratedGap=c.ToleratedGap,Recombined=c.LastRecombined});
    }
    static void PublishUpgraded(UpgradedZone u,long known)
    {
        bool ended=u.EndKnown<=known;
        u.History.Set(known,new(u.Start,u.FormedAt,u.Core,u.Range,u.SourceCount,u.FromNineUnits,ended?u.EndTime:null,u.EndSide));
    }
    static ZoneBand NineUnitCore(IReadOnlyList<StrokeMark> marks,int first,ZoneBand fallback)
    {
        if(first+9>=marks.Count || marks[first].Chain!=marks[first+9].Chain)return fallback;
        static ZoneBand Span(IReadOnlyList<StrokeMark> m,int a){
            decimal lo=decimal.MaxValue,hi=decimal.MinValue;
            for(int k=a;k<=a+3;k++){lo=Math.Min(lo,m[k].Price);hi=Math.Max(hi,m[k].Price);}
            return new(lo,hi);
        }
        var g1=Span(marks,first);var g2=Span(marks,first+3);var g3=Span(marks,first+6);
        decimal low=Math.Max(g1.Low,Math.Max(g2.Low,g3.Low)),high=Math.Min(g1.High,Math.Min(g2.High,g3.High));
        return low<high?new ZoneBand(low,high):fallback;
    }
    int UpgradedEntryIndex(IReadOnlyList<StrokeMark> points,UpgradedZone up,int direction)
    {
        int idx=up.EntryMarkIndex;
        if(points[idx].Side==direction)return idx>seedChainStart?idx:-1;
        if(idx>seedChainStart+1)return idx-1;
        return idx==seedChainStart && idx+1<points.Count && points[idx+1].Side==direction?idx+1:-1;
    }
    int UpgradedFormedCount(long known)=>HistoryIndex.After(upgradedZones,known,static z=>z.FormedAt);
    public UpgradedCenter? UpgradedAt(long known)
    {
        int i=UpgradedFormedCount(known)-1;
        return i<upgradedFloor.At(known)?null:upgradedZones[i].History.At(known);
    }
    public UpgradedCenter[] UpgradedHistoryUntil(long known)
    {
        int count=UpgradedFormedCount(known);var result=new UpgradedCenter[count];
        for(int i=0;i<count;i++)result[i]=upgradedZones[i].History.At(known)!.Value;
        return result;
    }
    int FormedCount(long known)=>HistoryIndex.After(zones,known,static z=>z.Formed);
    public CenterReading? MovementAt(long known)
    {
        int i=FormedCount(known)-1;
        return i<zoneFloor.At(known)?null:zones[i].History.At(known);
    }
    public CenterReading[] HistoryUntil(long known)
    {
        int count=FormedCount(known);var result=new CenterReading[count];
        for(int i=0;i<count;i++)result[i]=zones[i].History.At(known)!.Value;
        return result;
    }
    internal DepartureCenters SeedsIn(IReadOnlyList<StrokeMark> marks,long start,long end,long known)
    {
        int i=HistoryIndex.After(zones,start-1,static z=>z.Start),limit=FormedCount(known);
        int count=0;CenterSeed? previous=null,lastSeed=null;
        for(;i<limit;i++){
            var z=zones[i];int first=z.First;
            var finish=marks[first+3];if(finish.Time>end)break;
            if(marks[first].Chain!=finish.Chain)continue;
            var a=Range(marks,first+1);var c=Range(marks,first+3);
            previous=lastSeed;lastSeed=new(z.Start,finish.Time,z.Formed,z.Band,new(Math.Min(a.Low,c.Low),Math.Max(a.High,c.High)));count++;
        }
        return new(count,previous,lastSeed);
    }
    public DivergenceEvent[] DivergencesUntil(long known)=>
        divergences.GetRange(0,HistoryIndex.After(divergences,known,static d=>d.ConfirmedAt)).ToArray();
    internal List<DivergenceEvent> RecentDivergencesInRange(long first,long last,long known,int maxCount)
    {
        int limit=HistoryIndex.After(divergences,known,static d=>d.ConfirmedAt);
        var list=new List<DivergenceEvent>(maxCount);
        for(int i=limit-1;i>=0 && list.Count<maxCount;i--)
        {
            var d=divergences[i];
            if(d.ExtremeTime<first)break;
            if(d.ExtremeTime>last || d.EntryEnd is not long || d.Incoming<=0)continue;
            list.Add(d);
        }
        return list;
    }
    internal List<(CenterReading Current,CenterReading? Prev)> ZonesInRangeForHigher(long first,long last,long known)
    {
        int limit=FormedCount(known);
        int lo=0,hi=limit;
        while(lo<hi){int mid=lo+(hi-lo)/2;if(zones[mid].EndTime<first && zones[mid].EndKnown<=known)lo=mid+1;else hi=mid;}
        var list=new List<(CenterReading,CenterReading?)>();
        for(int i=lo;i<limit;i++)
        {
            var z=zones[i];
            if(z.Start>last && (i==0 || zones[i-1].Start>last))break;
            var cur=z.History.At(known)!.Value;
            var prev=i>0?zones[i-1].History.At(known):null;
            list.Add((cur,prev));
        }
        return list;
    }
    internal DivergenceEvent? LastDivergence(long known){
        int count=HistoryIndex.After(divergences,known,static d=>d.ConfirmedAt);
        return count>0?divergences[count-1]:null;
    }
    // 端点随本层单元顺序追加，可能多个端点在同一根收盘才确认。
    internal DivergenceEvent? MatchDivergence(long start,long end,long known,int side,decimal price,long legStart,bool trendOnly=false)
    {
        DivergenceEvent? best=null;
        int i=HistoryIndex.After(divergences,start-1,static d=>d.ExtremeTime);
        for(;i<divergences.Count;i++){
            var d=divergences[i];
            if(d.ExtremeTime>=end || d.ConfirmedAt>known)break;
            if(d.Side!=side || d.Price!=price || d.LegStart<legStart || trendOnly && !d.Trending)continue;
            if(d.Trending)return d;
            if(!best.HasValue || best.Value.InsideRange && !d.InsideRange)best=d;
        }
        return best;
    }
    internal CenterReading? CenterAtExtreme(long extreme,long known)
    {
        int n=Math.Min(FormedCount(known),HistoryIndex.After(zones,extreme,static z=>z.Start));
        return n>zoneFloor.At(known)?zones[n-1].History.At(known):null;
    }
    internal long? UnitsVisibleAt(long start,int count,long known){
        int i=HistoryIndex.After(zones,start,static z=>z.Start)-1;
        return i<0 || zones[i].Start!=start?null:zones[i].History.FirstTime(z=>z.HasValue && z.Value.Units>=count,known);
    }
    internal SignalEvent? ThirdFrom(DivergenceEvent d,CenterReading center,long known)
    {
        int i=HistoryIndex.After(Signals,d.ExtremeTime,static p=>p.ExtremeTime);
        for(;i<Signals.Count;i++){
            var p=Signals[i];
            if(p.ConfirmedAt>known)break;
            if(p.Valid && p.Kind==3 && p.Side==d.Side && p.LegStart>=d.ExtremeTime &&
                p.ThirdOrigin is {} origin && origin.CenterStart==center.Start && origin.CenterFormed==center.Formed)return p;
        }
        return null;
    }
    internal bool HasRangeRetest(StrokeMark first,StrokeMark retest)
    {
        int i=HistoryIndex.After(RangeSignals,retest.ConfirmedAt-1,static p=>p.ConfirmedAt);
        for(;i<RangeSignals.Count && RangeSignals[i].ConfirmedAt==retest.ConfirmedAt;i++){
            var p=RangeSignals[i];
            if(p is {Valid:true,Kind:2,FollowLevel:0} && p.ExtremeTime==retest.Time &&
                p.RelatedTime==first.Time && p.FirstConfirmedAt==first.ConfirmedAt)return true;
        }
        return false;
    }
    public ActiveCenter? At(long t)=>states.At(t);
    internal ReadOnlySpan<SignalEvent> AtConfirmation(long at,bool rangeBased=false)
    {
        var points=rangeBased?RangeSignals:Signals;
        int first=HistoryIndex.After(points,at-1,static p=>p.ConfirmedAt);
        int end=first;
        while(end<points.Count && points[end].ConfirmedAt==at)end++;
        return System.Runtime.InteropServices.CollectionsMarshal.AsSpan(points).Slice(first,end-first);
    }
    public (SignalEvent? Event,bool Conflict) SetupAt(long known)
    {
        var found=LastValid(known);
        if(found is not SignalEvent last)return (null,false);
        foreach(var other in AtConfirmation(last.ConfirmedAt))
            if(other.Valid && other.Side!=last.Side)return (last,true);
        return (last,false);
    }
    public SignalEvent? LastValid(long known,int? kind=null,bool rangeBased=false)
    {
        var points=rangeBased?RangeSignals:Signals;
        int start=(rangeBased?rangeSignalFloor:signalFloor).At(known);
        for(int k=HistoryIndex.After(points,known,static p=>p.ConfirmedAt)-1;k>=start;k--)
            if(points[k].Valid && (!kind.HasValue || points[k].Kind==kind))return points[k];
        return null;
    }

    public void Break(int nextIndex,long discovered,long lastClose)
    {
        if(current is Center c){c.EndKnown=discovered;c.EndTime=lastClose;Publish(c,discovered,true);}
        if(activeUpgraded is UpgradedZone u){u.EndKnown=discovered;u.EndTime=lastClose;PublishUpgraded(u,discovered);}
        Ledger.Break(discovered);RangeLedger.Break(discovered);buyRetest.Set(discovered,null);sellRetest.Set(discovered,null);
        rangeBuyRetest.Set(discovered,null);rangeSellRetest.Set(discovered,null);lastDraft=null;lastCount=-1;
        signalFloor.Set(discovered,Signals.Count);zoneFloor.Set(discovered,zones.Count);rangeSignalFloor.Set(discovered,RangeSignals.Count);upgradedFloor.Set(discovered,upgradedZones.Count);
        current=previous=priorPrevious=null;activeUpgraded=priorUpgraded=null;leadRangeBuy=leadRangeSell=null;seedStart=nextIndex;firstBuy=firstSell=rangeBuy=rangeSell=-1;Array.Clear(retests);states.Set(discovered,null);
    }
    static bool Breached(ZoneBand? span,int side,decimal price)=>
        span is ZoneBand r && (side>0?r.Low<price:r.High>price);
    bool FirstHolds(SignalEvent first,long known)=>
        first.ConfirmedAt>=known || !Breached(rawRangeAfter(first.ExtremeTime,known),first.Side,first.Price);
    SignalEvent Make(int kind,int side,StrokeMark p,StrokeMark from,ZoneBand? band=null,StrokeMark? reference=null,
        double? incoming=null,double? outgoing=null,decimal? prior=null,SignalRejection rejection=SignalRejection.None)
    {
        if(rejection==SignalRejection.None && Breached(rawRangeAfter(p.Time,p.ConfirmedAt),side,p.Price))
            rejection=SignalRejection.EndGuard;
        return new(kind,side,p.Time,p.ConfirmedAt,p.Price,rejection==SignalRejection.None,band,reference?.Time,
            reference?.Price,incoming,outgoing,prior,rejection,from.Time,scope);
    }

    // 同一判定同时服务候选投影与正式收盘。投影永远不修改中枢、背驰或一类锚点。
    int Evaluate(IReadOnlyList<StrokeMark> points,int i,StrokeMark p,Span<SignalEvent> output,out DivergenceEvent? divergence,bool recordFirst=false)
    {
        divergence=null;
        var from=points[i-1];int side=-p.Side,n=0;
        int first=side>0?firstBuy:firstSell;
        var chain=retests[side>0?0:1];
        bool ordinary=first>=0 && i==first+2;
        int follow=0;
        ZoneBand? band=null;
        if(!ordinary && chain is Retest earlier && i>earlier.Second && (i-earlier.Second)%2==0 &&
            !(CrossesParent?.Invoke(points[earlier.Second].Time,p.Time,p.ConfirmedAt)??false))
        {
            first=earlier.First;follow=(i-earlier.Second)/2;
            band=earlier.Band??Range(points,earlier.Second);
        }
        if((ordinary || follow>0) && CheckRetest(points[first],points[first+1],from,p,band) is {} test)
        {
            var anchor=points[first];
            bool lost=Breached(rawRangeAfter(anchor.Time,p.ConfirmedAt),side,anchor.Price);
            var evt=Make(2,side,p,from,reference:anchor,rejection:lost?SignalRejection.FirstGuard:SignalRejection.None);
            output[n++]=evt with {FollowLevel=follow,RetraceRate=test.Rate,FirstLegStart=points[first-1].Time,
                FirstConfirmedAt=anchor.ConfirmedAt,RetestBand=follow>1?band:test.Band};
        }
        int rFirst=side>0?rangeBuy:rangeSell;
        if(rFirst>=0 && i==rFirst+2 && CheckRetest(points[rFirst],points[rFirst+1],from,p,null) is {} rTest)
        {
            var rAnchor=points[rFirst];
            bool rLost=Breached(rawRangeAfter(rAnchor.Time,p.ConfirmedAt),side,rAnchor.Price);
            output[n++]=Make(2,side,p,from,reference:rAnchor,rejection:rLost?SignalRejection.FirstGuard:SignalRejection.None)
                with{RangeBased=true,RetraceRate=rTest.Rate,FirstLegStart=points[rFirst-1].Time,FirstConfirmedAt=rAnchor.ConfirmedAt};
        }
        if(current is not Center c)
        {
            if(previous is Center closedPrev && closedPrev.EndSide!=0 && seedStart>seedChainStart)
            {
                if(i==seedStart+2)
                {
                    int dir=p.Side;
                    if(dir==closedPrev.EndSide && Departure(p,closedPrev.Band)==dir)
                    {
                        decimal priorPx=dir>0?Math.Max(closedPrev.SeenHigh,points[seedStart].Price):Math.Min(closedPrev.SeenLow,points[seedStart].Price);
                        if(dir>0?p.Price>priorPx:p.Price<priorPx)
                        {
                            var prevOuter=new ZoneBand(closedPrev.OuterLow,closedPrev.OuterHigh);
                            var prevRel=CenterReading.Compare(closedPrev.Band,prevOuter,priorPrevious?.Band,
                                priorPrevious is Center pp?new(pp.OuterLow,pp.OuterHigh):null);
                            int rawPrevTrend=prevRel==CenterRelation.Up?1:prevRel==CenterRelation.Down?-1:0;
                            bool inTrend=rawPrevTrend==dir && priorPrevious is Center ppC && (ppC.EndSide==0 || ppC.EndSide==rawPrevTrend);
                            double departIn=energy(points[seedStart-1],points[seedStart],dir);
                            double outEnergy=energy(from,p,dir);
                            int prevEntry=points[closedPrev.First].Side==dir?closedPrev.First:closedPrev.First-1;
                            double entryIn=inTrend && prevEntry>seedChainStart?energy(points[prevEntry-1],points[prevEntry],dir):0;
                            bool usedUpgradedPost=false;
                            ZoneBand postBand=closedPrev.Band;
                            if(!inTrend && activeUpgraded is UpgradedZone postUp && postUp.Start<=closedPrev.Start &&
                               priorUpgraded is UpgradedZone postPriorUp &&
                               points[postUp.EntryMarkIndex].Chain==p.Chain && points[postPriorUp.EntryMarkIndex].Chain==p.Chain)
                            {
                                var upRel=CenterReading.Compare(postUp.Core,postUp.Range,postPriorUp.Core,postPriorUp.Range);
                                int upTrendDir=upRel==CenterRelation.Up?1:upRel==CenterRelation.Down?-1:0;
                                int upEntryIdx=UpgradedEntryIndex(points,postUp,dir);
                                if(upTrendDir==dir && upEntryIdx>seedChainStart && points[upEntryIdx-1].Chain==p.Chain)
                                {
                                    decimal upPriorPx=dir>0?Math.Max(Math.Max(postUp.SeenHigh,postPriorUp.SeenHigh),points[upEntryIdx].Price)
                                        :Math.Min(Math.Min(postUp.SeenLow,postPriorUp.SeenLow),points[upEntryIdx].Price);
                                    if(dir>0?p.Price>upPriorPx:p.Price<upPriorPx)
                                    {
                                        inTrend=true;prevEntry=upEntryIdx;entryIn=energy(points[upEntryIdx-1],points[upEntryIdx],dir);
                                        priorPx=upPriorPx;postBand=postUp.Core;usedUpgradedPost=true;
                                    }
                                }
                            }
                            bool trendDiv=inTrend && prevEntry>seedChainStart && outEnergy>0 && outEnergy<entryIn && outEnergy<departIn;
                            bool rangeDiv=!trendDiv && outEnergy>0 && outEnergy<departIn;
                            bool supportsPost=trendDiv || rangeDiv;
                            bool isTrendPost=trendDiv || (!supportsPost && recordFirst && inTrend && prevEntry>seedChainStart);
                            bool blocked=isTrendPost
                                ? (closedPrev.LastFirst is {} ft && FirstHolds(ft,p.ConfirmedAt)) || (usedUpgradedPost && activeUpgraded?.LastFirst is {} uft && FirstHolds(uft,p.ConfirmedAt))
                                : closedPrev.LastRange(side) is {} rt && FirstHolds(rt,p.ConfirmedAt);
                            if(!blocked && (supportsPost || isTrendPost))
                            {
                                var refMark=isTrendPost?points[prevEntry]:points[seedStart];
                                double cmpIn=isTrendPost?entryIn:departIn;
                                var prevFirst=isTrendPost?closedPrev.LastFirst:closedPrev.LastRange(side);
                                var postOne=Make(1,side,p,from,postBand,refMark,cmpIn,outEnergy,priorPx) with{
                                    FirstOrigin=new(usedUpgradedPost?activeUpgraded!.Start:closedPrev.Start,usedUpgradedPost?activeUpgraded!.FormedAt:closedPrev.Formed),
                                    Measure=metric,RangeBased=!isTrendPost,
                                    ReplacedFirst=prevFirst is {} prevLast?(prevLast.ConfirmedAt,prevLast.Price):null};
                                if(postOne.Valid && CompetingExtreme(LowerMarks,refMark.Time,p) is {} postPriorMark)
                                    postOne=postOne with{Valid=false,Rejection=SignalRejection.InternalExtreme,EarlierExtreme=postPriorMark};
                                if(supportsPost)postOne=CheckRenewedFirstMomentum(postOne,p.ConfirmedAt);
                                if(recordFirst && isTrendPost)FirstPointChecks.Add(postOne);
                                if(supportsPost)
                                {
                                    output[n++]=postOne;
                                    if(postOne.Valid)
                                        divergence=new DivergenceEvent(isTrendPost,side,closedPrev.Start,from.Time,p.Time,p.ConfirmedAt,p.Price,priorPx,cmpIn,outEnergy){EntryEnd=refMark.Time};
                                }
                            }
                            else if(!supportsPost && recordFirst && departIn>0 && outEnergy>0)
                            {
                                WeakRangeDepartures.Add(new(p.Time,p.ConfirmedAt,side,departIn,outEnergy));
                            }
                        }
                    }
                }
                else if(i>=seedStart+4 && (i-seedStart)%2==0)
                {
                    int dir=p.Side;
                    if(dir==closedPrev.EndSide && Departure(p,closedPrev.Band)==dir && points[seedStart-1].Chain==p.Chain)
                    {
                        decimal priorPx=dir>0?Math.Max(closedPrev.SeenHigh,points[seedStart].Price):Math.Min(closedPrev.SeenLow,points[seedStart].Price);
                        for(int k=seedStart+1;k<=i-2;k++)
                        {
                            if(points[k].Chain==p.Chain)
                                priorPx=dir>0?Math.Max(priorPx,points[k].Price):Math.Min(priorPx,points[k].Price);
                        }
                        if(dir>0?p.Price>priorPx:p.Price<priorPx)
                        {
                            double departIn=energy(points[seedStart-1],points[seedStart],dir);
                            double outEnergy=energy(from,p,dir);
                            double cascadeIn=(i-3>=seedChainStart && points[i-3].Chain==p.Chain && points[i-2].Chain==p.Chain)?energy(points[i-3],points[i-2],dir):0;
                            double refIn=Math.Max(departIn,cascadeIn);

                            bool hasCascadeCore=false;
                            ZoneBand cascadeCore=closedPrev.Band;
                            if(i-3>=seedChainStart && points[i-3].Chain==p.Chain)
                            {
                                var r1=Range(points,i-2);var r2=Range(points,i-1);var r3=new ZoneBand(Math.Min(from.Price,p.Price),Math.Max(from.Price,p.Price));
                                decimal rl=Math.Max(r1.Low,Math.Max(r2.Low,r3.Low));
                                decimal rh=Math.Min(r1.High,Math.Min(r2.High,r3.High));
                                if(rl<rh && (dir>0?rl>closedPrev.Band.High:rh<closedPrev.Band.Low))
                                {
                                    hasCascadeCore=true;
                                    cascadeCore=new(rl,rh);
                                }
                            }

                            var prevOuter=new ZoneBand(closedPrev.OuterLow,closedPrev.OuterHigh);
                            var prevRel=CenterReading.Compare(closedPrev.Band,prevOuter,priorPrevious?.Band,
                                priorPrevious is Center pp?new(pp.OuterLow,pp.OuterHigh):null);
                            int rawPrevTrend=prevRel==CenterRelation.Up?1:prevRel==CenterRelation.Down?-1:0;
                            bool inTrend=rawPrevTrend==dir && priorPrevious is Center ppC && (ppC.EndSide==0 || ppC.EndSide==rawPrevTrend);

                            double trendThresh=cascadeIn>0?cascadeIn:refIn;
                            bool isTrendCascade=(hasCascadeCore || inTrend) && outEnergy>0 && outEnergy<trendThresh;
                            bool isRangeCascade=!isTrendCascade && outEnergy>0 && outEnergy<refIn;
                            if(isTrendCascade || isRangeCascade)
                            {
                                bool blocked=isTrendCascade
                                    ?closedPrev.LastFirst is {} ft && FirstHolds(ft,p.ConfirmedAt)
                                    :closedPrev.LastRange(side) is {} rt && FirstHolds(rt,p.ConfirmedAt);
                                if(!blocked)
                                {
                                    var refMark=isTrendCascade
                                        ?(cascadeIn>0?points[i-2]:points[seedStart])
                                        :(cascadeIn>=departIn && cascadeIn>0?points[i-2]:points[seedStart]);
                                    double cmpIn=isTrendCascade?trendThresh:refIn;
                                    ZoneBand postBand=hasCascadeCore?cascadeCore:closedPrev.Band;
                                    var prevFirst=isTrendCascade?closedPrev.LastFirst:closedPrev.LastRange(side);
                                    var postOne=Make(1,side,p,from,postBand,refMark,cmpIn,outEnergy,priorPx) with{
                                        FirstOrigin=new(closedPrev.Start,closedPrev.Formed),
                                        Measure=metric,RangeBased=!isTrendCascade,
                                        ReplacedFirst=prevFirst is {} prevLast?(prevLast.ConfirmedAt,prevLast.Price):null};
                                    if(postOne.Valid && CompetingExtreme(LowerMarks,refMark.Time,p) is {} postPriorMark)
                                        postOne=postOne with{Valid=false,Rejection=SignalRejection.InternalExtreme,EarlierExtreme=postPriorMark};
                                    postOne=CheckRenewedFirstMomentum(postOne,p.ConfirmedAt);
                                    if(recordFirst && isTrendCascade)FirstPointChecks.Add(postOne);
                                    output[n++]=postOne;
                                    if(postOne.Valid)
                                        divergence=new DivergenceEvent(isTrendCascade,side,closedPrev.Start,from.Time,p.Time,p.ConfirmedAt,p.Price,priorPx,cmpIn,outEnergy){EntryEnd=refMark.Time};
                                }
                            }
                        }
                    }
                }
            }
            else if(i>=seedChainStart+3 && points[i-3].Chain==p.Chain && points[i-2].Chain==p.Chain && from.Chain==p.Chain && points[i-2].Side==p.Side)
            {
                int dir=p.Side;
                decimal priorPx=points[seedChainStart].Price;
                for(int k=seedChainStart+1;k<=i-2;k++)
                {
                    if(points[k].Chain==p.Chain)
                        priorPx=dir>0?Math.Max(priorPx,points[k].Price):Math.Min(priorPx,points[k].Price);
                }
                if(dir>0?p.Price>priorPx:p.Price<priorPx)
                {
                    double prevEnergy=energy(points[i-3],points[i-2],dir);
                    double outEnergy=energy(from,p,dir);
                    if(outEnergy>0 && prevEnergy>0 && outEnergy<prevEnergy*0.72)
                    {
                        var prevFirst=previous?.LastRange(side)??(side>0?leadRangeBuy:leadRangeSell);
                        bool blocked=prevFirst is {} rt && FirstHolds(rt,p.ConfirmedAt);
                        if(!blocked)
                        {
                            var refMark=points[i-2];
                            var legBand=Range(points,i-1);
                            var postOne=Make(1,side,p,from,legBand,refMark,prevEnergy,outEnergy,priorPx) with{
                                Measure=metric,RangeBased=true,
                                ReplacedFirst=prevFirst is {} prevLast?(prevLast.ConfirmedAt,prevLast.Price):null};
                            if(postOne.Valid && CompetingExtreme(LowerMarks,refMark.Time,p) is {} postPriorMark)
                                postOne=postOne with{Valid=false,Rejection=SignalRejection.InternalExtreme,EarlierExtreme=postPriorMark};
                            postOne=CheckRenewedFirstMomentum(postOne,p.ConfirmedAt);
                            output[n++]=postOne;
                            if(postOne.Valid)
                                divergence=new DivergenceEvent(false,side,points[i-3].Time,from.Time,p.Time,p.ConfirmedAt,p.Price,priorPx,prevEnergy,outEnergy){EntryEnd=refMark.Time};
                        }
                    }
                }
            }
            return n;
        }
        int leave=c.Departure;var leg=new ZoneBand(Math.Min(from.Price,p.Price),Math.Max(from.Price,p.Price));
        if(leave!=0 && p.Side==-leave && (leave>0?leg.Low>c.Band.High:leg.High<c.Band.Low))
        {
            var span=rawRangeAfter(from.Time,p.ConfirmedAt);
            bool touched=span is ZoneBand r && (leave>0?r.Low<=c.Band.High:r.High>=c.Band.Low);
            decimal outerEdge=c.PendingOuter.HasValue
                ? (leave>0?c.OuterHigh:c.OuterLow)
                : (leave>0
                    ? Math.Max(points[c.First].Price,Math.Max(points[c.First+1].Price,points[c.First+2].Price))
                    : Math.Min(points[c.First].Price,Math.Min(points[c.First+1].Price,points[c.First+2].Price)));
            bool brokeOuter=leave>0?from.Price>outerEdge:from.Price<outerEdge;
            bool depDiverged=c.DepartureDivergedTime==from.Time;
            bool confluentSecond=false;
            for(int k=0;k<n;k++)
                if(output[k].Kind==2 && output[k].Side==leave && output[k].Valid){confluentSecond=true;break;}
            var cRel=Relation(c);
            bool reversalThird=(leave>0?cRel==CenterRelation.Down:cRel==CenterRelation.Up)
                || c.LastFirst is {} reversalFirst && reversalFirst.Side==leave && FirstHolds(reversalFirst,p.ConfirmedAt)
                || c.LastRange(leave) is {} rangeFirst && FirstHolds(rangeFirst,p.ConfirmedAt);
            decimal? retraceRate=null;
            double? momentumRatio=null;
            if(i>=2 && points[i-2].Chain==from.Chain)
            {
                decimal leaveAmp=Math.Abs(from.Price-points[i-2].Price);
                if(leaveAmp>0)retraceRate=Math.Abs(p.Price-from.Price)/leaveAmp;
                double leaveEnergy=energy(points[i-2],from,leave);
                double refEnergy=0;
                int refIdx=points[c.First].Side==leave?c.First:c.First-1;
                if(refIdx>seedChainStart && points[refIdx-1].Chain==points[refIdx].Chain)
                    refEnergy=energy(points[refIdx-1],points[refIdx],leave);
                else if(i>=4 && points[i-4].Chain==from.Chain && points[i-3].Side==leave)
                    refEnergy=energy(points[i-4],points[i-3],leave);
                if(refEnergy>0 && leaveEnergy>0)momentumRatio=leaveEnergy/refEnergy;
            }
            decimal coreH=c.Band.High-c.Band.Low;
            decimal? edgeBuffer=coreH>0?(leave>0?p.Price-c.Band.High:c.Band.Low-p.Price)/coreH:null;
            output[n++]=Make(3,leave,p,from,c.Band,from,rejection:touched?SignalRejection.CoreTouch:SignalRejection.None)
                with{ThirdOrigin=new(c.Start,c.Formed,from.ConfirmedAt){
                    BrokeOuter=brokeOuter,DepartureDiverged=depDiverged,ConfluentSecond=confluentSecond,
                    ReversalThird=reversalThird,RetraceRate=retraceRate,EdgeBufferRatio=edgeBuffer,
                    MomentumRatio=momentumRatio,CenterUnits=c.Units,OuterEdge=outerEdge}};
            if(!touched)return n;
        }
        // 结合律动态重心重组三类：原固定核心被早期旧边沿轻触或未脱离，但严格守在近三段重组新核心外侧
        if(c.LastRecombined is RecombinedCenter rec && from.Side==rec.ShiftDirection && p.Side==-rec.ShiftDirection &&
           c.DepartureDivergedTime!=from.Time &&
           (rec.ShiftDirection>0?leg.Low>rec.Core.High:leg.High<rec.Core.Low))
        {
            int recLeave=rec.ShiftDirection;
            var recSpan=rawRangeAfter(from.Time,p.ConfirmedAt);
            bool recTouched=recSpan is ZoneBand rr && (recLeave>0?rr.Low<=rec.Core.High:rr.High>=rec.Core.Low);
            if(!recTouched)
            {
                bool hasValidThird=false;
                int replaceIdx=-1;
                for(int k=0;k<n;k++)
                {
                    if(output[k].Kind==3 && output[k].Side==recLeave)
                    {
                        if(output[k].Valid){hasValidThird=true;break;}
                        if(output[k].Rejection==SignalRejection.CoreTouch)replaceIdx=k;
                    }
                }
                if(!hasValidThird)
                {
                    decimal recOuter=recLeave>0?rec.Range.High:rec.Range.Low;
                    bool recBroke=recLeave>0?from.Price>recOuter:from.Price<recOuter;
                    decimal recCoreH=rec.Core.High-rec.Core.Low;
                    decimal? recBuf=recCoreH>0?(recLeave>0?p.Price-rec.Core.High:rec.Core.Low-p.Price)/recCoreH:null;
                    decimal? recRetrace=i>=2 && points[i-2].Chain==from.Chain && Math.Abs(from.Price-points[i-2].Price) is >0 and decimal amp
                        ? Math.Abs(p.Price-from.Price)/amp : null;
                    bool recConfluent=false;
                    for(int k=0;k<n;k++)if(output[k].Kind==2 && output[k].Side==recLeave && output[k].Valid){recConfluent=true;break;}
                    var recEvt=Make(3,recLeave,p,from,rec.Core,from) with{
                        ThirdOrigin=new(rec.Start,rec.FormedAt,from.ConfirmedAt){
                            BrokeOuter=recBroke,DepartureDiverged=false,ConfluentSecond=recConfluent,
                            ReversalThird=false,RetraceRate=recRetrace,EdgeBufferRatio=recBuf,
                            CenterUnits=c.Units,OuterEdge=recOuter,FromRecombined=true}};
                    if(replaceIdx>=0)output[replaceIdx]=recEvt;
                    else output[n++]=recEvt;
                }
            }
        }
        int direction=p.Side;
        if(i<=c.First+3 || Departure(p,c.Band)!=direction)return n;
        var outer=new ZoneBand(c.OuterLow,c.OuterHigh);
        if(c.PendingOuter is ZoneBand returned)outer=new(Math.Min(outer.Low,returned.Low),Math.Max(outer.High,returned.High));
        var relation=CenterReading.Compare(c.Band,outer,previous?.Band,previous is Center prev?new(prev.OuterLow,prev.OuterHigh):null);
        int rawTrend=relation==CenterRelation.Up?1:relation==CenterRelation.Down?-1:0;
        int trend=rawTrend!=0 && previous is Center prevC && (prevC.EndSide==0 || prevC.EndSide==rawTrend)?rawTrend:0;
        UpgradedZone? hostUpgraded=activeUpgraded is UpgradedZone au && au.Start<=c.Start && points[au.EntryMarkIndex].Chain==p.Chain?au:null;
        int upgradedTrend=0;
        if(trend==0 && hostUpgraded!=null && priorUpgraded is UpgradedZone pu && points[pu.EntryMarkIndex].Chain==p.Chain)
        {
            var upRel=CenterReading.Compare(hostUpgraded.Core,hostUpgraded.Range,pu.Core,pu.Range);
            if(upRel==CenterRelation.Up)upgradedTrend=1;
            else if(upRel==CenterRelation.Down)upgradedTrend=-1;
        }
        bool useUpgradedTrend=trend==0 && upgradedTrend==direction;
        int effectiveTrend=useUpgradedTrend?upgradedTrend:trend;
        if(effectiveTrend!=0?(direction!=effectiveTrend ||
            (c.LastFirst is {} firstTurn && FirstHolds(firstTurn,p.ConfirmedAt)) ||
            (useUpgradedTrend && hostUpgraded!.LastFirst is {} upFirstTurn && FirstHolds(upFirstTurn,p.ConfirmedAt))):
            c.LastRange(side) is {} rangeTurn && FirstHolds(rangeTurn,p.ConfirmedAt))return n;
        int entry=useUpgradedTrend
            ?UpgradedEntryIndex(points,hostUpgraded!,direction)
            :(points[c.First].Side==direction?c.First:c.First-1);
        if(entry<=seedChainStart || points[entry-1].Chain!=p.Chain)return n;
        decimal prior=useUpgradedTrend
            ?(direction>0?Math.Max(Math.Max(hostUpgraded!.SeenHigh,priorUpgraded!.SeenHigh),points[entry].Price)
                :Math.Min(Math.Min(hostUpgraded!.SeenLow,priorUpgraded!.SeenLow),points[entry].Price))
            :(direction>0?Math.Max(c.SeenHigh,points[entry].Price):Math.Min(c.SeenLow,points[entry].Price));
        double outgoing=energy(from,p,direction);
        double incoming=energy(points[entry-1],points[entry],direction);
        bool brokePrior=direction>0?p.Price>prior:p.Price<prior;
        bool supports=brokePrior && outgoing>0 && outgoing<incoming;
        bool useUpgradedRange=false;
        ZoneBand oneBand=useUpgradedTrend?hostUpgraded!.Core:c.Band;
        long originStart=useUpgradedTrend?hostUpgraded!.Start:c.Start;
        long originFormed=useUpgradedTrend?hostUpgraded!.FormedAt:c.Formed;
        if(!supports && effectiveTrend==0 && hostUpgraded!=null &&
           !(hostUpgraded.LastRange(side) is {} upRangeTurn && FirstHolds(upRangeTurn,p.ConfirmedAt)))
        {
            int upEntry=UpgradedEntryIndex(points,hostUpgraded,direction);
            if(upEntry>seedChainStart && upEntry!=entry && points[upEntry-1].Chain==p.Chain)
            {
                decimal upPrior=direction>0?Math.Max(Math.Max(hostUpgraded.SeenHigh,c.SeenHigh),points[upEntry].Price)
                    :Math.Min(Math.Min(hostUpgraded.SeenLow,c.SeenLow),points[upEntry].Price);
                if(direction>0?p.Price>upPrior:p.Price<upPrior)
                {
                    double upIncoming=energy(points[upEntry-1],points[upEntry],direction);
                    if(outgoing>0 && outgoing<upIncoming)
                    {
                        entry=upEntry;prior=upPrior;incoming=upIncoming;brokePrior=true;supports=true;useUpgradedRange=true;
                        oneBand=hostUpgraded.Core;originStart=hostUpgraded.Start;originFormed=hostUpgraded.FormedAt;
                    }
                }
            }
        }
        if(!brokePrior)return n;
        if(!supports && !(recordFirst && effectiveTrend!=0)){
            if(recordFirst)WeakRangeDepartures.Add(new(p.Time,p.ConfirmedAt,side,incoming,outgoing));
            return n;
        }
        var previousFirst=effectiveTrend==0?(useUpgradedRange?hostUpgraded!.LastRange(side):c.LastRange(side)):(useUpgradedTrend?hostUpgraded!.LastFirst:c.LastFirst);
        var one=Make(1,side,p,from,oneBand,points[entry],incoming,outgoing,prior) with{
            FirstOrigin=new(originStart,originFormed),
            Measure=metric,RangeBased=effectiveTrend==0,ReplacedFirst=previousFirst is {} last?(last.ConfirmedAt,last.Price):null};
        if(one.Valid && CompetingExtreme(LowerMarks,points[entry].Time,p) is {} priorMark)
            one=one with{Valid=false,Rejection=SignalRejection.InternalExtreme,EarlierExtreme=priorMark};
        if(supports)one=CheckRenewedFirstMomentum(one,p.ConfirmedAt);
        if(recordFirst && effectiveTrend!=0)FirstPointChecks.Add(one);
        if(!supports)return n;
        output[n++]=one;
        if(one.Valid)divergence=new DivergenceEvent(effectiveTrend!=0,side,originStart,from.Time,p.Time,p.ConfirmedAt,p.Price,prior,incoming,outgoing){EntryEnd=points[entry].Time};
        return n;
    }

    SignalEvent CheckRenewedFirstMomentum(SignalEvent point,long known)
    {
        if(point is not {Valid:true,ReplacedFirst:not null,EntryArea:double incoming,ExitArea:double outgoing} ||
            HistogramTail is not {} tail)return point;
        double full=outgoing+tail(point.ExtremeTime,known,-point.Side);
        return full>=incoming?point with{Valid=false,Rejection=SignalRejection.MomentumResumed,ConfirmedExitArea=full}:point;
    }

    internal void ObserveMomentum(long at,int direction)
    {
        if(HistogramTail==null)return;
        if(Ledger.PendingFirst(-direction) is {} pending)
        {
            var checkedPoint=CheckRenewedFirstMomentum(pending,at);
            if(!checkedPoint.Valid)Ledger.WithdrawMomentum(checkedPoint with{ConfirmedAt=at},at);
        }
        if(RangeLedger.PendingFirst(-direction) is {} pendingRange)
        {
            var checkedRange=CheckRenewedFirstMomentum(pendingRange,at);
            if(!checkedRange.Valid)RangeLedger.WithdrawMomentum(checkedRange with{ConfirmedAt=at},at);
        }
    }
    public void ObserveDraft(IReadOnlyList<StrokeMark> points,Sketch? draft,long at)
    {
        int i=points.Count;
        int lowerCount=LowerMarks?.Count??0;
        if(lastCount==i && lastDraft==draft && lastLowerCount==lowerCount)return;
        lastCount=i;lastDraft=draft;lastLowerCount=lowerCount;
        var possible=evaluationBuffer;int n=0;
        if(i>0 && draft is Sketch d && d.From.Chain==points[i-1].Chain && d.From.Time==points[i-1].Time &&
            d.To.Time>d.From.Time && d.To.Side==-points[i-1].Side)
        {
            var draftMark=d.To with {ConfirmedAt=at};
            n=Evaluate(points,i,draftMark,possible,out _);
        }
        Ledger.Reconcile(possible.AsSpan(0,n),at);
        RangeLedger.Reconcile(possible.AsSpan(0,n),at,rangeBased:true);
    }
    DivergenceEvent? ObserveInside(Center center,IReadOnlyList<StrokeMark> points,int i)
    {
        var end=points[i];
        if(i<=center.First+3 || end.Price<center.Band.Low || end.Price>center.Band.High)return null;
        var a=points[i-3];var b=points[i-2];var c=points[i-1];
        if(b.Side!=end.Side || b.Price<center.Band.Low || b.Price>center.Band.High)return null;
        double first=energy(a,b,end.Side),last=energy(c,end,end.Side);
        if(last<=0 || last>=first || Breached(rawRangeAfter(end.Time,end.ConfirmedAt),-end.Side,end.Price))return null;
        return new DivergenceEvent(false,-end.Side,center.Start,c.Time,end.Time,end.ConfirmedAt,end.Price,b.Price,first,last)
            {InsideRange=true,EntryEnd=b.Time};
    }
    readonly SignalEvent[] evaluationBuffer=new SignalEvent[4];
    int seedChainStart;
    public void Add(IReadOnlyList<StrokeMark> points,int i)
    {
        var p=points[i];
        if(i==0 || points[i-1].Chain!=p.Chain){seedChainStart=seedStart=i;leadRangeBuy=leadRangeSell=null;return;}
        var signals=evaluationBuffer;
        int count=Evaluate(points,i,p,signals,out var divergence,recordFirst:true);
        if(firstBuy>=0 && i>=firstBuy+2){firstBuy=-1;buyRetest.Set(p.ConfirmedAt,null);}
        if(firstSell>=0 && i>=firstSell+2){firstSell=-1;sellRetest.Set(p.ConfirmedAt,null);}
        if(rangeBuy>=0 && i>=rangeBuy+2){rangeBuy=-1;rangeBuyRetest.Set(p.ConfirmedAt,null);}
        if(rangeSell>=0 && i>=rangeSell+2){rangeSell=-1;rangeSellRetest.Set(p.ConfirmedAt,null);}
        int slot=p.Side<0?0:1;
        var earlier=retests[slot];retests[slot]=null;
        bool closed=false;
        foreach(var evt in signals.AsSpan(0,count))
        {
            if(evt.RangeBased){
                RangeSignals.Add(evt);RangeLedger.Final(evt);
                if(evt is {Kind:1,Valid:true}){
                    var host=current??previous;
                    if(evt.Side>0){rangeBuy=i;leadRangeBuy=evt;if(host!=null)host.LastRangeBuy=evt;rangeBuyRetest.Set(p.ConfirmedAt,evt);}
                    else{rangeSell=i;leadRangeSell=evt;if(host!=null)host.LastRangeSell=evt;rangeSellRetest.Set(p.ConfirmedAt,evt);}
                    if(host!=null && activeUpgraded is UpgradedZone auRange && auRange.Start<=host.Start)
                    {
                        if(evt.Side>0)auRange.LastRangeBuy=evt;else auRange.LastRangeSell=evt;
                    }
                }
                continue;
            }
            Signals.Add(evt);Ledger.Final(evt);
            if(evt.Kind==3 && evt.Rejection!=SignalRejection.CoreTouch && evt.ThirdOrigin is not {FromRecombined:true})closed=true;
            if(evt.Kind==2 && evt.Valid)
                retests[slot]=evt.FollowLevel==0?new(i-2,i,null):earlier!.Value with {Band=evt.RetestBand};
            if(evt.Kind==1 && evt.Valid)
            {
                var host=(current??previous)!;
                if(evt.Side>0){firstBuy=i;buyRetest.Set(p.ConfirmedAt,evt);}else{firstSell=i;sellRetest.Set(p.ConfirmedAt,evt);}
                retests[slot]=null;host.LastFirst=evt;
                if(activeUpgraded is UpgradedZone auFirst && auFirst.Start<=host.Start)auFirst.LastFirst=evt;
            }
        }
        bool acceptedDepartureDiv=divergence.HasValue;
        if(divergence is {} d)divergences.Add(d);
        else if(current is {} active && ObserveInside(active,points,i) is {} observation){
            divergences.Add(observation);
        }
        var leg=Range(points,i);
        bool createdCenter=false;
        if(current is not Center c)
        {
            if(i-seedStart<3)return;
            var a=Range(points,i-2);var b=Range(points,i-1);
            var band=new ZoneBand(Math.Max(leg.Low,Math.Max(a.Low,b.Low)),Math.Min(leg.High,Math.Min(a.High,b.High)));
            bool toleratedGap=band.Low>band.High;
            if(band.Low>=band.High)
            {
                if(centerMode!=CenterMergeMode.RunningTolerant || !toleratedGap)return;
                decimal gap=band.Low-band.High;
                decimal refSpan=Math.Max(a.High-a.Low,leg.High-leg.Low);
                if(refSpan<=0 || gap>refSpan*0.15m)return;
                // 反向时仍取缺口的两条近边；等价接触没有正宽。
                band=new(band.High,band.Low);
            }
            c=new(i-3,points[i-3].Time,p.ConfirmedAt,band,toleratedGap);
            c.Include(a);c.Include(leg);zones.Add(c);current=c;createdCenter=true;
            c.SeenLow=Math.Min(a.Low,leg.Low);c.SeenHigh=Math.Max(a.High,leg.High);
        }
        else
        {
            int leave=c.Departure;
            if(closed)
            {
                c.EndKnown=p.ConfirmedAt;c.EndTime=p.Time;c.EndSide=leave;
                Publish(c,p.ConfirmedAt);priorPrevious=previous;previous=c;current=null;seedStart=i-1;states.Set(p.ConfirmedAt,null);return;
            }
            // 成功离开的连接单元不计入前一中枢。返回时再纳入外围与延伸单元数。
            if(c.PendingOuter is ZoneBand returned){c.Include(returned);c.Units++;c.PendingOuter=null;}
            bool insideCore=Departure(p,c.Band)==0;
            bool insideOuter=centerMode==CenterMergeMode.OuterEnvelope && p.Price>=c.OuterLow && p.Price<=c.OuterHigh;
            if(insideCore || insideOuter){c.Include(leg);c.Units++;}else c.PendingOuter=leg;
        }
        c.Departure=centerMode==CenterMergeMode.OuterEnvelope && p.Price>=c.OuterLow && p.Price<=c.OuterHigh?0:Departure(p,c.Band);
        c.DepartureDivergedTime=c.Departure!=0 && acceptedDepartureDiv && divergence is {} dv && dv.Side==-c.Departure?p.Time:null;
        if(!createdCenter && c.Departure==0 && c.Units>=5 && i-c.First>=4 && points[i-3].Chain==p.Chain)
        {
            var r1=Range(points,i-2);var r2=Range(points,i-1);var r3=leg;
            decimal rl=Math.Max(r1.Low,Math.Max(r2.Low,r3.Low)),rh=Math.Min(r1.High,Math.Min(r2.High,r3.High));
            if(rl<rh)
            {
                decimal oldMid=(c.Band.Low+c.Band.High)/2m,newMid=(rl+rh)/2m;
                int shift=newMid>oldMid && rl>c.Band.Low?1:newMid<oldMid && rh<c.Band.High?-1:0;
                if(shift!=0)
                    c.LastRecombined=new(points[i-3].Time,p.ConfirmedAt,new(rl,rh),
                        new(Math.Min(r1.Low,Math.Min(r2.Low,r3.Low)),Math.Max(r1.High,Math.Max(r2.High,r3.High))),shift);
                else if(c.LastRecombined is {} prevRec && prevRec.ShiftDirection*(newMid-oldMid)<0)
                    c.LastRecombined=null;
            }
        }
        var cRelation=Relation(c);
        int trend=cRelation switch{CenterRelation.Up=>1,CenterRelation.Down=>-1,_=>0};
        c.SeenLow=Math.Min(c.SeenLow,p.Price);c.SeenHigh=Math.Max(c.SeenHigh,p.Price);
        Publish(c,p.ConfirmedAt);
        if(createdCenter)
        {
            if(previous is Center prev && points[prev.First].Chain==p.Chain)
            {
                if(cRelation is CenterRelation.CoreOverlap or CenterRelation.RangeOverlap or CenterRelation.Touch)
                {
                    ZoneBand upCore;
                    if(cRelation==CenterRelation.CoreOverlap)
                        upCore=new(Math.Min(prev.Band.Low,c.Band.Low),Math.Max(prev.Band.High,c.Band.High));
                    else if(cRelation==CenterRelation.RangeOverlap)
                    {
                        decimal ol=Math.Max(prev.OuterLow,c.OuterLow),oh=Math.Min(prev.OuterHigh,c.OuterHigh);
                        upCore=ol<oh?new(ol,oh):new(Math.Min(prev.Band.Low,c.Band.Low),Math.Max(prev.Band.High,c.Band.High));
                    }
                    else
                    {
                        decimal tl=Math.Min(prev.Band.High,c.Band.High),th=Math.Max(prev.Band.Low,c.Band.Low);
                        upCore=tl<th?new(tl,th):new(Math.Min(prev.Band.Low,c.Band.Low),Math.Max(prev.Band.High,c.Band.High));
                    }
                    var upRange=new ZoneBand(Math.Min(prev.OuterLow,c.OuterLow),Math.Max(prev.OuterHigh,c.OuterHigh));
                    if(activeUpgraded is UpgradedZone curUp && curUp.Start<=prev.Start &&
                       Math.Max(curUp.Range.Low,upRange.Low)<=Math.Min(curUp.Range.High,upRange.High))
                    {
                        curUp.Range=new(Math.Min(curUp.Range.Low,upRange.Low),Math.Max(curUp.Range.High,upRange.High));
                        curUp.SeenLow=Math.Min(curUp.SeenLow,c.SeenLow);
                        curUp.SeenHigh=Math.Max(curUp.SeenHigh,c.SeenHigh);
                        curUp.SourceCount++;
                        PublishUpgraded(curUp,p.ConfirmedAt);
                    }
                    else
                    {
                        if(activeUpgraded is UpgradedZone oldUp)
                        {
                            oldUp.EndKnown=p.ConfirmedAt;oldUp.EndTime=prev.Start;
                            oldUp.EndSide=upRange.Low>oldUp.Range.High?1:upRange.High<oldUp.Range.Low?-1:0;
                            PublishUpgraded(oldUp,p.ConfirmedAt);
                            priorUpgraded=oldUp;
                        }
                        activeUpgraded=new(prev.Start,prev.First,p.ConfirmedAt,upCore,upRange,
                            Math.Min(prev.SeenLow,c.SeenLow),Math.Max(prev.SeenHigh,c.SeenHigh),2,false);
                        upgradedZones.Add(activeUpgraded);
                        PublishUpgraded(activeUpgraded,p.ConfirmedAt);
                    }
                }
                else if(activeUpgraded is UpgradedZone sepUp &&
                    (c.OuterLow>sepUp.Range.High || c.OuterHigh<sepUp.Range.Low))
                {
                    sepUp.EndKnown=p.ConfirmedAt;sepUp.EndTime=c.Start;
                    sepUp.EndSide=c.OuterLow>sepUp.Range.High?1:-1;
                    PublishUpgraded(sepUp,p.ConfirmedAt);
                    priorUpgraded=sepUp;
                    activeUpgraded=null;
                }
            }
        }
        else
        {
            if(activeUpgraded is UpgradedZone curUp && curUp.Start<=c.Start)
            {
                curUp.Range=new(Math.Min(curUp.Range.Low,c.OuterLow),Math.Max(curUp.Range.High,c.OuterHigh));
                curUp.SeenLow=Math.Min(curUp.SeenLow,c.SeenLow);
                curUp.SeenHigh=Math.Max(curUp.SeenHigh,c.SeenHigh);
                PublishUpgraded(curUp,p.ConfirmedAt);
            }
            else if(activeUpgraded==null && c.Units>=9)
            {
                var nineCore=NineUnitCore(points,c.First,c.Band);
                activeUpgraded=new(c.Start,c.First,p.ConfirmedAt,nineCore,new(c.OuterLow,c.OuterHigh),c.SeenLow,c.SeenHigh,1,true);
                upgradedZones.Add(activeUpgraded);
                PublishUpgraded(activeUpgraded,p.ConfirmedAt);
            }
        }
        states.Set(p.ConfirmedAt,new(c.Band,c.Departure,trend,c.Formed));
    }

    public ChartZone[] Between(long first,long last,long known,bool includeOuter=false)
    {
        int lo=0,hi=zones.Count;
        while(lo<hi){int mid=lo+(hi-lo)/2;if(zones[mid].EndTime<first && zones[mid].EndKnown<=known)lo=mid+1;else hi=mid;}
        var found=new List<ChartZone>();
        for(int i=lo;i<zones.Count;i++)
        {
            var z=zones[i];if(z.Start>last || z.Formed>known)break;
            bool ended=z.EndKnown<=known;
            long end=Math.Min(last,ended?z.EndTime:known);
            var reading=z.History.At(known);
            if(end>=first && end>z.Start)found.Add(new(z.Start,end,z.Formed,z.Band,ended?z.EndSide:0,includeOuter?reading?.Range:null,reading?.Units??3,reading?.Phase??"初成",ended?z.EndKnown:null));
        }
        return found.ToArray();
    }
    public SignalEvent[] Points(long first,long last,long known)=>Window(Signals,first,last,known);
    public SignalEvent[] RangePoints(long first,long last,long known)=>Window(RangeSignals,first,last,known);

    internal IEnumerable<SignalEvent> LaterConfirmations(long firstOpen,long lastOpen,long lastClose,long known,bool withRange){
        IEnumerable<SignalEvent> From(List<SignalEvent> points){
            int i=HistoryIndex.After(points,firstOpen-1,static p=>p.ExtremeTime);
            for(;i<points.Count;i++){
                var p=points[i];
                if(p.ExtremeTime>lastOpen || p.ConfirmedAt>known)yield break;
                if(p.Valid && p.ConfirmedAt>lastClose)yield return p;
            }
        }
        return withRange?From(Signals).Concat(From(RangeSignals)):From(Signals);
    }

    static SignalEvent[] Window(List<SignalEvent> points,long first,long last,long known)
    {
        // 历史窗口保留断档以前的确认；最近有效点另按当前连续链截断。
        int start=first==long.MinValue?0:HistoryIndex.After(points,first-1,static p=>p.ConfirmedAt);
        int end=HistoryIndex.After(points,Math.Min(last,known),static p=>p.ConfirmedAt);
        return end>start?points.GetRange(start,end-start).ToArray():[];
    }
}

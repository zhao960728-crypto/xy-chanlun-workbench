namespace MarketSync;

internal enum SignalPhase { Candidate, Revised, Confirmed, Withdrawn }
internal enum RevisionCause { Geometry, Replaced, EndGuard, FirstGuard, CoreTouch, Gap, FinalEndpoint, InternalExtreme, MomentumResumed }
internal readonly record struct SignalRevision(SignalEvent Signal,long ObservedAt,long FirstSeen,int Version,SignalPhase Phase,RevisionCause Cause,long? CandidateAt=null)
{
    internal int SlotPosition {get;init;}
    public bool Pending=>Phase is SignalPhase.Candidate or SignalPhase.Revised;
    public string State=>Phase switch{SignalPhase.Candidate=>"候选",SignalPhase.Revised=>"修订",SignalPhase.Confirmed=>"确认",_=>"撤销"};
    internal bool Screened {get;init;}
    public string DeskState=>Screened?"确认前筛除":State;
    public string Reason=>Cause switch{RevisionCause.InternalExtreme=>Signal.InternalReason,RevisionCause.MomentumResumed=>Signal.MomentumReason,RevisionCause.Replaced=>"结构修订后条件消失",RevisionCause.FinalEndpoint=>"本腿收盘判定改用了另一极值，这个候选已撤销",RevisionCause.EndGuard=>"端点守位被突破",
        RevisionCause.FirstGuard=>"一类守位被突破",RevisionCause.CoreTouch=>"回试触及中枢",RevisionCause.Gap=>"行情断点",_=>Signal.Evidence};
}

internal sealed class SignalLedger
{
    readonly List<SignalRevision> history=new();
    readonly List<int>[] slots=Enumerable.Range(0,6).Select(_=>new List<int>()).ToArray();
    readonly Dictionary<(int Slot,long Leg,int Follow,long Extreme,decimal Price),long> candidates=new();
    readonly SignalRevision?[] latest=new SignalRevision?[6];
    int open;
    static int Slot(SignalEvent p)=>(p.Kind-1)*2+(p.Side>0?0:1);
    static (int,long,int,long,decimal) ExtremeKey(SignalEvent p)=>(Slot(p),p.LegStart??p.ExtremeTime,p.FollowLevel,p.ExtremeTime,p.Price);
    public long? CandidateBefore(SignalEvent confirmed)=>candidates.TryGetValue(ExtremeKey(confirmed),out long at) && at<confirmed.ConfirmedAt?at:null;
    public int Count=>history.Count;
    internal bool HasPending=>open!=0;
    internal int PendingFollow(int side)=>latest[side>0?2:3] is {Pending:true} r?r.Signal.FollowLevel:0;
    public SignalRevision? LatestAt(long at)
    {
        int end=HistoryIndex.After(history,at,static e=>e.ObservedAt);
        return end==0?null:history[end-1];
    }
    public long? NextAt(SignalRevision entry)
    {
        var positions=slots[Slot(entry.Signal)];int next=entry.SlotPosition+1;
        return next<positions.Count?history[positions[next]].ObservedAt:null;
    }
    // 按槽位倒查当时仍生效的版本。不能用同一腿后来确认的价格替代原来的极值。
    internal SignalRevision? ActiveVersion(int kind,int side,long at,string id,decimal price)
    {
        if(kind is <1 or >3 || side is not (1 or -1))return null;
        var slot=slots[(kind-1)*2+(side>0?0:1)];
        int i=HistoryIndex.After(slot,at,k=>history[k].ObservedAt)-1;
        if(i<0)return null;
        var entry=history[slot[i]];
        return entry.Pending && entry.Signal.Valid && entry.Signal.Id==id && entry.Signal.Price==price ? entry : null;
    }

    // 单独回查入场版本的去向。改极值、撤销后同编号重现都不能给原版本补记确认。
    internal (string Status,long? At,string Note) Outcome(SignalRevision source,long through)
    {
        var slot=slots[Slot(source.Signal)];
        for(int i=source.SlotPosition+1;i<slot.Count;i++)
        {
            var change=history[slot[i]];
            if(change.ObservedAt>through)break;
            if(change.Cause==RevisionCause.FinalEndpoint || ExtremeKey(change.Signal)!=ExtremeKey(source.Signal))
                return ("极值变更",change.ObservedAt,"后续结构改用了另一端点");
            if(change.Phase==SignalPhase.Withdrawn)return ("撤销",change.ObservedAt,change.Reason);
            if(change.Phase==SignalPhase.Confirmed)return ("原极值确认",change.ObservedAt,"同一极值正式确认");
        }
        return ("期末待定",null,"截至演练结束仍无结论");
    }

    public SignalRevision? CandidateFor(SignalRevision entry)
    {
        if(entry.Pending)return entry;
        if(entry.SlotPosition==0 || entry.CandidateAt==null)return null;
        var prior=history[slots[Slot(entry.Signal)][entry.SlotPosition-1]];
        return prior.Pending && ExtremeKey(prior.Signal)==ExtremeKey(entry.Signal)?prior:null;
    }
    public SignalRevision? FinalReplacement(SignalRevision entry){
        var slot=slots[Slot(entry.Signal)];
        bool withdrawn=entry.Cause==RevisionCause.FinalEndpoint;
        int other=entry.SlotPosition+(withdrawn?1:-1);
        if((uint)other>=(uint)slot.Count)return null;
        var record=history[slot[other]];
        return record.ObservedAt==entry.ObservedAt && record.Signal.LegStart==entry.Signal.LegStart &&
            (withdrawn || record.Cause==RevisionCause.FinalEndpoint)?record:null;
    }
    public IEnumerable<SignalRevision> CandidatesBetween(long after,long until)
    {
        int end=HistoryIndex.After(history,after,static e=>e.ObservedAt);
        foreach(var indices in slots){
            int i=indices.BinarySearch(end);
            for(i=Math.Max(0,(i<0?~i:i)-1);i<indices.Count;i++){
                var e=history[indices[i]];
                if(e.ObservedAt>until)break;
                if(e.Pending && (i+1==indices.Count || history[indices[i+1]].ObservedAt>after))yield return e;
            }
        }
    }
    public IEnumerable<SignalRevision> Changes(long after,long until)
    {
        int i=HistoryIndex.After(history,after,static e=>e.ObservedAt);
        while(i<history.Count && history[i].ObservedAt<=until)yield return history[i++];
    }
    internal IEnumerable<SignalRevision> EntryCandidates(long after,long through) =>
        Changes(after,through).Where(e=>e.Pending && e.Signal.Valid && NextAt(e)!=e.ObservedAt);
    public SignalRevision[] Until(long at)
    {
        int end=HistoryIndex.After(history,at,static e=>e.ObservedAt);
        return history.GetRange(0,end).ToArray();
    }
    // 同一腿可以数次换端点。首见时钟必须以这一端点的时间和价格为准。
    public static IEnumerable<(SignalRevision Revision,long ExtremeSeen)> WithExtremeClock(IEnumerable<SignalRevision> entries)
    {
        var first=new Dictionary<(EventScope Scope,bool RangeBased,long Leg,int Kind,int Side,int Follow,long Extreme,decimal Price),long>();
        foreach(var entry in entries){
            var p=entry.Signal;
            var key=(p.Scope,p.RangeBased,p.LegStart??p.ExtremeTime,p.Kind,p.Side,p.FollowLevel,p.ExtremeTime,p.Price);
            if(!first.TryGetValue(key,out long at))first.Add(key,at=entry.ObservedAt);
            yield return (entry,at);
        }
    }
    void Write(SignalEvent p,long at,SignalPhase phase,RevisionCause why,bool screened=false)
    {
        int slot=Slot(p);
        var previous=latest[slot];
        bool same=previous.HasValue && previous.Value.Signal.LegStart==p.LegStart;
        var key=ExtremeKey(p);
        if(phase is SignalPhase.Candidate or SignalPhase.Revised)candidates.TryAdd(key,at);
        long? candidateAt=candidates.TryGetValue(key,out long first)?first:null;
        var entry=new SignalRevision(p,at,same?previous!.Value.FirstSeen:at,same?previous!.Value.Version+1:1,phase,why,candidateAt){SlotPosition=slots[slot].Count,Screened=screened};
        slots[slot].Add(history.Count);
        latest[slot]=entry;history.Add(entry);
        if(phase is SignalPhase.Candidate or SignalPhase.Revised)open|=1<<slot;else open&=~(1<<slot);
    }
    void Withdraw(int slot,long at,RevisionCause why)=>Write(latest[slot]!.Value.Signal,at,SignalPhase.Withdrawn,why);
    internal SignalEvent? PendingFirst(int side)=>latest[side>0?0:1] is {Pending:true} entry?entry.Signal:null;
    internal void WithdrawMomentum(SignalEvent point,long at)=>Write(point,at,SignalPhase.Withdrawn,RevisionCause.MomentumResumed);
    public void Break(long at)
    {
        for(int i=0;open!=0 && i<latest.Length;i++)if((open&(1<<i))!=0)Withdraw(i,at,RevisionCause.Gap);
        Array.Clear(latest);
    }
    static RevisionCause Cause(SignalRejection rejection)=>rejection switch{
        SignalRejection.EndGuard=>RevisionCause.EndGuard,SignalRejection.FirstGuard=>RevisionCause.FirstGuard,
        SignalRejection.CoreTouch=>RevisionCause.CoreTouch,SignalRejection.InternalExtreme=>RevisionCause.InternalExtreme,
        SignalRejection.MomentumResumed=>RevisionCause.MomentumResumed,_=>RevisionCause.Geometry};
    public void Final(SignalEvent p)
    {
        int slot=Slot(p);var prev=latest[slot];
        if((open&(1<<slot))!=0 && prev is {} pending && ExtremeKey(pending.Signal)!=ExtremeKey(p))
            Withdraw(slot,p.ConfirmedAt,pending.Signal.LegStart==p.LegStart?RevisionCause.FinalEndpoint:RevisionCause.Replaced);
        if(!p.Valid && prev is SignalRevision old && old.Signal.LegStart==p.LegStart && old.Phase==SignalPhase.Withdrawn &&
            old.Cause==Cause(p.Rejection) && ExtremeKey(old.Signal)==ExtremeKey(p))return;
        bool screened=!p.Valid && !(prev is {Pending:true} active && ExtremeKey(active.Signal)==ExtremeKey(p));
        Write(p,p.ConfirmedAt,p.Valid?SignalPhase.Confirmed:SignalPhase.Withdrawn,Cause(p.Rejection),screened);
    }
    public void Reconcile(ReadOnlySpan<SignalEvent> candidates,long at,bool rangeBased=false)
    {
        int present=0;
        foreach(var p in candidates)
        {
            if(p.RangeBased!=rangeBased)continue;
            int slot=Slot(p),bit=1<<slot;
            if(!p.Valid){
                if(p.Rejection is SignalRejection.InternalExtreme or SignalRejection.MomentumResumed &&
                    (open&bit)!=0 && latest[slot] is {} prior && ExtremeKey(prior.Signal)==ExtremeKey(p))
                    Write(p,at,SignalPhase.Withdrawn,Cause(p.Rejection));
                continue;
            }
            present|=bit;
            if((open&bit)!=0)
            {
                var old=latest[slot]!.Value.Signal;
                if(old.LegStart!=p.LegStart)Withdraw(slot,at,RevisionCause.Replaced);
                else
                {
                    if((old with {ConfirmedAt=p.ConfirmedAt})!=p)Write(p,at,SignalPhase.Revised,RevisionCause.Geometry);
                    continue;
                }
            }
            Write(p,at,SignalPhase.Candidate,RevisionCause.Geometry);
        }
        int lost=open&~present;
        for(int i=0;lost!=0 && i<latest.Length;i++)if((lost&(1<<i))!=0)Withdraw(i,at,RevisionCause.Replaced);
    }
    internal static RevisionCause? PriceBreach(SignalEvent p,decimal low,decimal high)
    {
        if(p.Kind==3 && p.Center is ZoneBand z && (p.Side>0?low<=z.High:high>=z.Low))return RevisionCause.CoreTouch;
        if(p.Kind==2 && p.ReferencePrice is decimal guard && (p.Side>0?low<guard:high>guard))return RevisionCause.FirstGuard;
        return (p.Side>0?low<p.Price:high>p.Price)?RevisionCause.EndGuard:null;
    }
    public void ObserveBar(PriceBar b,long at)
    {
        for(int i=0;open!=0 && i<latest.Length;i++)
        {
            if((open&(1<<i))==0)continue;
            var p=latest[i]!.Value.Signal;
            if(PriceBreach(p,b.Low,b.High) is {} cause)Withdraw(i,at,cause);
        }
    }
}


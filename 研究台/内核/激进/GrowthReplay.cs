using static MarketSync.MarginPlan;

namespace MarketSync;

// Forked at 2.2.1 because both stable replays, their fixtures and the original
// aggressive benchmark are hash-locked. No settings here are read by those accounts.
// The rounding, margin, cross-position reserve and path audit are shared.
internal sealed class GrowthReplay
{
    const long M=Candle.Minute;
    readonly FiveMinuteStudy.Market[] pair;
    readonly HorizonOrder[][]? swings;
    readonly GrowthSpec spec;
    readonly RangeState state;
    readonly SettlementBook marks;
    readonly MarginPlan plan;
    readonly decimal fee,slip,through,buffer;
    readonly int delay;
    readonly bool fast;
    readonly Func<int,int,bool>? omit;
    readonly long epoch,start;
    readonly int length;
    readonly List<Fill> trades=[];
    readonly List<Equity> curve=[];
    readonly int[] counts;
    readonly decimal[] net;
    int signals,busy,rejected,posted,canceled,streak,halts,liquidations;
    long day=-1;
    long? hit;
    decimal cash=Initial,peak=Initial,minimum=Initial,dayBase=Initial;
    decimal drawdown,adverseDrawdown,maxExposure,peakMargin;
    decimal? coverage;
    bool locked;
    sealed class Slot
    {
        internal int Side,Direction,Route,Decision,Entered,Lots,MaxMinutes,Votes;
        internal decimal Bid,Ask,StopDistance,TargetDistance,ProtectAt,Quantity,Entry,Target,Stop,FirstStop;
        internal decimal Paid,EntryImpact,Reserved,Equity,Mark,PriorMinuteVolume;
        internal bool Pending,Ambiguous,Swing,Elevated;
        internal string Label="";
    }
    readonly Slot[] slots=[new(),new()];

    internal GrowthReplay(TwoClockStudy prepared,HorizonOrder[][]? swings,GrowthSpec spec,
        FiveMinuteStudy.Costs costs,bool fast=true,Func<int,int,bool>? omit=null)
    {
        pair=prepared.Short;state=prepared.State;this.swings=swings;marks=prepared.Settlement;
        this.spec=spec;plan=spec.Plan;this.fast=fast;this.omit=omit;
        if(costs.Active!=costs.Passive)throw new ArgumentException("双周期研究使用相同的开平仓费率");
        fee=costs.Active;slip=costs.Slip;through=costs.Through;delay=costs.Delay?1:0;
        buffer=Math.Max(.0018m,2*(fee+slip));
        epoch=pair[0].Bars[0].Time;start=epoch+60*M;
        length=pair[0].Bars.Length;
        if(length<=60 || (length-60)%1440!=0)throw new InvalidDataException("须提供完整的 24 小时样本");
        counts=new int[(length-60)/1440];net=new decimal[counts.Length];
    }
    decimal MarketEntry(decimal open,int side,int k)=>Round(open*(1+side*slip),-side,Tick(k));
    static bool Crossed(Slot b,decimal open)=>
        b.Direction>=0 && open<=b.Bid || b.Direction<=0 && open>=b.Ask;

    void Place(int i,decimal equity)
    {
        decimal reserved=0,gross=0;
        int j=i/5;
        for(int k=0;k<2;k++)
        {
            var s=slots[k];
            s.Pending=false;
            if(s.Side==0)continue;
            decimal mark=marks.Open(k,i);
            reserved+=s.Quantity*(Math.Max(0,s.Side*(mark-s.Stop))+mark*buffer);
            gross+=s.Quantity*mark;
        }
        for(int k=0;k<2;k++)
        {
            var s=slots[k];
            var slow=swings?[k][j]??default;
            var q=pair[k].Signals[j];
            if(slow.Side==0 && (!fast || q.Setup==null))continue;
            signals++;
            if(s.Side!=0){busy++;continue;}
            if(locked || streak>=plan.Streak || (omit?.Invoke(k,j)??false)){rejected++;continue;}
            decimal open=pair[k].Bars[i].Open,nominal;
            s.Swing=slow.Side!=0;
            s.Votes=slow.Votes;
            s.Elevated=!s.Swing && state[j];
            if(s.Swing)
            {
                s.Direction=slow.Side;
                s.Route=6+k;
                s.StopDistance=slow.StopBp/10000m;
                s.TargetDistance=slow.TargetBp/10000m;
                s.MaxMinutes=slow.MaxMinutes;s.ProtectAt=0;
                s.Label=pair[k].Symbol+" "+slow.Label;
                nominal=MarketEntry(open,slow.Side,k);
            }
            else
            {
                decimal mid=pair[k].Bars[i-1].Close;
                s.Direction=q.Direction;
                s.Bid=Round(mid*(1-q.Distance),1,Tick(k));
                s.Ask=Round(mid*(1+q.Distance),-1,Tick(k));
                s.Route=pair[k].Routes?[j]??(k==0?5:1);
                s.StopDistance=q.Risk;s.TargetDistance=q.Target;
                s.MaxMinutes=q.MaxMinutes;s.ProtectAt=q.ProtectAt;
                if(spec.Adjustment(s.Route) is { } change)
                {
                    // Offset is in whole ticks of the prior close. Never adjust
                    // from price movement in the minute used to check this fill.
                    decimal nearer=decimal.Truncate(mid*change.CloserBp/10000/Tick(k))*Tick(k);
                    s.Bid+=nearer;s.Ask-=nearer;
                    if(change.MaxMinutes>0)s.MaxMinutes=Math.Min(s.MaxMinutes,change.MaxMinutes);
                    if(change.ProtectBp>0)s.ProtectAt=change.ProtectBp/10000m;
                }
                if(s.Bid>=mid || s.Ask<=mid || Crossed(s,open)){rejected++;continue;}
                s.Label=pair[k].Symbol+" "+q.Setup;
                nominal=s.Direction==1?s.Bid:s.Ask;
            }
            // The trade minute is unknown when sizing. Use only the last complete 5m candle.
            decimal volume=0;
            for(int u=i-5;u<i;u++)volume+=pair[k].Bars[u].Volume;
            s.PriorMinuteVolume=decimal.Round(volume/5,8,MidpointRounding.ToEven);
            var sizing=slow.Alternate?spec.Alternate??throw new InvalidDataException("缺少风险分档"):plan;
            (s.Lots,s.Reserved)=sizing.Size(k,s.Route,s.Elevated,equity,peak,dayBase,reserved,gross,
                nominal,s.StopDistance,fee,buffer,s.PriorMinuteVolume);
            if(s.Lots==0){rejected++;continue;}
            s.Quantity=s.Lots*Step(k);s.Equity=equity;
            reserved+=s.Reserved;gross+=s.Quantity*nominal;
            s.Pending=true;s.Decision=i;posted++;
        }
    }

    // A later open can invalidate the entire block, never resize a past quote.
    bool Room(int t,decimal equity)
    {
        decimal gross=0;
        for(int k=0;k<2;k++)
        {
            var s=slots[k];
            if(s.Side!=0)gross+=s.Quantity*marks.Open(k,t);
            else if(s.Pending)gross+=s.Quantity*(s.Swing?MarketEntry(pair[k].Bars[t].Open,s.Direction,k):
                s.Direction==1?s.Bid:s.Ask);
        }
        return gross*(1/Leverage+2*fee)<=equity*plan.MarginPercent/100;
    }

    void Enter(int k,int t,int i)
    {
        var s=slots[k];
        if(!s.Pending || t<i+delay)return;
        ref readonly var b=ref pair[k].Bars[t];
        // A market order is immediate-or-cancel. A resting order retains
        // only its original validity. No print means no simulated match.
        if(b.Volume<=0){if(s.Swing)s.Pending=false;return;}
        int side=s.Direction;
        decimal tick=Tick(k),price;
        s.Ambiguous=false;
        if(s.Swing)price=MarketEntry(b.Open,side,k);
        else
        {
            if(delay!=0 && t==i+1 && Crossed(s,b.Open)){s.Pending=false;return;}
            bool down=side>=0 && b.Low<=s.Bid*(1-through),up=side<=0 && b.High>=s.Ask*(1+through);
            if(!down && !up)return;
            s.Ambiguous=down && up;
            side=down?1:-1;
            price=down?s.Bid:s.Ask;
        }
        s.EntryImpact=s.Swing?s.Quantity*Math.Abs(price-b.Open):0;
        s.Pending=false;s.Entered=t;s.Entry=price;s.Side=side;s.Paid=0;
        s.Mark=marks.Open(k,t);
        s.FirstStop=s.Stop=Round(price*(1-side*s.StopDistance),side,tick);
        s.Target=Round(price*(1+side*s.TargetDistance),-side,tick);
        cash-=s.Quantity*price*fee;
        counts[(t-60)/1440]++;
    }

    // Joint worst marks are deliberately checked before stops. The path of two
    // intraminute extremes is unknown. A breach closes both assets and stops the run.
    bool Forced(int t,decimal equity)
    {
        decimal adverse=cash,value=0,notional=0;
        for(int k=0;k<2;k++)
        {
            var s=slots[k];
            if(s.Side==0)continue;
            decimal mark=marks.Adverse(k,t,s.Side);
            adverse+=s.Side*s.Quantity*(mark-s.Entry);
            value+=s.Quantity*mark;
            notional+=s.Quantity*s.Entry;
        }
        if(value<=0)return false;
        decimal cover=adverse/(value*(Maintenance+Math.Max(.0005m,fee)));
        coverage=coverage==null?cover:Math.Min(coverage.Value,cover);
        adverseDrawdown=Math.Max(adverseDrawdown,1-adverse/peak);
        maxExposure=Math.Max(maxExposure,notional/Math.Max(equity,.000000001m));
        peakMargin=Math.Max(peakMargin,notional/Leverage);
        return cover<=1;
    }
    void Settle(int k,int t,Slot s)
    {
        decimal rate=marks.Funding(k,t);
        if(rate==0)return;
        decimal due=s.Side*s.Quantity*marks.Close(k,t)*rate;
        cash-=due;s.Paid+=due;
    }
    void Manage(int k,int t,bool force)
    {
        var s=slots[k];
        int side=s.Side;
        if(side==0)return;
        ref readonly var b=ref pair[k].Bars[t];
        decimal raw,tick=Tick(k);
        bool limit=false;
        string reason;
        if(force)
        {
            decimal worst=marks.Adverse(k,t,side);
            raw=side>0?Math.Min(b.Low,worst):Math.Max(b.High,worst);
            reason="强平";
        }
        else if(b.Volume<=0)
        {
            Settle(k,t,s);
            if(t==length-1)throw new InvalidDataException("样本末分钟没有实际成交，持仓不能按空白收盘价平仓。请更换截止时间。");
            return;
        }
        else if(t-s.Entered>=s.MaxMinutes){raw=b.Open;reason="恢复成交后到期退出";}
        else if(s.Ambiguous){raw=s.Stop;reason="同分钟双向穿价";}
        else if(side*(b.Open-s.Stop)<=0){raw=b.Open;reason=s.Stop!=s.FirstStop?"跳空保护止损":"跳空止损";}
        else if(side*((side>0?b.Low:b.High)-s.Stop)<=0){raw=s.Stop;reason=s.Stop!=s.FirstStop?"保护止损":"止损";}
        else if(t>s.Entered && side*((side>0?b.High:b.Low)-s.Target)>=s.Target*through)
        {
            raw=s.Target;limit=!s.Swing;reason=limit?"限价止盈":"主动止盈";
        }
        else
        {
            Settle(k,t,s);
            if(t==length-1){reason="期末退出";raw=b.Close;}
            else if(t-s.Entered+1>=s.MaxMinutes){reason="期限退出";raw=b.Close;}
            else
            {
                if(s.ProtectAt>0 && side*(b.Close-s.Entry)>=s.Entry*s.ProtectAt)
                    s.Stop=Round(s.Entry*(1+side*.0015m),side,tick);
                return;
            }
        }
        decimal actual=limit?raw:Round(raw*(1-side*slip),side,tick);
        decimal exitFee=s.Quantity*actual*(force?Math.Max(.0005m,fee):fee);
        decimal fees=s.Quantity*s.Entry*fee+exitFee;
        decimal gross=side*s.Quantity*(actual-s.Entry);
        decimal change=gross-fees-s.Paid;
        cash+=gross-exitFee;
        if(change>0)streak=0;
        else if(change<0 && ++streak==plan.Streak)halts++;
        net[(s.Entered-60)/1440]+=change;
        trades.Add(new Fill(epoch+s.Decision*M,epoch+s.Entered*M,b.Time+M,side,s.Label,reason,
            pair[k].Bars[s.Decision-1].Close,pair[k].Bars[s.Entered].Open,s.Entry,s.FirstStop,s.Target,actual,
            s.Quantity,gross,fees,s.Paid,change,null,null,null,null,pair[k].Symbol+"-USDT-SWAP")
        {
            ExitSlippage=s.Quantity*Math.Abs(actual-raw),
            Execution=new(s.Swing?"swing":"fast",s.Route,s.Votes,s.Elevated,s.EntryImpact,raw,
                s.Quantity*s.Entry/Leverage,s.Equity,s.Reserved,s.Mark,s.Lots,s.PriorMinuteVolume,s.Stop)
        });
        s.Side=0;
    }

    decimal EquityAt(int t,bool close)
    {
        decimal equity=cash;
        for(int k=0;k<2;k++)
        {
            var s=slots[k];
            if(s.Side!=0)equity+=s.Side*s.Quantity*((close?marks.Close(k,t):marks.Open(k,t))-s.Entry);
        }
        return equity;
    }

    void StepMinute(int t,int i)
    {
        long now=epoch+t*M;
        decimal equity=EquityAt(t,false);
        long today=(now+480*M)/MarketArchive.Day;
        if(today!=day){day=today;dayBase=equity;streak=0;locked=false;}
        decimal guard=dayBase*(1-plan.DailyLimit/10000m);
        if(equity<=guard)locked=true;
        if(t==i)Place(i,equity);
        bool ready=!locked && streak<plan.Streak;
        if(ready && t>i && (slots[0].Pending || slots[1].Pending) && !Room(t,equity))
        {
            canceled+=(slots[0].Pending?1:0)+(slots[1].Pending?1:0);
            ready=false;
        }
        if(ready){Enter(0,t,i);Enter(1,t,i);}
        else slots[0].Pending=slots[1].Pending=false;
        bool force=Forced(t,equity);
        Manage(0,t,force);Manage(1,t,force);
        if(force)liquidations++;
        equity=EquityAt(t,true);
        peak=Math.Max(peak,equity);
        minimum=Math.Min(minimum,equity);
        drawdown=Math.Max(drawdown,1-equity/peak);
        if(equity<=guard)locked=true;
        if(equity>=Goal)hit??=now+M;
    }

    internal Run Evaluate(string id,string name,string description,CancellationToken token,bool rebuild=true)
    {
        if(curve.Count!=0)throw new InvalidOperationException("每次比较需要独立的账户");
        curve.Add(new(start,Initial));
        int period=counts.Length<=7?1:counts.Length<=31?6:counts.Length<=180?24:counts.Length<=390?48:288;
        for(int j=12;j<length/5;j++)
        {
            if(j%1024==0)token.ThrowIfCancellationRequested();
            int i=j*5;
            bool active=slots[0].Side!=0 || slots[1].Side!=0 ||
                fast && (pair[0].Signals[j].Setup!=null || pair[1].Signals[j].Setup!=null) ||
                swings!=null && (swings[0][j].Side!=0 || swings[1][j].Side!=0);
            if(liquidations==0 && active)
                for(int t=i;t<i+5;t++)
                {
                    if(t>i && slots[0].Side==0 && slots[1].Side==0 && !slots[0].Pending && !slots[1].Pending)break;
                    StepMinute(t,i);
                    if(liquidations>0)break;
                }
            if((j+1-12)%period==0 || i+5==length)
                curve.Add(new(epoch+(i+5L)*M,EquityAt(i+4,true)));
        }
        if(slots.Any(s=>s.Side!=0) || counts.Sum()!=trades.Count || signals!=posted+rejected+busy ||
           Math.Abs(cash-Initial-trades.Sum(t=>t.Net))>1e-12m || Math.Abs(net.Sum()-trades.Sum(t=>t.Net))>1e-12m)
            throw new InvalidDataException("模拟账户未平或成本、信号与逐笔不符");
        var days=counts.Select((n,i)=>new Day(start+i*MarketArchive.Day,n,net[i])).ToArray();
        var slow=trades.Where(t=>t.Execution!.Horizon=="swing").ToArray();
        var quick=trades.Where(t=>t.Execution!.Horizon=="fast").ToArray();
        static decimal Minutes(Fill[] a)=>a.Length>0?a.Average(t=>(t.ExitAt-t.EntryAt)/(decimal)M):0;
        var details=new MarginStats(quick.Length,slow.Length,quick.Sum(t=>t.Net),slow.Sum(t=>t.Net),Minutes(quick),Minutes(slow),
            adverseDrawdown,peakMargin,maxExposure,coverage,liquidations,hit,halts,canceled,
            trades.Count>0?trades.Min(t=>t.Net):0,trades.Count>0?trades.Max(t=>t.Net):0,minimum,peak);
        var run=new Run(id,name,description,signals,busy,rejected,trades.Sum(t=>t.Net),trades.Sum(t=>t.Gross),
            trades.Sum(t=>t.Fees),trades.Sum(t=>t.Funding),drawdown,days,curve.ToArray(),trades.ToArray())
            {Quotes=posted,Risk=details};
        if(!rebuild)return run;
        var path=CapitalPath.Rebuild(run,pair,fee,marks);
        if(Math.Abs(path.Minimum.Amount-minimum)>1e-12m)
            throw new InvalidDataException("最低权益与分钟重建不符");
        return run with {Costs=CostCheck.From(run),Path=path};
    }
}

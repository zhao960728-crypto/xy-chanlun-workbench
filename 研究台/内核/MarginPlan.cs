namespace MarketSync;

internal sealed record ExecutionDetail(string Horizon,int Route,int SwingVotes,bool Elevated,decimal EntrySlippage,
    decimal RawExit,decimal InitialMargin,decimal QuoteEquity,decimal ReservedLoss,decimal MarkOpen,int Lots,
    decimal PriorMinuteVolume,decimal StopAtExit);
internal sealed record MarginStats(int FastCount,int SwingCount,decimal FastNet,decimal SwingNet,
    decimal FastAverageMinutes,decimal SwingAverageMinutes,decimal AdverseDrawdown,decimal PeakInitialMargin,
    decimal MaxExposure,decimal? MinCoverage,int ForcedExits,long? HitAt,int StreakStops,
    int CanceledForMargin,decimal WorstTrade,decimal BestTrade,decimal MinimumEquity,decimal PeakEquity)
{
    public decimal EndingEquity=>MarginPlan.Initial+FastNet+SwingNet;
    public decimal Multiple=>EndingEquity/MarginPlan.Initial;
    public decimal Gap=>Math.Max(0,MarginPlan.Goal-EndingEquity);
}

// All risk settings are basis points of mark-to-market equity unless explicitly named.
// Normal / volatile route order: ETH reversal A, ETH reversal B, ETH pullback,
// ETH breakout, BTC reversal. End-of-window equity never enters sizing.
internal sealed record MarginPlan(string Id,int[] Normal,int[] Elevated,int SwingBtc,int SwingEth,
    int DailyLimit,int Streak,int BrakeStart,int BrakeEnd,int FloorPercent,
    int LotsPer100,int Exposure,int MarginPercent=95,int ParticipationBp=100)
{
    internal const decimal Initial=100m,Goal=10000m,Leverage=50m,Maintenance=.004m;
    internal static readonly MarginPlan Stable=new("stable",[18,20,22,115,60],[15,15,30,25,40],
        160,165,300,4,150,900,35,100,5);
    internal static readonly MarginPlan Aggressive=new("aggressive",[30,225,50,1100,700],[60,60,200,120,200],
        1200,1100,2500,3,1600,2500,30,2000,20);
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public DrawdownBudget? Budget {get;init;}
    internal static readonly MarginPlan Guarded=Aggressive with
    {
        Id="stable",SwingBtc=2500,SwingEth=2500,Budget=new(1000,96,6)
    };

    internal static decimal Step(int k)=>k==0?.0001m:.001m;
    internal static decimal Tick(int k)=>k==0?.1m:.01m;
    internal static decimal Round(decimal value,int side,decimal tick)=>
        (side>0?decimal.Floor(value/tick):decimal.Ceiling(value/tick))*tick;
    internal static int MaxLots(int k)=>k==0?100000:500000;
    internal int RiskBp(int route,bool elevated)=>route switch
    {
        6=>SwingBtc,7=>SwingEth,>=1 and <=5=>(elevated?Elevated:Normal)[route-1],
        _=>throw new ArgumentException("未知风险类别")
    };
    internal decimal Scale(decimal equity,decimal peak)
    {
        if(BrakeStart==0)return 1m;
        var lossBp=(1-equity/peak)*10000;
        return Math.Clamp((BrakeEnd-lossBp)/(BrakeEnd-BrakeStart),FloorPercent/100m,1m);
    }

    internal (int Lots,decimal Risk) Size(int k,int route,bool elevated,decimal equity,decimal peak,decimal day,
        decimal reserved,decimal gross,decimal price,decimal distance,decimal fee,decimal buffer,decimal priorMinuteVolume)
    {
        if(price<=0 || equity<=0 || peak<=0 || day<=0)return (0,0m);
        decimal perUnit=price*(distance+buffer)+Tick(k);
        decimal size=equity*Scale(equity,peak);
        decimal left=day*DailyLimit/10000+Math.Min(0,equity-day)-reserved;
        decimal risk=Math.Min(size*RiskBp(route,elevated)/10000,left);
        decimal room=Math.Min(equity*Exposure,equity*MarginPercent/100/(1/Leverage+2*fee))-gross;
        if(risk<=0 || room<=0)return (0,0m);
        decimal step=Step(k);
        decimal limit=Math.Min(MaxLots(k),size*LotsPer100/100);
        if(ParticipationBp>0)limit=Math.Min(limit,priorMinuteVolume*ParticipationBp/10000/step);
        int lots=(int)decimal.Floor(Math.Min(limit,Math.Min(risk/(perUnit*step),room/(price*step))));
        if(Budget!=null)lots=Budget.Limit(lots,route>=6,step*perUnit,equity,peak,reserved);
        return (lots,lots*step*perUnit);
    }
}

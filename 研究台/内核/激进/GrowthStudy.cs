namespace MarketSync;

// Only the second account changes. A comparison always starts two independent
// wallets and rebuilds each short-only and swing-only path with that wallet's plan.
internal sealed class GrowthStudy
{
    internal const string Version="XY-R2.3.0";
    readonly FrameBook btc,eth;
    readonly PortfolioRequest request;
    readonly GrowthSpec model;
    internal readonly TwoClockStudy Source;
    internal readonly HorizonOrder[][] Orders;
    internal GrowthStudy(FrameBook btc,FrameBook eth,PortfolioRequest request,GrowthSpec model,
        CancellationToken token,MarketArchive? archive)
    {
        this.btc=btc;this.eth=eth;this.request=request;this.model=model;
        Source=new(btc,eth,request,token,archive);
        Orders=HorizonSignals.Build(Source,model,token);
    }

    internal Run Replay(string cost,CancellationToken token,bool fast=true,bool swing=true,
        Func<int,int,bool>? omit=null,bool rebuild=true)
    {
        if(!fast && !swing)throw new ArgumentException("至少开启一个周期");
        var name="激进 · "+model.Name;
        var id=fast?swing?"aggressive":"fastHigh":"slowHigh";
        string description;
        if(fast && swing)description=model.Plan.Budget==null?
            "百倍目标研究。历史调参回撤很大，可能耗尽本金。":"逐笔限制剩余风险。目标回撤 10%，跳空或最小下单量仍可能使其超限。";
        else
        {
            name=fast?"激进 · 只做短线":"激进 · 只做长线";
            description=fast?"仅用本组五分钟挂单与保护规则。":"仅用本组确认后的长线信号，按本组风险参数独立回放。";
        }
        return new GrowthReplay(Source,swing?Orders:null,model,TwoClockStudy.Costs(cost),fast,omit)
            .Evaluate(id,name,description,token,rebuild);
    }

    internal object Report(string cost,CancellationToken token)
    {
        var fees=TwoClockStudy.Costs(cost);
        bool guarded=request.Revision==DrawdownBudget.Version;
        var low=guarded?MarginPlan.Guarded:MarginPlan.Stable;
        var runs = new Run[6];
        ParallelRun.Invoke(token,
            () => runs[0] = Source.Evaluate(low, fees, "stable", guarded ? "稳健组 · 控仓" : "稳健组", "双周期。以每年日均 3 单和 10% 回撤为研究目标。", token),
            () => runs[1] = Replay(cost, token),
            () => runs[2] = Source.Evaluate(low, fees, "shortOnly", "只做短线", "稳健仓位，只看五分钟三路信号。", token, slow: false),
            () => runs[3] = Source.Evaluate(low, fees, "swingOnly", "只做长线", "稳健仓位，只看 12 小时和日线。", token, fast: false),
            () => runs[4] = Replay(cost, token, swing: false),
            () => runs[5] = Replay(cost, token, fast: false));
        var sample=request.Sample switch {"early"=>"前 70%","late"=>"后 30%",_=>"完整区间"};
        var venue=btc.Venue;
        string note=$"{sample} · 历史模拟。激进组已使用 OKX 2020 年至 2026 年 12 月 26 日的行情筛选。切换起点和留段仍有样本重叠。";
        if(venue!="OKX")note+=" 同期跨市场检验沿用 OKX 模拟成本和合约规格。";
        if(Source.Settlement.HasEstimates)note+=" 部分标记价或资金费为估算，详见覆盖记录。";
        var execution=TwoClockStudy.Execution+"新版激进组不在零成交量分钟撮合。无量时市价开单取消，到期退出顺延至恢复成交的首个开盘，仍结算资金费和检查强平。";
        if(guarded)execution+="稳健组跨年控仓采用 10% 回撤预算，短线分 96 份、长线分 6 份。";
        if(model.Plan.Budget is { } cap)execution+=$"激进组限制可用风险。按发单时的标记权益减此前最高收盘权益的 {100-cap.DistanceBp/100m}%，再减已占用风险，短线分 {cap.FastParts} 份、长线分 {cap.SwingParts} 份。余量不足一手停开，可能长期停手。";
        string strategy=GrowthCatalog.Description(model)+SwingModel.Description+CrossYearModel.Description;
        var settlements=Source.Settlement.Sources;
        return new
        {
            version=Version,engine="BTC + ETH 50 倍永续 · "+fees.Name,
            sampleNote=note,execution,strategy,
            parameters=new
            {
                market="BTC-ETH-SWAP",tf=5,at=Source.Boundary,request.Days,request.Sample,cost,request.Revision,
                aggressive=model.Id,aggressiveVersion=Version,aggressiveSpec=model,
                capital=MarginPlan.Initial,leverage=MarginPlan.Leverage,goal=MarginPlan.Goal,margin="cross",
                fee=fees.Active*10000,slip=fees.Slip*10000,through=fees.Through*10000,fees.Delay,
                funding="observed",direction="both",dailyTarget=3,drawdownTarget=.10m,venue,
                maintenance=MarginPlan.Maintenance,forcedFee=Math.Max(.0005m,fees.Active),
                btcQty=MarginPlan.Step(0),ethQty=MarginPlan.Step(1),btcTick=MarginPlan.Tick(0),ethTick=MarginPlan.Tick(1),
                btcCap=MarginPlan.MaxLots(0),ethCap=MarginPlan.MaxLots(1),
                plans=new[]{low,model.Plan},rules=CrossYearModel.Rules,elevatedRules=CrossYearModel.ElevatedRules,
                rangeDays=RangeState.Days,rangeBp=RangeState.ThresholdBp,
                swing=new {hours=new[]{12,24},lookback=SwingModel.Lookback,etherDays=SwingModel.EtherDays,volumeDays=SwingModel.VolumeDays,impulseDays=SwingModel.ImpulseDays,
                    stopBp=SwingModel.StopBp,targetBp=SwingModel.TargetBp,hold=SwingModel.HoldMinutes}
            },
            Source.Boundary,warmupFrom=Source.Warmup,Source.Start,Source.End,Source.Split,runs,
            settlements,regimes=Source.State.Changes,
            dataSha256=new {btc=btc.Fingerprint(Source.End,Source.Warmup),eth=eth.Fingerprint(Source.End,Source.Warmup),
                btcSettlement=settlements[0].Sha256,ethSettlement=settlements[1].Sha256}
        };
    }
}

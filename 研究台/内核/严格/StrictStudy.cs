namespace MarketSync;

internal sealed class StrictStudy
{
    internal const string Version="XY-R2.4.0";
    readonly FrameBook btc,eth;
    readonly PortfolioRequest request;
    readonly StrictStrategy model;
    internal readonly TwoClockStudy Source;
    internal readonly StrictInputs Inputs;
    internal StrictStudy(FrameBook btc,FrameBook eth,PortfolioRequest request,StrictStrategy model,
        CancellationToken token,MarketArchive? archive)
    {
        this.btc=btc;this.eth=eth;this.request=request;this.model=model;
        Source=new(btc,eth,request,token,archive);
        Inputs=new(btc,eth,Source,model,token);
    }

    internal Run Replay(string cost,CancellationToken token,out MatchStats stats,bool fast=true,bool swing=true,
        Func<int,int,bool>? omit=null,bool rebuild=true)
    {
        if(!fast && !swing)throw new ArgumentException("至少开启一个周期");
        var name="激进 · "+model.Name;
        var id=fast?swing?"aggressive":"fastHigh":"slowHigh";
        string description=fast && swing?"分配剩余风险额度。严格模拟限量成交，回撤和频率均可能不达标。":
            fast?"只保留本版短线信号与成交约束。":"只保留本版收盘后确认的长线信号与成交约束。";
        if(!swing || !fast)name=fast?"激进 · 只做短线":"激进 · 只做长线";
        var engine=new StrictReplay(Source,Inputs,model,TwoClockStudy.Costs(cost),fast,swing,omit);
        var run=engine.Evaluate(id,name,description,token,rebuild);
        stats=engine.Stats;
        return run;
    }

    internal object Report(string cost,CancellationToken token)
    {
        var fees=TwoClockStudy.Costs(cost);
        bool guarded=request.Revision==DrawdownBudget.Version;
        var low=guarded?MarginPlan.Guarded:MarginPlan.Stable;
        var runs = new Run[6];
        MatchStats combined = null!, quick = null!, macro = null!;
        ParallelRun.Invoke(token,
            () => runs[0] = Source.Evaluate(low, fees, "stable", guarded ? "稳健组 · 控仓" : "稳健组", "双周期。以每年日均 3 单和 10% 回撤为研究目标。", token),
            () => runs[1] = Replay(cost, token, out combined),
            () => runs[2] = Source.Evaluate(low, fees, "shortOnly", "只做短线", "稳健仓位，只看五分钟三路信号。", token, slow: false),
            () => runs[3] = Source.Evaluate(low, fees, "swingOnly", "只做长线", "稳健仓位，只看 12 小时和日线。", token, fast: false),
            () => runs[4] = Replay(cost, token, out quick, swing: false),
            () => runs[5] = Replay(cost, token, out macro, fast: false));
        var sample=request.Sample switch {"early"=>"前 70%","late"=>"后 30%",_=>"完整区间"};
        var venue=btc.Venue;
        string revision=model.Id switch {"priority"=>PriorityCatalog.Version,"boost"=>BoostCatalog.Version,_=>Version};
        string note=$"{sample} · 离线回测。激进组沿用旧研究信号，在 2020–2023 年开发，2024 年选型，之后仅复核。既有规则曾接触后续历史。";
        if(model.Id=="priority")note=$"{sample} · 欧易长线优先。已用全段历史调整各周期退出参数，未独立盲测。";
        if(model.Id=="restart")note=$"{sample} · 跨起点试验已参考全时段回测表现，属于追加调参，不能当作盲测。";
        if(model.Id=="boost")note=$"{sample} · 长线增配试验沿用跨起点信号，已参考历史失败窗口调参。币安低频对照另算。";
        if(venue!="OKX")note+=" 同期跨市场检验沿用 OKX 模拟成本和合约规格。";
        if(Source.Settlement.HasEstimates)note+=" 有标记价或资金费估算，详见数据覆盖。";
        var execution=TwoClockStudy.Execution+"仅激进组增加以下限制。每币开平共用实交量的 1%，入场余量取消，退出逐分钟等待，未退出部分继续承担风险。零量不撮合，最后 60 分钟预留给退出，余仓未清不报收益。"+
            $"激进组预热取起点前连续可用历史，最多 {StrictInputs.HistoryDays} 天加 60 分钟。此前峰值的 {model.BudgetBp/100m}% 为风险预算，扣除已有回撤与已占用风险，短线分 {model.FastParts} 份、长线分 {model.SwingParts} 份，按信号再调整。总剩余额度不足一手时停开。";
        if(model.Id=="priority")execution+=PriorityCatalog.Description;
        if(model.Id=="boost")execution+="激进仓位按发单前标记权益计算。若低于此前峰值的 95.2%，短线分配乘 0.50，长线分配乘 1.35。仍受总风险、保证金和成交量限制。";
        if(guarded)execution+="稳健组跨年控仓沿用原 10% 回撤预算。";
        string strategy="稳健组使用原先信号和 60 分钟预热。激进组按已收盘的双币振幅与相对走势调整挂单，长线先于短线。具体优先级、仓位和费用随本次回测导出。"+(model.Id=="priority"?"长线沿用已确认的多周期信号，原趋势的退出参数见成交说明。":SwingModel.Description)+CrossYearModel.Description;
        var settlements=Source.Settlement.Sources;
        return new
        {
            version=revision,engine="BTC + ETH 50 倍永续 · "+fees.Name,
            sampleNote=note,execution,strategy,
            parameters=new
            {
                market="BTC-ETH-SWAP",tf=5,at=Source.Boundary,request.Days,request.Sample,cost,request.Revision,
                aggressive=model.Id,aggressiveVersion=revision,aggressiveSpec=model,
                modelSha256=model.Id switch {"priority"=>PriorityCatalog.LockSha256,"boost"=>BoostCatalog.LockSha256,"restart"=>RestartCatalog.LockSha256,_=>StrictCatalog.LockSha256},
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
            strict=new {historyFrom=Inputs.From,historyDays=StrictInputs.HistoryDays,regimes=Inputs.Regimes,participation=.01m,
                finalMinutes=60,aggressive=combined,fastHigh=quick,slowHigh=macro},
            settlements,regimes=Source.State.Changes,
            dataSha256=new {btc=btc.Fingerprint(Source.End,Source.Warmup),eth=eth.Fingerprint(Source.End,Source.Warmup),
                strictBtc=Inputs.BtcSha,strictEth=Inputs.EthSha,btcSettlement=settlements[0].Sha256,ethSettlement=settlements[1].Sha256}
        };
    }
}

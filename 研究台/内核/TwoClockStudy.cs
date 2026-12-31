namespace MarketSync;

// Only public OHLCV, public settlement snapshots and a historical time bound enter this class.
// Quotes are shared between independent accounts. Positions and cash are never shared between plans.
internal sealed class TwoClockStudy
{
    internal const string Execution="仅 BTC、ETH USDT 永续。两币共用模拟全仓 100 U，50 倍计算初始保证金。每币最多一仓，同币有新长线信号时优先考虑长线。"+
        "五分钟收盘后以单向或双边互斥限价挂五分钟。跳空按不利价，同分钟双向穿价按止损计，入场分钟不止盈。保护止损从下一分钟生效。"+
        "预留止损、较高的双边成本与一个报价单位。单次入场不超过刚收盘五分钟线的每分钟平均成交量的 1%。按标记权益、日损余额、保证金、首档和敞口限制向下取整。北京时间零点重置日损基准与连亏次数。"+
        "收盘回撤逐分钟计算，另以两币同分钟最差标记价预估全仓强平，先于止损检查。触发时按最差价加滑点结清并停止。未模拟排队、深度、交易所部分减仓或档位历史变化。"+
        "长线双边主动成交。穿价用于限价成交和止盈判断。毛收益已扣主动滑点，净收益再扣手续费与有符号资金费。资金费按结算后首个分钟结束记账。"+
        "日均按区间全部 24 小时段计算，每日统计按开仓日归集。各方案均独立从 100 U 重置，各组的长短线单独对照使用本组仓位。";
    internal readonly FiveMinuteStudy.Market[] Short;
    internal readonly SwingModel.Order[][] Swing;
    internal readonly SettlementBook Settlement;
    internal readonly RangeState State;
    internal readonly long Start,End,Boundary,Warmup,Split;

    internal TwoClockStudy(FrameBook btc,FrameBook eth,PortfolioRequest p,CancellationToken token,MarketArchive? archive)
    {
        if(btc.Id!="BTC-USDT-SWAP" || eth.Id!="ETH-USDT-SWAP" || btc.Venue!=eth.Venue ||
            archive!=null && archive.Venue!=btc.Venue)throw new ArgumentException("请使用同一来源的 BTC、ETH 永续");
        if(!DrawdownBudget.Supported(p.Revision) || p.At<=0 || p.At%Candle.Minute!=0 || p.Days is <2 or >2600 ||
            p.Sample is not ("all" or "early" or "late"))throw new ArgumentException("请检查双周期模拟参数");
        Boundary=FrameBook.Floor(Math.Min(p.At,Math.Min(btc.End,eth.End)),5);
        long begin=Boundary-p.Days*MarketArchive.Day;
        Split=begin+p.Days*7/10*MarketArchive.Day;
        Start=p.Sample=="late"?Split:begin;
        End=p.Sample=="early"?Split:Boundary;
        Warmup=Start-60*Candle.Minute;
        token.ThrowIfCancellationRequested();
        FiveMinuteStudy.Market btcRaw = null!, ethRaw = null!;
        ParallelRun.Invoke(token,
            () => btcRaw = FiveMinuteStudy.Prepare("BTC", btc.MinuteRange(Warmup, End), Start, End),
            () => ethRaw = FiveMinuteStudy.Prepare("ETH", eth.MinuteRange(Warmup, End), Start, End));
        FiveMinuteStudy.Market[] raw = [btcRaw, ethRaw];
        token.ThrowIfCancellationRequested();
        Short=CrossYearModel.Apply(raw,out var state);
        State=state;
        Swing=SwingModel.Build(raw);
        token.ThrowIfCancellationRequested();
        Settlement=new(raw,archive,token);
    }

    internal static FiveMinuteStudy.Costs Costs(string code)=>code switch
    {
        "same"=>FiveMinuteStudy.Normal,
        "stress"=>FiveMinuteStudy.Stress,
        "delay"=>FiveMinuteStudy.Normal with {Name="同费率延迟1分钟",Delay=true},
        "stress-delay"=>FiveMinuteStudy.Stress with {Name="高成本延迟1分钟",Delay=true},
        _=>throw new ArgumentException("费用方案无效")
    };

    internal Run Evaluate(MarginPlan plan,FiveMinuteStudy.Costs fees,string id,string name,string description,
        CancellationToken token,bool fast=true,bool slow=true,Func<int,int,bool>? omit=null,bool rebuild=true)
    {
        token.ThrowIfCancellationRequested();
        return new LeverageReplay(Short,State,slow?Swing:null,Settlement,plan,fees,fast,omit)
            .Evaluate(id,name,description,token,rebuild);
    }
}

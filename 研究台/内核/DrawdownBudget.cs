namespace MarketSync;

// An additional cap after all existing risk, balance, quantity and volume checks.
// It cannot create orders that the plan rejected, or increase a quoted size.
internal sealed record DrawdownBudget(int DistanceBp,int FastParts,int SwingParts)
{
    internal const string Version="XY-R2.2.1-guard";
    internal static bool Supported(string? version)=>version is CrossYearModel.Version or Version;
    internal const string Explanation="稳健组采用跨年控仓。可用风险等于发单时的标记权益减此前最高收盘权益的 90%，再减当前持仓和已预留报价的风险。"+
        "短线每笔按剩余额度的 1/96 计算，长线按 1/6 计算。在原计划允许开仓且总余额度够一份时，分配不足一份按一份计算。"+
        "若连一份都无法覆盖则不再开单，可能长期没有成交。最低份数、跳空和实际费用可能使回撤超出预期。激进组不使用此项限制。";

    internal int Limit(int lots,bool swing,decimal lossOne,decimal equity,decimal peak,decimal reserved)
    {
        if(lots<=0 || lossOne<=0 || equity<=0 || peak<=0)return 0;
        decimal remaining=equity-peak*(1-DistanceBp/10000m)-reserved;
        if(remaining<lossOne)return 0;
        int parts=swing?SwingParts:FastParts;
        decimal cap=Math.Max(1m,decimal.Floor(remaining/(lossOne*parts)));
        return (int)Math.Min((decimal)lots,cap);
    }
}

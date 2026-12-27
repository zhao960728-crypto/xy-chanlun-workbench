using static MarketSync.MarginPlan;

namespace MarketSync;

internal sealed record QuoteFlow(int Length,int Pace,int Low,int High,int Step);

internal sealed record StrictStrategy(string Id,string Name,MarginPlan Plan,int BudgetBp,int FastParts,int SwingParts,
    int[] Factors,int BtcHold,int EthHold,int BtcDistance,int EthDistance,int Arms,QuoteFlow? Flow,
    bool WithSwingBase,HorizonRule[] Rules)
{
    // First take the least of all existing exchange, cash and day constraints.
    // A minimum lot may consume more than one fraction, but never more than the
    // total remaining budget. Do not count a quote that rounds down to zero.
    internal (int Lots,decimal Risk) Size(int k,int route,bool elevated,int tag,
        decimal equity,decimal peak,decimal day,decimal reserved,decimal gross,
        decimal price,decimal distance,decimal fee,decimal buffer,decimal volume)
    {
        var (lots,_)=Plan.Size(k,route,elevated,equity,peak,day,reserved,gross,price,distance,fee,buffer,volume);
        if(lots<=0)return (0,0);
        decimal unit=(price*(distance+buffer)+Tick(k))*Step(k);
        decimal available=equity-peak*(1-BudgetBp/10000m)-reserved;
        if(available<unit)return (0,0);
        decimal share=available/(route>=6?SwingParts:FastParts);
        if(Id=="boost")share*=BoostCatalog.Scale(route,equity,peak);
        if(Id=="priority")share*=PriorityCatalog.Scale(route,equity,peak);
        if(tag>0)share*=Factors[tag-1]/100m;
        int qty=(int)Math.Min(lots,Math.Max(1m,decimal.Floor(share/unit)));
        return (qty,qty*unit);
    }
}

internal readonly record struct StrictQuote(int Route,int Side,decimal Bid,decimal Ask,decimal Risk,
    decimal Target,int Hold,decimal Protect,bool Elevated,int Tag,string Label);

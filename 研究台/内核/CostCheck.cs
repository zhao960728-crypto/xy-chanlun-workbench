namespace MarketSync;

// A resting limit requires penetration. It is not an adverse market-price adjustment.
// Gross = pre-slip P&L - slippage. Net = gross - fees - signed funding.
internal sealed record RouteCosts(string Name,int Entries,int Wins,decimal BeforeSlip,decimal Slippage,
    decimal Fees,decimal Funding,decimal Net);

internal sealed record CostCheck(decimal BeforeSlip,decimal Slippage,decimal TotalCost,decimal? ProfitFactor,
    decimal MedianDaily,int MaxInactiveDays,int TargetEntries,bool MeetsTarget,RouteCosts[] Routes,
    int Windows30,int Frequency30,int Profitable30,int Both30,
    decimal Turnover,decimal? BreakEvenExtraBp,decimal NetWithExtra2Bp)
{
    internal static CostCheck From(Run run)
    {
        static decimal Impact(Fill t)=>t.ExitSlippage!.Value+(t.Execution?.EntrySlippage??0m);
        var groups=run.Trades.GroupBy(t=>t.Label).Select(g=>new RouteCosts(g.Key,g.Count(),g.Count(t=>t.Net>0),
            g.Sum(t=>t.Gross+Impact(t)),g.Sum(Impact),g.Sum(t=>t.Fees),
            g.Sum(t=>t.Funding),g.Sum(t=>t.Net))).OrderByDescending(g=>g.Entries).ThenBy(g=>g.Name,StringComparer.Ordinal).ToArray();
        decimal slip=groups.Sum(g=>g.Slippage),before=groups.Sum(g=>g.BeforeSlip),cost=slip+run.Fees+run.Funding;
        decimal turnover=run.Trades.Sum(t=>(t.Entry+t.Exit)*t.Quantity);
        decimal pos=run.Trades.Where(t=>t.Net>0).Sum(t=>t.Net),neg=-run.Trades.Where(t=>t.Net<0).Sum(t=>t.Net);
        var n=run.Dates.Select(d=>d.Entries).Order().ToArray();
        int streak=0,gap=0,freq=0,profit=0,both=0,entries=0;
        decimal pnl=0;
        for(int i=0;i<run.Dates.Length;i++)
        {
            var day=run.Dates[i];
            streak=day.Entries==0 ? streak+1 : 0;
            gap=Math.Max(gap,streak);
            entries+=day.Entries;
            pnl+=day.Net;
            if(i>=30)
            {
                entries-=run.Dates[i-30].Entries;
                pnl-=run.Dates[i-30].Net;
            }
            // Retrospective cohorts by open time. Never used in signal or execution logic.
            if(i<29) continue;
            if(entries>=90) freq++;
            if(pnl>0) profit++;
            if(entries>=90 && pnl>0) both++;
        }
        const decimal epsilon=0.00000000000001m;
        if (n.Length==0 || slip<0 || Math.Abs(before-cost-run.Net)>epsilon || Math.Abs(pos-neg-run.Net)>epsilon ||
            groups.Sum(g=>g.Entries)!=run.Entries || Math.Abs(groups.Sum(g=>g.Net)-run.Net)>epsilon)
            throw new InvalidDataException("组合成本核对失败");
        return new(before,slip,cost,neg>0?pos/neg:null,(n[(n.Length-1)/2]+n[n.Length/2])/2m,gap,
            3*n.Length,run.Entries>=3*n.Length,groups,Math.Max(0,n.Length-29),freq,profit,both,
            turnover,turnover>0?run.Net*10000/turnover:null,run.Net-turnover*.0002m);
    }
}

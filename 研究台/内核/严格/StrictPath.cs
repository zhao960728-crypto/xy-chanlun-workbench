namespace MarketSync;

internal readonly record struct ExitPortion(long At,decimal Quantity,decimal Raw,decimal Actual,
    decimal ExitFee,decimal Volume,bool AfterSettlement);
internal sealed record DividedExit(int Parent,string Market,long At,int Delay,ExitPortion[] Pieces);
internal sealed record MatchStats(int Unfilled,int Trimmed,int Deferred,int DeferredMinutes,
    int MaxDelay,int Pieces,int SizeRejected,DividedExit[] Divided);

// Independently rebuild a time series from the completed fills. Partial exits
// realise money immediately while the remainder continues to carry funding.
internal static class StrictPath
{
    const long M=Candle.Minute;
    const decimal Tolerance=0.000000000001m;

    static long NextYear(int year)=>new DateTimeOffset(year+1,1,1,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();

    internal static CapitalPath Rebuild(Run run,FiveMinuteStudy.Market[] markets,decimal entryFee,SettlementBook settlement,DividedExit[] split)
    {
        var a=markets[0].Bars;
        long start=a[60].Time,end=a[^1].Time+M;
        if(split.Length==0)return CapitalPath.Rebuild(run,markets,entryFee,settlement);
        var children=split.ToDictionary(p=>p.Parent,p=>p.Pieces);
        var groups=markets.Select(m=>run.Trades.Select((x,id)=>(Fill:x,Id:id))
            .Where(x=>x.Fill.Market==m.Symbol+"-USDT-SWAP").OrderBy(x=>x.Fill.EntryAt).ToArray()).ToArray();
        foreach(var item in split)
        {
            var trade=run.Trades[item.Parent];
            if(item.Pieces.Sum(p=>p.Quantity)!=trade.Quantity || item.Pieces[^1].At!=trade.ExitAt ||
               item.Pieces.Sum(p=>p.ExitFee)+trade.Entry*trade.Quantity*entryFee!=trade.Fees ||
               item.Pieces.Sum(p=>(p.Actual-trade.Entry)*trade.Side*p.Quantity)!=trade.Gross)
                throw new InvalidDataException("退出分笔金额不符");
        }
        decimal[] cleared=[0,0],left=[0,0];
        int[] portion=[0,0];
        int[] index=[0,0];
        decimal[] funding=[0,0];
        decimal settled=run.Curve[0].Amount,highest=settled,depth=0;
        decimal opening=settled,yearHigh=settled,yearDepth=0;
        long highAt=start,longest=0,yearStart=start;
        long? recovery=null;
        bool below=false;
        Equity top=new(start,highest),bottom=top,cashTop=top,cashBottom=top,minimum=top;
        int year=DateTimeOffset.FromUnixTimeMilliseconds(start).Year,entries=0,curveIndex=1;
        long until=Math.Min(end,NextYear(year));
        decimal attributed=0;
        var years=new List<YearShare>();
        for(int i=60;i<a.Length;i++)
        {
            long now=a[i].Time,at=now+M;
            decimal openMark=0;
            for(int k=0;k<2;k++)
            {
                if(index[k]==groups[k].Length)continue;
                var (trade,id)=groups[k][index[k]];
                if(now<trade.EntryAt)continue;
                if(now==trade.EntryAt)
                {
                    entries++;attributed+=trade.Net;
                    cleared[k]=0;left[k]=trade.Quantity;portion[k]=0;
                }
                if(at==trade.ExitAt)
                {
                    settled+=trade.Net;
                    funding[k]=0;
                    index[k]++;
                }
                else
                {
                    decimal close=settlement.Close(k,i),rate=settlement.Funding(k,i);
                    decimal liable=left[k];
                    if(children.TryGetValue(id,out var parts) && portion[k]<parts.Length && parts[portion[k]].At==at)
                    {
                        var done=parts[portion[k]++];
                        left[k]-=done.Quantity;
                        cleared[k]+=trade.Side*done.Quantity*(done.Actual-trade.Entry)-done.ExitFee;
                        if(!done.AfterSettlement)liable=left[k];
                    }
                    funding[k]+=close*trade.Side*liable*rate;
                    openMark+=cleared[k]+left[k]*trade.Side*(close-trade.Entry)-trade.Quantity*entryFee*trade.Entry-funding[k];
                }
            }
            decimal balance=settled+openMark;
            if(balance<minimum.Amount)minimum=new(at,balance);
            if(highest-balance>cashTop.Amount-cashBottom.Amount)
            {
                cashTop=new(highAt,highest);
                cashBottom=new(at,balance);
            }
            if(balance>=highest)
            {
                if(below)longest=Math.Max(longest,(at-highAt)/M);
                if(recovery==null && depth>0 && balance>=top.Amount)recovery=at;
                highest=balance;
                highAt=at;
                below=false;
            }
            else
            {
                below=true;
                longest=Math.Max(longest,(at-highAt)/M);
                decimal loss=1-balance/highest;
                if(loss>depth)
                {
                    depth=loss;
                    top=new(highAt,highest);
                    bottom=new(at,balance);
                    recovery=null;
                }
            }
            yearHigh=Math.Max(yearHigh,balance);
            yearDepth=Math.Max(yearDepth,1-balance/yearHigh);
            if(at==until)
            {
                years.Add(new(year,yearStart,at,opening,balance,entries,attributed,yearDepth));
                yearStart=at;until=Math.Min(end,NextYear(++year));
                opening=yearHigh=balance;
                entries=0;attributed=yearDepth=0;
            }
            if(curveIndex<run.Curve.Length && run.Curve[curveIndex].At==at &&
                Math.Abs(run.Curve[curveIndex++].Amount-balance)>Tolerance)
                throw new InvalidDataException("逐笔重建的分钟净值与净值曲线不符");
        }
        if(curveIndex!=run.Curve.Length || index.Sum()!=run.Entries || years.Sum(y=>y.Entries)!=run.Entries ||
           Math.Abs(depth-run.Drawdown)>Tolerance || Math.Abs(settled-run.Curve[0].Amount-run.Net)>Tolerance ||
           Math.Abs(years.Sum(y=>y.Net)-run.Net)>Tolerance || Math.Abs(years.Sum(y=>y.EntryNet)-run.Net)>Tolerance)
            throw new InvalidDataException("逐笔重建的年度净额或回撤不一致");
        return new(top,bottom,recovery,longest,years.ToArray(),cashTop,cashBottom,minimum);
    }
}

namespace MarketSync;

internal sealed record YearShare(int Year,long Start,long End,decimal OpenEquity,decimal CloseEquity,
    int Entries,decimal EntryNet,decimal Drawdown)
{
    public decimal Days=>(End-Start)/(decimal)MarketArchive.Day;
    public decimal Daily=>Entries/Days;
    public decimal Net=>CloseEquity-OpenEquity;
}

// Verify the simulator's minute-close drawdown independently. Never read this summary while trading.
// Carry marks across UTC year boundaries. Only the comparison high for each year's own drawdown resets.
internal sealed record CapitalPath(Equity Peak,Equity Trough,long? RecoveredAt,long LongestBelowMinutes,
    YearShare[] Years,Equity CashPeak,Equity CashTrough,Equity Minimum)
{
    const long M=Candle.Minute;
    const decimal Tolerance=0.000000000001m;
    public decimal Amount=>Peak.Amount-Trough.Amount;
    public decimal MaxCashLoss=>CashPeak.Amount-CashTrough.Amount;
    public decimal Drawdown=>Amount/Peak.Amount;

    static long NextYear(int year)=>new DateTimeOffset(year+1,1,1,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();

    internal static CapitalPath Rebuild(Run run,FiveMinuteStudy.Market[] markets,decimal entryFee,SettlementBook? settlement=null)
    {
        var a=markets[0].Bars;
        long start=a[60].Time,end=a[^1].Time+M;
        var groups=markets.Select(m=>run.Trades.Where(t=>t.Market==m.Symbol+"-USDT-SWAP")
            .OrderBy(t=>t.EntryAt).ToArray()).ToArray();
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
                var trade=groups[k][index[k]];
                if(now<trade.EntryAt)continue;
                if(now==trade.EntryAt){entries++;attributed+=trade.Net;}
                if(at==trade.ExitAt)
                {
                    settled+=trade.Net;
                    funding[k]=0;
                    index[k]++;
                }
                else
                {
                    decimal close=settlement?.Close(k,i)??markets[k].Bars[i].Close;
                    decimal rate=settlement?.Funding(k,i)??(at%(480*M)==0?.0001m:0m);
                    if(rate!=0)funding[k]+=close*trade.Side*trade.Quantity*rate;
                    openMark+=trade.Quantity*(trade.Side*(close-trade.Entry)-entryFee*trade.Entry)-funding[k];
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

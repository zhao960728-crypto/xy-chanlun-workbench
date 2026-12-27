namespace MarketSync;

internal sealed record PortfolioRequest(long At,int Days,string Sample,string Cost,string Revision=CrossYearModel.Version);

// Input validation and closed-bar setup detection have no dependency on an account.
internal static class FiveMinuteStudy
{
    const long M=Candle.Minute;
    internal sealed record Market(string Symbol,PriceBar[] Bars,bool[] Quiet,FiveMinuteSignals.Signal[] Signals,
        byte[]? Routes=null);
    internal sealed record Costs(string Name,decimal Passive,decimal Active,decimal Slip,decimal Through,bool Delay=false);
    internal static readonly Costs Normal=new("同费率",0.00045m,0.00045m,0.0002m,0.0002m);
    internal static readonly Costs Stress=new("高成本",0.0005m,0.0005m,0.0004m,0.0004m);

    internal static Market Prepare(string symbol,PriceBar[] bars,long begin,long end)
    {
        if(begin%(5*M)!=0 || end<=begin || (end-begin)%(5*M)!=0 ||
           bars.Length!=60+(end-begin)/M)throw new ArgumentException($"{symbol} 需要完整区间和此前 60 分钟行情");
        var quiet=new bool[bars.Length];
        var widths=new decimal[12];
        decimal sum=0,high=0,low=0;
        for(int i=0;i<bars.Length;i++)
        {
            var b=bars[i];
            if(b.Time!=begin+(i-60L)*M || b.Low<=0 || b.High<Math.Max(b.Open,b.Close) ||
                b.Low>Math.Min(b.Open,b.Close))throw new ArgumentException($"{symbol} 第 {i+1} 根分钟行情不连续或价格异常");
            high=i%5==0?b.High:Math.Max(high,b.High);
            low=i%5==0?b.Low:Math.Min(low,b.Low);
            if(i%5!=4)continue;
            int slot=i/5%12;
            sum-=widths[slot];
            sum+=widths[slot]=high-low;
            // Label the following minute. No observations from the order window enter the signal.
            if(i>=59 && i+1<bars.Length)quiet[i+1]=12*(high-low)<sum;
        }
        return new(symbol,bars,quiet,FiveMinuteSignals.Build(symbol,bars,quiet));
    }
}

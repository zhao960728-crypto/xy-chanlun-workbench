using static MarketSync.MarginPlan;

namespace MarketSync;

// A hypothetical hit is a market feature only. It is never added to the wallet.
// Update after the preceding bar closes and before choosing this order's limit.
internal sealed class QuoteWindow(QuoteFlow settings)
{
    readonly int[] totals=new int[(settings.High-settings.Low)/settings.Step+1];
    readonly bool[,] hits=new bool[settings.Length,(settings.High-settings.Low)/settings.Step+1];
    StrictQuote previous;
    decimal mid;
    static StrictQuote Scale(StrictQuote s,decimal center,int percent)=>s with
    {
        Bid=Round(center+(s.Bid-center)*percent/100,1,.01m),
        Ask=Round(center+(s.Ask-center)*percent/100,-1,.01m)
    };

    internal StrictQuote Next(StrictQuote raw,ReadOnlySpan<PriceBar> window,int j)
    {
        int slot=(j-1)%settings.Length,selected=settings.Low;
        for(int p=0;p<totals.Length;p++)
        {
            if(hits[slot,p]){totals[p]--;hits[slot,p]=false;}
            int factor=settings.Low+p*settings.Step;
            if(previous.Route!=0)
            {
                var test=Scale(previous,mid,factor);
                bool crossed=test.Side>=0 && Math.Min(window[0].Open,window[1].Open)<=test.Bid ||
                    test.Side<=0 && Math.Max(window[0].Open,window[1].Open)>=test.Ask;
                for(int i=1;!crossed && i<5;i++)
                {
                    var b=window[i];
                    if(b.Volume<=0)continue;
                    if(test.Side>=0 && b.Low<=test.Bid*.9996m || test.Side<=0 && b.High>=test.Ask*1.0004m)
                    {
                        totals[p]++;hits[slot,p]=true;break;
                    }
                }
            }
            if(288*totals[p]>=Math.Min(settings.Length,j-12)*settings.Pace)selected=factor;
        }
        previous=raw;mid=window[^1].Close;
        return raw.Route==0 || raw.Tag>=4 || j<12+Math.Min(288,settings.Length)?raw:Scale(raw,mid,selected);
    }
}

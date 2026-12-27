namespace MarketSync;

/// Each decision consumes exactly one newly closed five-minute candle per coin.
/// State starts with the candle ending at the first decision, regardless of preheat length.
internal sealed class RangeState
{
    internal const int Days=90;
    internal const int ThresholdBp=25;
    internal const int Count=Days*288;
    internal readonly record struct Snapshot(bool Elevated,decimal EthRange,decimal BtcDayRange,decimal BtcMinuteVolume);
    internal sealed record Change(long At,bool Elevated);
    readonly Snapshot[] values;
    readonly List<Change> changes=[];
    internal bool this[int index]=>values[index].Elevated;
    internal Snapshot At(int index)=>values[index];
    internal IReadOnlyList<Change> Changes=>changes;

    internal RangeState(ReadOnlySpan<PriceBar> btc,ReadOnlySpan<PriceBar> eth=default)
    {
        if(btc.Length<13 || !eth.IsEmpty && eth.Length!=btc.Length)throw new ArgumentException("观察区间不完整");
        values=new Snapshot[btc.Length];
        decimal rolling=0,ether=0,daily=0,volume=0;
        for(int i=12;i<btc.Length;i++)
        {
            int a=i-1;
            decimal current=Range(btc[a]);
            rolling+=current;
            daily+=current;
            volume+=btc[a].Volume;
            if(!eth.IsEmpty)ether+=Range(eth[a]);
            if(i>=12+Count)
            {
                rolling-=Range(btc[a-Count]);
                if(!eth.IsEmpty)ether-=Range(eth[a-Count]);
            }
            if(i>=12+288)
            {
                daily-=Range(btc[a-288]);
                volume-=btc[a-288].Volume;
            }
            int n=Math.Min(i-11,Count),day=Math.Min(i-11,288);
            bool elevated=rolling>n*ThresholdBp;
            values[i]=new(elevated,ether/n,daily/day,volume/(5*day));
            if(i==12 || elevated!=this[i-1])changes.Add(new(btc[a].Time+5*Candle.Minute,elevated));
        }
    }

    static decimal Range(PriceBar b)=>10000*(b.High-b.Low)/b.Close;
}

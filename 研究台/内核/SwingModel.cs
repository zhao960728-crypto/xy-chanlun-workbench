namespace MarketSync;

// Decision indices refer to the FIRST minute after the closed 12h or daily candle.
// Votes only select a side. All horizon signals use the same stop/target/expiry.
internal static class SwingModel
{
    internal const int Lookback=14,EtherDays=21,VolumeDays=25,ImpulseDays=7,StopBp=260,TargetBp=520,HoldMinutes=7200;
    internal const string Description=
        "长线看 UTC 的 12 小时线和日线。用刚收盘的价格穿过此前 14 天的收盘均线，前一根和当前收盘须严格分居均线两侧。"+
        "本币和另一币相对 14 天前的涨跌同向，本币的相对涨跌更强。ETH 日线还按同一条件判断 21 天均线。BTC 另看 12 小时收盘突破此前 25 天高低点且本根量达到前期均量 1.5 倍。"+
        "ETH 日线另看振幅超过此前 7 天均幅的 1.75 倍，实体和收盘变化同向，7 天相对 BTC 的涨跌尚未同向领先。"+
        "同一时点逐项投票，平票无长线单。信号确认后下一分钟主动入场，止损 2.6%，止盈 5.2%，最多 5 天。持有时不加仓。";
    internal readonly record struct Order(int Side,int Votes);
    internal static Order[][] Build(FiveMinuteStudy.Market[] pair)
    {
        int n=pair[0].Bars.Length/5;
        var signals=new[]{new Order[n],new Order[n]};
        const long H=720*Candle.Minute;
        long start=pair[0].Bars[0].Time;
        var half=pair.Select(x=>FrameBook.Aggregate(x.Bars,720)).ToArray();
        for(int k=0;k<2;k++)
        {
            if(half[k].Length!=half[1-k].Length)throw new InvalidDataException("12 小时线不同步");
            var day=new List<PriceBar>(half[k].Length/2);
            var refDay=new List<PriceBar>(half[k].Length/2);
            var bars=half[k];var other=half[1-k];
            for(int i=0;i<bars.Length;i++)
            {
                long at=bars[i].Time+H;
                int j=(int)((at-start)/(5*Candle.Minute));
                if(j>=n)break;
                if(at!=other[i].Time+H || pair[k].Bars[j*5].Time!=at)
                    throw new InvalidDataException("长线决策时点异常");
                int twelve=Cross(bars.AsSpan(0,i+1),other.AsSpan(0,i+1),2*Lookback),daily=0;
                int volume=k==0?VolumeBreak(bars.AsSpan(0,i+1)):0,impulse=0,ether=0;
                if(i>0 && at%MarketArchive.Day==0)
                {
                    day.Add(bars[i-1].Extend(bars[i]));
                    refDay.Add(other[i-1].Extend(other[i]));
                    var primary=System.Runtime.InteropServices.CollectionsMarshal.AsSpan(day);
                    var secondary=System.Runtime.InteropServices.CollectionsMarshal.AsSpan(refDay);
                    daily=Cross(primary,secondary,Lookback);
                    if(k==1)
                    {
                        impulse=Impulse(primary,secondary);
                        ether=Cross(primary,secondary,EtherDays);
                    }
                }
                int side=Math.Sign(twelve+daily+volume+impulse+ether);
                if(side!=0 && j>=12)
                    signals[k][j]=new(side,(twelve==side?1:0)|(daily==side?2:0)|(volume==side?4:0)|(impulse==side?8:0)|(ether==side?16:0));
            }
        }
        return signals;
    }

    internal static int Impulse(ReadOnlySpan<PriceBar> series,ReadOnlySpan<PriceBar> reference)
    {
        if(series.Length<=ImpulseDays)return 0;
        var last=series[^1];
        var prev=series.Slice(series.Length-ImpulseDays-1,ImpulseDays);
        int side=Math.Sign(last.Close-last.Open);
        if(side==0 || side*(last.Close-prev[^1].Close)<=0)return 0;
        decimal sum=0,high=prev[0].High,low=prev[0].Low;
        foreach(ref readonly var bar in prev)
        {
            sum+=bar.High-bar.Low;
            high=Math.Max(high,bar.High);low=Math.Min(low,bar.Low);
        }
        if(high<=low || 4*(last.High-last.Low)*ImpulseDays<=7*Math.Max(sum,.0000001m*ImpulseDays))return 0;
        decimal relative=last.Close*reference[^(ImpulseDays+1)].Close-prev[0].Close*reference[^1].Close;
        return side*relative>0?0:side;
    }

    internal static int Cross(ReadOnlySpan<PriceBar> series,ReadOnlySpan<PriceBar> reference,int count)
    {
        if(series.Length<=count)return 0;
        decimal close=series[^1].Close,peer=reference[^1].Close;
        var prev=series.Slice(series.Length-count-1,count);
        decimal earlier=reference[^(count+1)].Close;
        int side=Math.Sign(close-prev[0].Close);
        if(side==0 || side*(peer-earlier)<=0 || side*(close*earlier-prev[0].Close*peer)<=0)return 0;
        decimal total=0;
        foreach(ref readonly var b in prev)total+=b.Close;
        return side*(prev[^1].Close*count-total)<0 && side*(close*count-total)>0 ? side : 0;
    }

    internal static int VolumeBreak(ReadOnlySpan<PriceBar> series)
    {
        const int count=2*VolumeDays;
        if(series.Length<=count)return 0;
        var prev=series.Slice(series.Length-count-1,count);
        decimal high=prev[0].High,low=prev[0].Low,volume=0;
        foreach(ref readonly var b in prev)
        {
            high=Math.Max(high,b.High);low=Math.Min(low,b.Low);volume+=b.Volume;
        }
        var last=series[^1];
        if(high<=low || 2*last.Volume*count<3*Math.Max(.0000001m*count,volume))return 0;
        return last.Close>high?1:last.Close<low?-1:0;
    }
}

namespace MarketSync;

// Direction +1 bids only, -1 offers only, 0 is a mutually exclusive pair.
// A default signal has no setup and cannot place an order.
internal static class FiveMinuteSignals
{
    internal const string Description=
        "只读取此前完整 12 根 5 分钟线。窄幅指最新振幅低于 12 根均幅，震荡指首尾收盘差的绝对值小于逐根收盘变动绝对值之和的一半。"+
        "ETH 首先判断窄幅且最近 4 或 12 根震荡，满足则挂双边反转单。其次用第 1 至第 11 根收盘涨跌判断趋势，"+
        "第 11 根在 12 根均价的趋势侧或线上，第 12 根刚穿至另一侧，沿原趋势单向挂回调单。"+
        "最后判断放量突破，收盘突破前三根高低区间且成交量超过前三根均量，沿突破方向挂单等待价格回踩。"+
        "ETH 每笔 0.001，反转和回调距离 0.60%，突破距离 0.90%。回调止损 1.50%、止盈 1.25%，"+
        "反转和突破止损 1.80%、止盈 1.00%，分钟收盘浮盈达到 0.60% 后从下一分钟起将止损移到盈利侧 0.15%。"+
        "BTC 每笔 0.0001，只做窄幅且 12 根震荡、收盘处于此前 11 根区间内的反转。低于区间中点做多，高于中点做空，"+
        "挂单距离 1.20%，止损 0.60%、止盈 0.40%。两币最长持仓 480 分钟，风险预算不足时跳过。";
    internal const string Pullback="趋势回调", Breakout="突破延续", Reversal="震荡反转";
    internal readonly record struct Signal(string? Setup,int Direction,decimal Distance,
        decimal Risk,decimal Target,decimal ProtectAt,int MaxMinutes);

    internal static Signal[] Build(string symbol,PriceBar[] minutes,bool[] quiet)
    {
        var bars=new PriceBar[minutes.Length/5];
        var result=new Signal[bars.Length];
        for(int i=0;i<bars.Length;i++)
        {
            int start=i*5;
            if(i>=12)result[i]=Select(symbol,bars.AsSpan(i-12,12),quiet[start]);
            var b=minutes[start];
            for(int j=1;j<5;j++)b=b.Extend(minutes[start+j]);
            bars[i]=b;
        }
        return result;
    }

    // Only the twelve completed bars before the order window are visible.
    internal static Signal Select(string symbol,ReadOnlySpan<PriceBar> bars,bool quiet)
    {
        var last=bars[^1];
        if(symbol=="BTC")
        {
            if(!quiet || !Choppy(bars))return default;
            var (lo,hi)=Bounds(bars[..^1]);
            int side=Math.Sign(hi+lo-2*last.Close);
            if(last.Close<lo || last.Close>hi || side==0)return default;
            return new(Reversal,side,0.012m,0.006m,0.004m,0,480);
        }

        // A short or hourly path with little net displacement marks a range.
        if(quiet && (Choppy(bars[^4..]) || Choppy(bars)))
            return new(Reversal,0,0.006m,0.018m,0.01m,0.006m,480);

        // The preceding 50-minute move sets the direction. Check both
        // closes against the same completed-window mean to detect a new cross.
        decimal sum=0;
        foreach(var b in bars)sum+=b.Close;
        int trend=Math.Sign(bars[^2].Close-bars[0].Close);
        if(trend!=0 && trend*(bars.Length*bars[^2].Close-sum)>=0 &&
           trend*(sum-bars.Length*last.Close)>0)
            return new(Pullback,trend,0.006m,0.015m,0.0125m,0,480);

        var prior=bars[^4..^1];
        var (floor,ceiling)=Bounds(prior);
        int breakout=last.Close>ceiling?1:last.Close<floor?-1:0;
        if(breakout==0 || 3*last.Volume<=prior[0].Volume+prior[1].Volume+prior[2].Volume)
            return default;
        return new(Breakout,breakout,0.009m,0.018m,0.01m,0.006m,480);
    }

    static bool Choppy(ReadOnlySpan<PriceBar> bars)
    {
        decimal path=0;
        for(int i=1;i<bars.Length;i++)path+=Math.Abs(bars[i].Close-bars[i-1].Close);
        return 2*Math.Abs(bars[^1].Close-bars[0].Close)<path;
    }

    static (decimal Low,decimal High) Bounds(ReadOnlySpan<PriceBar> bars)
    {
        decimal lo=bars[0].Low,hi=bars[0].High;
        foreach(var bar in bars){lo=Math.Min(lo,bar.Low);hi=Math.Max(hi,bar.High);}
        return (lo,hi);
    }
}

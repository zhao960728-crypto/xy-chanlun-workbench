namespace MarketSync;

internal readonly record struct KdjValue(double K, double D)
{
    internal double J => 3*K - 2*D;
}
internal sealed record BoardChange(long At, string Group, string Name, double Value, double Level, int Side);

// 仅供盘面使用。递推从连续行情的起点开始，不从可视窗口的左边界重新初始化。
internal static class BoardIndicators
{
    internal const string Version = "board-2.13.2";

    internal static KdjValue[] Kdj(PriceBar[] bars, TechnicalReading[] history)
    {
        var result = new KdjValue[bars.Length];
        double k = 50, d = 50;
        for (int i = 0; i < bars.Length; i++)
        {
            if (history[i].Count < 9)
            {
                k = d = 50;
                result[i] = new(double.NaN, double.NaN);
                continue;
            }
            decimal high = bars[i].High, low = bars[i].Low;
            for (int j = i-1; j > i-9; j--)
            {
                high = Math.Max(high, bars[j].High);
                low = Math.Min(low, bars[j].Low);
            }
            double rsv = high == low ? 50 : (double)((bars[i].Close-low)/(high-low)*100);
            k += (rsv-k)/3;
            d += (k-d)/3;
            result[i] = new(k,d);
        }
        return result;
    }

    internal static double? PriorVolume(TimeFrame frame, int i)
    {
        if (frame.Indicators[i].Count <= 20) return null;
        double total = 0;
        for (int j = i-1; j >= i-20; j--) total += (double)frame.Bars[j].Volume;
        return total/20;
    }

    // 变化在源精度上判定，比较上一根时必须同属一段完整行情。仅供读图，独立于策略触发器。
    internal static void CollectChanges(TimeFrame f, int i, List<BoardChange> changes)
    {
        ref readonly var t = ref f.Indicators[i];
        if (t.Count < 2) return;
        long at = t.ClosedAt;
        void Add(string group, string name, double value, double level, int side = 0) =>
            changes.Add(new(at, group, name, value, level, side));
        void Cross(string group, string pair, double prior, double priorLine, double value, double line)
        {
            if (prior <= priorLine && value > line) Add(group,pair+" 上穿",value,line,1);
            if (prior >= priorLine && value < line) Add(group,pair+" 下穿",value,line,-1);
        }
        ref readonly var p = ref f.Indicators[i-1];
        var close = (double)f.Bars[i].Close;
        if (close > t.High20) Add("量价","突破前 20 根高点",close,t.High20,1);
        if (close < t.Low20) Add("量价","跌破前 20 根低点",close,t.Low20,-1);
        if (t.RelativeVolume >= 1.5 && p.RelativeVolume < 1.5)
            Add("量价","量比升至 1.5 以上",t.RelativeVolume,1.5);
        if (t.RelativeVolume < .8 && p.RelativeVolume >= .8)
            Add("量价","量比降至 0.8 以下",t.RelativeVolume,.8);
        if ((double)f.Bars[i-1].Close <= p.BollUpper && close > t.BollUpper)
            Add("量价","收盘上穿布林上轨",close,t.BollUpper,1);
        if ((double)f.Bars[i-1].Close >= p.BollLower && close < t.BollLower)
            Add("量价","收盘下穿布林下轨",close,t.BollLower,-1);
        if (t.Count > 50)
            Cross("趋势","EMA20 / 50",p.Ema20,p.Ema50,t.Ema20,t.Ema50);
        Cross("趋势","+DI / −DI",p.PlusDI,p.MinusDI,t.PlusDI,t.MinusDI);
        if (t.ADX >= 20 && p.ADX < 20) Add("趋势","ADX 升至 20 以上",t.ADX,20);
        if (t.ADX < 20 && p.ADX >= 20) Add("趋势","ADX 回落至 20 以下",t.ADX,20);
        if (t.Count > 34)
            Cross("动能","DIF / DEA",f.Macd[i-1].Dif,f.Macd[i-1].Dea,f.Macd[i].Dif,f.Macd[i].Dea);
        var kdj = f.Kdj;
        Cross("动能","K / D",kdj[i-1].K,kdj[i-1].D,kdj[i].K,kdj[i].D);
        if (t.Rsi14 >= 70 && p.Rsi14 < 70) Add("动能","RSI 进入超买区",t.Rsi14,70);
        if (t.Rsi14 < 70 && p.Rsi14 >= 70) Add("动能","RSI 离开超买区",t.Rsi14,70);
        if (t.Rsi14 <= 30 && p.Rsi14 > 30) Add("动能","RSI 进入超卖区",t.Rsi14,30);
        if (t.Rsi14 > 30 && p.Rsi14 <= 30) Add("动能","RSI 离开超卖区",t.Rsi14,30);
    }
}

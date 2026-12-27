namespace MarketSync;

internal sealed record Trigger(long At, int Side, decimal Close, decimal Atr, string Label,
    string? Id = null, int? Version = null, long? ExtremeAt = null, decimal? Extreme = null, SignalEvent? Guard = null);

internal sealed record Rule(string Id, string Name, string Description, Trigger[] Signals);

internal static class Signals
{
    internal static Rule[] Build(TimeFrame f, long from, long end)
    {
        var pullback = new List<Trigger>();
        var breakout = new List<Trigger>();
        int count=f.Visible(end-1);
        for (int i = Math.Max(1, f.Visible(from)-1); i < count; i++)
        {
            var t = f.Indicators[i];
            if (t.ClosedAt < from || !Usable(t)) continue;
            var prev = f.Indicators[i-1];
            double close = (double)f.Bars[i].Close, before = (double)f.Bars[i-1].Close;
            int side = t.Ema20 > t.Ema50 && before <= prev.Ema20 && close > t.Ema20 ? 1 :
                t.Ema20 < t.Ema50 && before >= prev.Ema20 && close < t.Ema20 ? -1 : 0;
            if (side != 0) pullback.Add(new(t.ClosedAt,side,f.Bars[i].Close,(decimal)t.ATR,
                side > 0 ? "多头排列，收盘上穿 EMA20" : "空头排列，收盘下穿 EMA20"));
            if (!(t.RelativeVolume >= 1.5)) continue;
            int direction = close > t.High20 ? 1 : close < t.Low20 ? -1 : 0;
            if (direction != 0) breakout.Add(new(t.ClosedAt,direction,f.Bars[i].Close,(decimal)t.ATR,
                (direction > 0 ? "突破前 20 根高点" : "跌破前 20 根低点") + $"，量比 {t.RelativeVolume:0.00}"));
        }
        return [
            new("confirmed","缠论正式点","严格笔一、二、三类确认时触发，按确认时点计算，不在极值处补开。",Chan(f,from,end,false)),
            new("preview","缠论预判点","只看当时可见的笔级候选或修订。每个信号编号只取首次有效版本，之后即使撤销仍保留原成交。",Chan(f,from,end,true)),
            new("ema","均线回调","EMA20 在 EMA50 上方时收盘从下方穿回 EMA20 做多，反向做空。",pullback.ToArray()),
            new("breakout","放量突破","收盘越过前 20 根最高或最低价，且成交量达到前 20 根均量的 1.5 倍。",breakout.ToArray())
        ];
    }

    static bool Usable(TechnicalReading t) => t.Count >= 50 && double.IsFinite(t.ATR) && t.ATR > 0;

    static Trigger[] Chan(TimeFrame f, long from, long end, bool preview)
    {
        var taken = new HashSet<string>(StringComparer.Ordinal);
        var list = new List<Trigger>();
        // Warm-up fixes the identity of earlier candidates even if the requested interval starts mid-leg.
        foreach (var r in f.Structure.Changes(preview ? 0 : from, end-1, preview))
        {
            var p = r.Signal;
            if (!p.Valid || (!preview && r.Phase != SignalPhase.Confirmed)) continue;
            int i = f.LastClosed(r.ObservedAt);
            if (i < 0 || f.Indicators[i].ClosedAt != r.ObservedAt || !Usable(f.Indicators[i])) continue;
            decimal close = f.Bars[i].Close;
            if (SignalLedger.PriceBreach(p,close,close) != null || !taken.Add(p.Id) || r.ObservedAt < from) continue;
            list.Add(new(r.ObservedAt,p.Side,close,(decimal)f.Indicators[i].ATR,
                p.Name+" · "+r.State+" v"+r.Version,p.Id,r.Version,p.ExtremeTime,p.Price,p));
        }
        // Never choose a direction using a later price. A conflicting close is ineligible for both sides.
        return list.GroupBy(x=>x.At).Where(g=>g.All(x=>x.Side==g.First().Side)).Select(g=>g.First()).ToArray();
    }
}

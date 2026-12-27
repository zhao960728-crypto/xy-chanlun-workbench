namespace MarketSync;

internal sealed record Observation(long At, long Extreme, decimal Price, string Name, int Side, string Phase,
    int Version, string Evidence, string Id);
internal sealed record Overlay(StrokeMark[] Pens, StrokeMark[] Segments, ChartZone[] Zones,
    Observation[] Pins, Observation[] Events, object? Center);
internal sealed record TrendState(string Name, int Side, string Detail);
internal sealed record TrendRow(int Tf, long? Closed, decimal? Close, TrendState State,
    double? Adx, double? Rsi, double? Volume, double? Momentum, double? Average,
    decimal? Support, decimal? Resistance, decimal[] Path);

internal static class Views
{
    static double? N(double value) => double.IsFinite(value) ? Math.Round(value, 8) : null;
    static Observation Describe(SignalRevision r) => new(r.ObservedAt, r.Signal.ExtremeTime, r.Signal.Price,
        r.Signal.Name, r.Signal.Side, r.DeskState, r.Version, r.Reason, r.Signal.Id);

    internal static Overlay Geometry(TimeFrame frame, long from, long at)
    {
        var s = frame.Structure;
        var visible = s.Changes(from, at).Where(r => r.Phase == SignalPhase.Confirmed && r.Signal.Valid);
        var last = s.Center(at);
        return new(s.Marks(from, at, false), s.Marks(from, at, true), s.Zones(from, at),
            visible.Select(Describe).ToArray(), s.Recent(at, 80).Reverse().Select(Describe).ToArray(),
            last is {} c ? new { c.Core.Low, c.Core.High, c.Formed, c.Phase, c.Units,
                active = !c.Interrupted && c.EndTime == null } : null);
    }

    // Each bar's timestamp is its OPEN. All analytic fields, including the indicator tail, use closed bars only.
    internal static object Chart(FrameBook market, int tf, long at, int count)
    {
        if (count is < 30 or > 1200) throw new ArgumentException("显示根数应在 30 至 1200 之间");
        int minuteCount = market.Cut(at);
        var f = market.Frame(tf);
        int n = f.Visible(at);
        if (n == 0) throw new InvalidDataException("该时点尚无完整周期，请改用更短的周期");
        int start = Math.Max(0,n-count);
        var bars = new object?[n-start][];
        for (int i = start; i < n; i++)
        {
            var b = f.Bars[i]; var t = f.Indicators[i]; var m = f.Macd[i];
            bars[i-start] = [b.Time,b.Open,b.High,b.Low,b.Close,b.Volume,
                N(t.Ema20),N(t.Ema50),N(t.Ema200),N(t.BollUpper),N(t.BollMid),N(t.BollLower),
                N(m.Dif),N(m.Dea),N(m.Histogram),N(t.Rsi14),N(t.ADX),N(t.PlusDI),N(t.MinusDI),N(t.ATR),N(t.RelativeVolume)];
        }
        long closed = f.Bars[n-1].Time + f.Width;
        long consecutive = f.Indicators[n-1].Count;
        return new
        {
            at, tf, closed, timely = closed == FrameBook.Floor(at,tf), consecutive,
            quote = MarketArchive.Describe(market.Id, market.Begin, market.Minutes, minuteCount),
            bars, overlay = Geometry(f, f.Bars[start].Time, closed),
            trend = Classify(f, n-1),
            gaps = market.Gaps.Where(g => g.Start < at).Select(g => new { g.Start, End = Math.Min(g.End,at) }).ToArray()
        };
    }

    internal static TrendState Classify(TimeFrame f, int i)
    {
        if (i < 0) return new("收盘缺失", 0, "当前周期缺少应有的收盘");
        var t = f.Indicators[i];
        if (t.Count < 50) return new("预热中", 0, $"连续 {t.Count} 根，需 50 根");
        if (t.ADX < 20) return new("区间震荡", 0, "ADX 低于 20，方向强度有限");
        double close = (double)f.Bars[i].Close;
        if (close > t.Ema20 && t.Ema20 > t.Ema50 && t.PlusDI > t.MinusDI)
            return new("上行趋势",1,"收盘 > EMA20 > EMA50，+DI 占优且 ADX ≥ 20");
        if (close < t.Ema20 && t.Ema20 < t.Ema50 && t.MinusDI > t.PlusDI)
            return new("下行趋势",-1,"收盘 < EMA20 < EMA50，−DI 占优且 ADX ≥ 20");
        return new("方向分歧",0,"ADX ≥ 20，价格、均线与 DI 方向未同时一致");
    }

    internal static TrendRow Trend(TimeFrame f, long at)
    {
        int i = f.LastClosed(at);
        var state = Classify(f, i);
        if (i < 0) return new(f.Period,null,null,state,null,null,null,null,null,null,null,[]);
        var t = f.Indicators[i];
        var sample = f.Bars.AsSpan(i+1-Math.Min(t.Count,40),Math.Min(t.Count,40)).ToArray();
        var window = sample.TakeLast(20);
        return new(f.Period,t.ClosedAt,f.Bars[i].Close,state,N(t.ADX),N(t.Rsi14),N(t.RelativeVolume),
            N(f.Macd[i].Histogram),N(t.Ema20), t.Count < 20 ? null : window.Min(x => x.Low),
            t.Count < 20 ? null : window.Max(x => x.High),sample.Select(x => x.Close).ToArray());
    }

    internal static object Analysis(FrameBook data, int tf, long at)
    {
        int minutes = data.Cut(at);
        var frame = data.Frame(tf);
        int i = frame.LastClosed(at);
        if (i < 0) throw new InvalidDataException("当前周期缺少完整收盘，请改选周期或补齐行情");
        var rows = FrameBook.Periods.Select(p => Trend(data.Frame(p), at)).ToArray();
        var current = rows.Single(r => r.Tf == tf);
        var t = frame.Indicators[i];
        var stats = History(frame,i,current.State);
        var geometry = Geometry(frame, frame.Bars[Math.Max(i-119,0)].Time, t.ClosedAt);
        var distances = new[] { 60, 240, 1440, 10080 }.Select(m =>
        {
            int prev = minutes-1-m;
            decimal? move = prev >= 0 && data.Minutes[prev].Time == at-(m+1)*Candle.Minute
                ? data.Minutes[minutes-1].Close / data.Minutes[prev].Close - 1 : null;
            return new { minutes = m, move };
        });
        return new
        {
            at, tf, market = data.Id, current, rows, stats, distances,
            center = geometry.Center, events = geometry.Events.Take(12), atr = N(t.ATR), ema50 = N(t.Ema50),
            previousHigh = N(t.High20), previousLow = N(t.Low20), plus = N(t.PlusDI), minus = N(t.MinusDI)
        };
    }

    // Backward selection is anchored at the cursor. The six-bar outcome must have matured before the cursor.
    internal static object History(TimeFrame frame, int i, TrendState state)
    {
        const int horizon=6;
        var rows = new List<(long Decision, long Known, decimal Move)>();
        int lower = Math.Max(49,i-2000);
        if (frame.Indicators[i].Count >= 50)
            for (int j=i-horizon; j>=lower; )
            {
                if (frame.Bars[j+horizon].Time-frame.Bars[j].Time != horizon*frame.Width ||
                    Classify(frame,j).Name != state.Name) { j--; continue; }
                rows.Add((frame.Bars[j].Time+frame.Width,frame.Bars[j+horizon].Time+frame.Width,
                    frame.Bars[j+horizon].Close/frame.Bars[j].Close-1));
                j -= horizon;
            }
        var sorted=rows.Select(x => x.Move).Order().ToArray();
        int n=rows.Count;
        return new { horizon, count=n, up=rows.Count(x=>x.Move>0), down=rows.Count(x=>x.Move<0),
            median=n==0 ? (decimal?)null : (sorted[n/2]+sorted[(n-1)/2])/2,
            earliest=n==0 ? (long?)null : rows[^1].Decision, latest=n==0 ? (long?)null : rows[0].Known };
    }
}

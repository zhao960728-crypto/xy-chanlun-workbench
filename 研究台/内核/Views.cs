namespace MarketSync;

internal sealed record Observation(long At, long Extreme, decimal Price, string Name, int Side, string Phase,
    int Version, string Evidence, string Id, int Kind, decimal Close, bool Preview);
internal sealed record BoardCenter(decimal Low, decimal High, long Formed, string Phase, int Units, bool Active);
internal sealed record CenterChange(long At, BoardCenter? Center);
internal sealed record Overlay(StrokeMark[] Pens, StrokeMark[] Segments, ChartZone[] Zones,
    Observation[] Pins, Observation[] Events, BoardCenter? Center, Observation[] InitialPending);
internal sealed record BoardReading(int Count, double? High20, double? Low20, double? MeanVolume20,
    double? AtrPercent, double? Bandwidth, double? K, double? D, double? J, string Trend);
internal sealed record TrendState(string Name, int Side, string Detail);
internal sealed record TrendRow(int Tf, long? Closed, decimal? Close, TrendState State,
    double? Adx, double? Rsi, double? Volume, double? Momentum, double? Average,
    decimal? Support, decimal? Resistance, decimal[] Path);

internal static class Views
{
    static double? N(double value) => double.IsFinite(value) ? Math.Round(value, 8) : null;
    static BoardCenter? CenterAt(Structure s, long at) => s.Center(at) is {} c ?
        new(c.Core.Low, c.Core.High, c.Formed, c.Phase, c.Units, !c.Interrupted && c.EndTime == null) : null;

    static Observation Describe(TimeFrame frame, SignalRevision r)
    {
        int i = frame.LastClosed(r.ObservedAt);
        if (i < 0 || frame.Indicators[i].ClosedAt != r.ObservedAt)
            throw new InvalidDataException("信号时刻缺少对应收盘");
        return new(r.ObservedAt, r.Signal.ExtremeTime, r.Signal.Price, r.Signal.Name,
            r.Signal.Side, r.DeskState, r.Version, r.Reason, r.Signal.Id, r.Signal.Kind,
            frame.Bars[i].Close, frame.Structure.VisiblePreview(r));
    }

    internal static Overlay Geometry(TimeFrame frame, long from, long at)
    {
        var s = frame.Structure;
        Observation Read(SignalRevision r) => Describe(frame,r);
        // from 是第一根的开盘。保留左边界之前的动态与在途版本，避免缩放时丢失预判。
        var visible = s.Changes(from+1, at).Select(Read).ToArray();
        var events = visible.Reverse().Concat(s.Recent(from,80).Reverse().Select(Read)).ToArray();
        return new(s.Marks(from, at, false), s.Marks(from, at, true), s.Zones(from, at),
            visible.Where(e => e.Phase == "确认").ToArray(), events, CenterAt(s,at),
            s.Pending(from).Select(Read).ToArray());
    }

    // Each bar's timestamp is its OPEN. All analytic fields, including the indicator tail, use closed bars only.
    internal static object Chart(FrameBook market, int tf, long at, int count, int horizon = 6,
        CancellationToken cancellation = default, MarketEnvironment? environment = null)
    {
        if (count is < 30 or > 1200) throw new ArgumentException("显示根数应在 30 至 1200 之间");
        int minuteCount = market.Cut(at);
        var f = market.Frame(tf);
        int n = f.Visible(at);
        if (n == 0) throw new InvalidDataException("该时点尚无完整周期，请改用更短的周期");
        if (tf == 5)
        {
            _ = f.TraceAlerts;
            _ = f.PriceSources;
            ParallelRun.Invoke(
                () => _ = f.Kdj,
                () => _ = market.Flow,
                () => _ = f.PriorExamples,
                () => _ = f.TimingSources,
                () => _ = market.MinuteClocks,
                () => _ = market.EdgeClocks,
                () => _ = market.CloseEvents);
        }
        else if (tf == 1)
        {
            ParallelRun.Invoke(
                () => _ = f.Kdj,
                () => _ = f.Structure,
                () => _ = market.MinuteClocks,
                () => _ = market.EdgeClocks,
                () => _ = market.CloseEvents);
        }
        int start = Math.Max(0,n-count);
        var bars = new object?[n-start][];
        var readings = new BoardReading[n-start];
        var pulses = new MarketPulse[n-start];
        var centers = new List<CenterChange>();
        var changes = new List<BoardChange>();
        var kdj = f.Kdj;
        for (int i = start; i < n; i++)
        {
            var b = f.Bars[i]; var t = f.Indicators[i]; var m = f.Macd[i];
            bars[i-start] = [b.Time,b.Open,b.High,b.Low,b.Close,b.Volume,
                N(t.Ema20),N(t.Ema50),N(t.Ema200),N(t.BollUpper),N(t.BollMid),N(t.BollLower),
                N(m.Dif),N(m.Dea),N(m.Histogram),N(t.Rsi14),N(t.ADX),N(t.PlusDI),N(t.MinusDI),N(t.ATR),N(t.RelativeVolume)];
            var k = kdj[i];
            pulses[i-start] = MarketLens.Read(market,f,i);
            BoardIndicators.CollectChanges(f,i,changes);
            readings[i-start] = new(t.Count, N(t.High20), N(t.Low20), BoardIndicators.PriorVolume(f,i),
                N(100*t.ATR/(double)b.Close), N(100*t.BollWidth), N(k.K), N(k.D), N(k.J), Classify(f,i).Name);
            var center = CenterAt(f.Structure,t.ClosedAt);
            if (centers.Count == 0 || centers[^1].Center != center) centers.Add(new(t.ClosedAt, center));
        }
        long closed = f.Bars[n-1].Time + f.Width;
        var preview = closed == FrameBook.Floor(at,tf) ? new PathStudy(f,n-1,horizon,cancellation).Preview() : null;
        long consecutive = f.Indicators[n-1].Count;
        var priceLog = ChanPriceView.Read(f, f.Bars[start].Time, closed);
        var priceTiming = ChanTiming.Read(f, f.Bars[start].Time, closed);
        return new
        {
            at, tf, closed, timely = closed == FrameBook.Floor(at,tf), consecutive,
            quote = MarketArchive.Describe(market.Id, market.Begin, market.Minutes, minuteCount),
            bars, readings, centers, changes, pulses, preview, indicatorVersion = BoardIndicators.Version,
            calibration = preview==null ? null : PulseForecast.Read(market,f,n-1,horizon,environment,null,cancellation),
            backdrop = environment==null?null:Enumerable.Range(start,n-start).Select(j=>environment.Badge(f.Indicators[j].ClosedAt)).ToArray(),
            activity = environment==null?null:Enumerable.Range(start,n-start).Select(j=>environment.Activity(market.Id[..3],f.Indicators[j].ClosedAt)).ToArray(),
            chanLog = ChanView.Read(f, f.Bars[start].Time, closed),
            priceLog, priceContext = ChanRegimes.Read(f, priceLog), priceFlow = ChanFlow.Read(market,priceLog),
            priceTiming, priceMinute = ChanMinuteTiming.Read(market, f.Bars[start].Time, closed, priceLog, priceTiming),
            priceEdge = tf==5 ? ChanMinuteTiming.ReadEdge(market,f.Bars[start].Time,closed) : null,
            minuteTape = tf==1 ? ChanMinuteTiming.Tape(market,f.Bars[start].Time,closed) : null,
            closeTrial = tf is 1 or 5 ? ChanCloseTrial.Read(market,f.Bars[start].Time,closed) : null,
            penCloses = tf==5 ? f.Structure.PenCloses(f.Bars[start].Time,closed) : null,
            overlay = Geometry(f, f.Bars[start].Time, closed),
            trend = Classify(f, f.LastClosed(at)),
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
            t.Count<34 ? null : N(f.Macd[i].Histogram),t.Count<20 ? null : N(t.Ema20), t.Count < 20 ? null : window.Min(x => x.Low),
            t.Count < 20 ? null : window.Max(x => x.High),sample.Select(x => x.Close).ToArray());
    }

    internal static object Analysis(FrameBook data, int tf, long at, int horizon = 6, long? origin = null,
        CancellationToken cancellation = default, MarketArchive? archive = null, MarketEnvironment? environment = null)
    {
        data.Cut(at);
        var frame = data.Frame(tf);
        if (origin is long pinned && (pinned <= data.Begin || pinned > at || pinned % frame.Width != 0))
            throw new ArgumentException("固定起点必须是当前时刻之前或当时的完整周期收盘");
        int i = frame.LastClosed(origin ?? at);
        if (i < 0) throw new InvalidDataException("当前周期缺少完整收盘，请改选周期或补齐行情");
        var t = frame.Indicators[i];
        long decision = t.ClosedAt;
        int minutes = data.Cut(decision);
        var rows = new TrendRow[FrameBook.Periods.Length];
        ParallelRun.For(0, FrameBook.Periods.Length, cancellation, k =>
            rows[k] = Trend(data.Frame(FrameBook.Periods[k]), decision));
        var current = rows.Single(r => r.Tf == tf);
        var stats = History(frame,i,current.State);
        var pathStudy = new PathStudy(frame,i,horizon,cancellation);
        var projection = pathStudy.Read();
        var pulse = MarketLens.Read(data,frame,i);
        var center = CenterAt(frame.Structure,decision);
        var references = MarketLens.References(frame,i,pulse.Gates,center,rows,projection.Samples);
        var events = frame.Structure.Recent(decision,12).Reverse().Select(r=>Describe(frame,r)).ToArray();
        var pending = frame.Structure.Pending(decision).Select(r=>Describe(frame,r)).ToArray();
        var formal = frame.Structure.RecentConfirmed(decision,2).Select(r=>Describe(frame,r)).ToArray();
        var turns = MarketContext.Turns(frame,i);
        var pair = archive==null ? null : MarketContext.LoadPeer(archive,frame,i,cancellation);
        var candles = frame.Bars[(i+1-Math.Min(t.Count,48))..(i+1)];
        var distances = new[] { 60, 240, 1440, 10080 }.Select(m =>
        {
            int prev = minutes-1-m;
            decimal? move = prev >= 0 && data.Minutes[prev].Time == decision-(m+1)*Candle.Minute
                ? data.Minutes[minutes-1].Close / data.Minutes[prev].Close - 1 : null;
            return new { minutes = m, move };
        });
        return new
        {
            at, tf, market = data.Id, current, rows, stats, distances, candles, consecutive = t.Count,
            pulse, references, projection, recent = pathStudy.Reference(projection), durations = pathStudy.Durations(projection),
            calibration = PulseForecast.Read(data,frame,i,horizon,environment,projection.Audit,cancellation),
            environment = environment?.Read(decision,projection,frame.Bars[i].Close,t.ATR),
            marketTrail = environment?.Timeline(decision),
            follow = origin.HasValue ? pathStudy.Follow(at) : null,
            center, events, formal, pending, turns, pair, atr = N(t.ATR), ema50 = t.Count<50 ? null : N(t.Ema50),
            previousHigh = N(t.High20), previousLow = N(t.Low20), plus = N(t.PlusDI), minus = N(t.MinusDI),
            bandwidth = N(t.BollWidth)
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

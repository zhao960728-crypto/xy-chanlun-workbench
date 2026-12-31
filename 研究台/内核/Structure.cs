namespace MarketSync;

/// <summary>Strict strokes are the only decision scale. Segments provide visual context.</summary>
internal sealed class Structure
{
    readonly TimeFrame frame;
    readonly CenterEngine centers;
    readonly List<StrokeMark> pens = [], segments = [];
    readonly SignalRevision[] journal;
    readonly SignalRevision[] candidates;
    readonly double[] upArea, downArea;
    readonly List<TurnProgress> progress = [];
    internal IEnumerable<TurnProgress> Progress => progress;
    internal (string Status,long? At,string Note) Outcome(SignalRevision r,long through) =>
        centers.Ledger.Outcome(r,through);

    internal Structure(TimeFrame input)
    {
        frame = input;
        var bars = frame.Bars;
        upArea = new double[bars.Length+1];
        downArea = new double[bars.Length+1];
        var turns = new StrokeDirection(StrokeMode.Strict);
        var segment = new SegmentBuilder();
        var fractals = new List<StrokeMark>();
        centers = new(Energy, RangeAfter, EventScope.Create(frame.Market, frame.Period, LinkBasis.Stroke))
        {
            HistogramTail = HistogramTail,
            CrossesParent = (start, end, at) =>
            {
                int j = HistoryIndex.After(segments, start, x => x.Time);
                return j < segments.Count && segments[j].Time < end && segments[j].ConfirmedAt <= at;
            }
        };
        int chain = 0;
        for (int i=0; i<bars.Length; i++)
        {
            var bar = bars[i];
            long at = bar.Time + frame.Width;
            if (i > 0 && bars[i-1].Time + frame.Width != bar.Time)
            {
                centers.Break(pens.Count, at, bars[i-1].Time + frame.Width);
                turns = new();
                segment = new();
                chain++;
            }
            double h = frame.Macd[i].Histogram;
            upArea[i+1] = upArea[i] + Math.Max(0, h);
            downArea[i+1] = downArea[i] + Math.Max(0, -h);
            centers.Ledger.ObserveBar(bar, at);
            centers.RangeLedger.ObserveBar(bar, at);
            int first = pens.Count;
            if (turns.Observe(bar, at, chain, pens, fractals))
            {
                for (int j = first; j < pens.Count; j++) segment.Add(pens, j, segments);
                for (int j = first; j < pens.Count; j++) centers.Add(pens, j);
                centers.ObserveDraft(pens, turns.Draft, at);
            }
            if (h != 0) centers.ObserveMomentum(at, Math.Sign(h));
            if (centers.Ledger.HasPending)
            {
                var state=turns.Progress(i);
                int follow=centers.Ledger.PendingFollow(state.Side);
                if (follow>0 && turns.Draft is {} draft)
                    state=state with { Crosses=segment.WouldCross(pens,draft.To with {ConfirmedAt=at},follow) };
                progress.Add(state);
            }
        }
        // A slot may change more than once at a close. Only its final visible candidate is actionable.
        journal = centers.Ledger.Until(long.MaxValue);
        candidates = centers.Ledger.EntryCandidates(0, long.MaxValue).ToArray();
    }

    double Energy(StrokeMark a, StrokeMark b, int side)
    {
        int first = frame.Visible(a.Time + frame.Width), last = frame.Visible(b.Time + frame.Width);
        var area = side > 0 ? upArea : downArea;
        return last > first ? area[last] - area[first] : 0;
    }

    ZoneBand? RangeAfter(long extreme, long known)
    {
        int first = frame.Visible(extreme + frame.Width), n = frame.Visible(known);
        if (first >= n) return null;
        decimal low = decimal.MaxValue, high = decimal.MinValue;
        for (int i = first; i < n; i++)
        {
            low = Math.Min(low, frame.Bars[i].Low);
            high = Math.Max(high, frame.Bars[i].High);
        }
        return new(low, high);
    }

    double HistogramTail(long extreme, long known, int side)
    {
        int i = frame.Visible(extreme + frame.Width)-1, n = frame.Visible(known);
        if (i < 0 || i >= n || frame.Bars[i].Time != extreme || frame.Macd[i].Histogram*side <= 0) return 0;
        double sum=0;
        for (++i; i < n && frame.Bars[i].Time == frame.Bars[i-1].Time+frame.Width; i++)
        {
            double h = frame.Macd[i].Histogram*side;
            if (h <= 0) break;
            sum += h;
        }
        return sum;
    }

    internal IEnumerable<SignalRevision> Changes(long start, long through, bool previewOnly = false)
    {
        var data = previewOnly ? candidates : journal;
        int i = HistoryIndex.After(data, start - 1, x => x.ObservedAt);
        for (; i < data.Length && data[i].ObservedAt <= through; i++) yield return data[i];
    }

    internal SignalRevision[] Recent(long through, int limit)
    {
        int n = HistoryIndex.After(journal, through, x => x.ObservedAt);
        return journal[Math.Max(0,n-limit)..n];
    }

    internal IEnumerable<SignalRevision> RecentConfirmed(long through, int limit)
    {
        int n = HistoryIndex.After(journal, through, x => x.ObservedAt);
        for (int j=n-1; j>=0 && limit>0; j--)
        {
            if (journal[j].Phase!=SignalPhase.Confirmed) continue;
            yield return journal[j];
            limit--;
        }
    }

    // 各槽位只取指定收盘结束时仍然有效的版本。不能靠固定长度的最近事件列表推断。
    internal IEnumerable<SignalRevision> Pending(long at) =>
        centers.Ledger.CandidatesBetween(at, at).Where(r => r.Signal.Valid);

    internal bool VisiblePreview(SignalRevision r) =>
        r.Pending && r.Signal.Valid && centers.Ledger.NextAt(r) != r.ObservedAt;

    internal CenterReading? Center(long at) => centers.MovementAt(at);
    // 主图裁剪按极值位置取笔。计时另按真实确认时刻，保留左窗之前最后一次，避免误报结构停滞。
    internal long[] PenCloses(long start,long at)
    {
        int i=Math.Max(0,HistoryIndex.After(pens,start,x=>x.ConfirmedAt)-1);
        int end=HistoryIndex.After(pens,at,x=>x.ConfirmedAt);
        var times=new List<long>();
        for(;i<end;i++)
        {
            long t=pens[i].ConfirmedAt;
            if(times.Count==0 || times[^1]!=t)times.Add(t);
        }
        return times.ToArray();
    }
    internal ChartZone[] Zones(long start, long at) => centers.Between(start, at, at);
    internal StrokeMark[] Marks(long start, long at, bool upper)
    {
        var list = upper ? segments : pens;
        int n = HistoryIndex.After(list, at, x => x.ConfirmedAt);
        // Never let a later confirmation with an earlier extreme displace the visible left anchor.
        if (n == 0 || list[n-1].Time < start) return [];
        int i = Math.Max(0, HistoryIndex.After(list, start - 1, x => x.Time) - 1);
        return list.GetRange(i, n-i).ToArray();
    }
}

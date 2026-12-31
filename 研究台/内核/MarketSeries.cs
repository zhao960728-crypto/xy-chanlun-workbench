using System.Buffers.Binary;
using System.Collections.Concurrent;
using System.Security.Cryptography;

namespace MarketSync;

internal sealed partial class FrameBook
{
    const long M = Candle.Minute;
    internal readonly string Id;
    internal readonly string Venue;
    internal readonly PriceBar[] Minutes;
    readonly Lazy<FlowReading?[]> flow;
    internal FlowReading?[] Flow=>flow.Value;
    readonly Lazy<MinuteClock[]> minuteClocks;
    internal MinuteClock[] MinuteClocks=>minuteClocks.Value;
    readonly Lazy<MinuteClock[]> edgeClocks;
    internal MinuteClock[] EdgeClocks=>edgeClocks.Value;
    internal readonly MinuteGap[] Gaps;
    internal long Begin => Minutes[0].Time;
    internal long End => Minutes[^1].Time + M;
    internal long? Last => Minutes[^1].Time;
    internal PriceBar[] MinuteRange(long start, long end)
    {
        var (first, until) = Continuous(start, end);
        return Minutes[first..until];
    }
    internal bool Swap => Id.EndsWith("-SWAP", StringComparison.Ordinal);
    readonly ConcurrentDictionary<int, Lazy<TimeFrame>> frames = new();

    internal FrameBook(string id, PriceBar[] rows, string venue="OKX")
    {
        Venue=venue;
        Id = MarketArchive.Validate(id);
        if (rows.Length == 0) throw new InvalidDataException(id + " 暂无行情，请先同步");
        List<MinuteGap> gaps = [];
        long next = rows[0].Time;
        foreach (var row in rows)
        {
            if (row.Time < next || row.Time % M != 0 || row.Time <= 0 || row.Low <= 0 ||
                row.High < Math.Max(row.Open, row.Close) || row.Low > Math.Min(row.Open, row.Close) || row.Volume < 0)
                throw new InvalidDataException(id + " 分钟时序或高低价、成交量无效");
            if (row.Time > next) gaps.Add(new(next, row.Time));
            next = row.Time + M;
        }
        Gaps = gaps.ToArray();
        Minutes = rows;
        flow=new(()=>ChanFlow.Build(this));
        minuteClocks=new(()=>ChanMinuteTiming.Build(this));
        edgeClocks=new(()=>ChanMinuteTiming.Build(this,boundary:true));
    }

    internal int Cut(long at)
    {
        if (at % M != 0 || at <= Begin || at > End) throw new ArgumentException("时间超出已有收盘范围");
        int n = HistoryIndex.After(Minutes, at - M, x => x.Time);
        if (n == 0 || Minutes[n-1].Time + M != at) throw new InvalidDataException("该分钟有缺口，请换一个收盘时间或补齐行情");
        return n;
    }

    internal (int From, int Until) Continuous(long begin, long end)
    {
        int n = Cut(end);
        if (begin < Begin || begin >= end || begin % M != 0)
            throw new ArgumentException("区间超出已有行情，请缩短天数或补齐数据");
        int start = HistoryIndex.After(Minutes, begin-1, x => x.Time);
        if (n-start != (end-begin)/M) throw new InvalidDataException("所选区间缺少分钟线，已停止模拟");
        return (start, n);
    }

    internal TimeFrame Frame(int tf)
    {
        FrameBook.Check(tf);
        return frames.GetOrAdd(tf, period => new(() => new(Id, period, Aggregate(Minutes, period)))).Value;
    }

    internal static PriceBar[] Aggregate(PriceBar[] minutes, int tf)
    {
        if (tf == 1) return minutes;
        var bars = new List<PriceBar>(minutes.Length / tf);
        // 先验证首尾在同一完整桶内。分钟严格递增，所以长度相等意味着中间没有缺口。
        for (int i = 0; i + tf <= minutes.Length;)
        {
            var b = minutes[i];
            if (b.Time % FrameBook.Width(tf) != 0 || minutes[i+tf-1].Time != b.Time+(tf-1)*M)
            {
                i++;
                continue;
            }
            int limit = i + tf;
            while (++i < limit) b = b.Extend(minutes[i]);
            bars.Add(b);
        }
        return bars.ToArray();
    }

    // Include all warm-up history through the decision clock. Future appends do not change the hash.
    internal string Fingerprint(long end,long from=0)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        int n = Cut(end), offset = 0;
        byte[] block = new byte[88 * 512];
        for (int i = from==0?0:Cut(from); i < n; i++)
        {
            ref readonly var b = ref Minutes[i];
            BinaryPrimitives.WriteInt64LittleEndian(block.AsSpan(offset), b.Time);
            offset += 8;
            Add(b.Open); Add(b.High); Add(b.Low); Add(b.Close); Add(b.Volume);
            if (offset == block.Length) { hash.AppendData(block); offset = 0; }
        }
        hash.AppendData(block.AsSpan(0,offset));
        return Convert.ToHexString(hash.GetHashAndReset());

        void Add(decimal value)
        {
            Span<int> bits = stackalloc int[4];
            decimal.GetBits(value, bits);
            foreach (int part in bits)
            {
                BinaryPrimitives.WriteInt32LittleEndian(block.AsSpan(offset), part);
                offset += 4;
            }
        }
    }
}

internal sealed class TimeFrame
{
    internal readonly string Market;
    internal readonly int Period;
    internal readonly long Width;
    internal readonly PriceBar[] Bars;
    internal readonly MacdValue[] Macd;
    internal readonly TechnicalReading[] Indicators;
    readonly Lazy<KdjValue[]> kdj;
    internal KdjValue[] Kdj => kdj.Value;
    readonly Lazy<Structure> structure;
    internal Structure Structure => structure.Value;
    readonly Lazy<ChanAlert[]> traceAlerts;
    internal ChanAlert[] TraceAlerts => traceAlerts.Value;
    readonly Lazy<ChanAlert[]> alerts;
    internal ChanAlert[] Alerts => alerts.Value;
    readonly Lazy<PriceSource[]> priceSources;
    internal PriceSource[] PriceSources => priceSources.Value;
    readonly Lazy<PriorExample?[]> priorExamples;
    internal PriorExample?[] PriorExamples => priorExamples.Value;
    readonly Lazy<TimingSource[]> timingSources;
    internal TimingSource[] TimingSources => timingSources.Value;

    internal TimeFrame(string market, int period, PriceBar[] bars)
    {
        Market = market;
        Period = period;
        Width = FrameBook.Width(period);
        Bars = bars;
        Macd = new MacdValue[bars.Length];
        var macd = new MacdSeries();
        for (int i=0; i<bars.Length; i++)
        {
            if (i > 0 && bars[i].Time != bars[i-1].Time + Width) macd = default;
            Macd[i] = macd.Close(bars[i].Close);
        }
        Indicators = TechnicalHistory.Build(bars, period);
        kdj = new(() => BoardIndicators.Kdj(bars, Indicators));
        structure = new(() => new Structure(this));
        traceAlerts = new(() => ChanAlerts.Trace(this).ToArray());
        alerts = new(() => traceAlerts.Value.Where(x=>x.Stage!=ChanStage.None).ToArray());
        priceSources = new(() => ChanPriceView.Build(this));
        priorExamples = new(() => ChanPrior.Build(this));
        timingSources = new(() => ChanTiming.Build(this));
    }

    internal int Visible(long at) => HistoryIndex.After(Bars, at - Width, x => x.Time);

    internal int LastClosed(long at)
    {
        int i = Visible(at) - 1;
        return i >= 0 && Bars[i].Time + Width == FrameBook.Floor(at, Period) ? i : -1;
    }
}

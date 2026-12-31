using System.Text.Json;
using MarketSync;

internal static class OptimizationFixtures
{
    const long M = Candle.Minute, W = 5 * M, Day = MarketArchive.Day;
    const string Btc = "BTC-USDT-SWAP";
    static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);

    static void Check(bool ok, string what)
    {
        if (!ok) throw new InvalidDataException("优化与确定性验收失败 · " + what);
    }

    static PriceBar[] SyntheticMinutes(long start, int count)
    {
        var bars = new PriceBar[count];
        decimal price = 50000m;
        for (int i = 0; i < count; i++)
        {
            decimal delta = ((i % 29) - 14) * 1.5m + ((i % 7) - 3) * 0.4m;
            decimal open = price;
            decimal close = Math.Max(100m, open + delta);
            decimal high = Math.Max(open, close) + 3m + (i % 5);
            decimal low = Math.Max(1m, Math.Min(open, close) - 3m - ((i + 2) % 5));
            decimal volume = 5m + (i % 13) * 1.25m;
            bars[i] = new PriceBar(start + i * M, open, high, low, close, volume);
            price = close;
        }
        return bars;
    }

    static byte[] JsonBytes(object value) => JsonSerializer.SerializeToUtf8Bytes(value, Web);

    static void VerifyAnalysis(FrameBook data, int tf, long at, string label)
    {
        byte[] first = JsonBytes(Views.Analysis(data, tf, at));
        byte[] second = JsonBytes(Views.Analysis(data, tf, at));
        Check(first.AsSpan().SequenceEqual(second), $"{label} Analysis({tf}m) 重复调用 JSON 不一致");
        using var doc = JsonDocument.Parse(first);
        var rows = doc.RootElement.GetProperty("rows");
        Check(rows.GetArrayLength() == FrameBook.Periods.Length, $"{label} Analysis 周期数量应为 7");
        for (int i = 0; i < FrameBook.Periods.Length; i++)
            Check(rows[i].GetProperty("tf").GetInt32() == FrameBook.Periods[i], $"{label} Analysis 第 {i} 个周期顺序不符");
    }

    internal static void Run()
    {
        Check(BoardIndicators.Version == "board-2.13.2", "盘面指标版本号");

        // 15 天连续合成分钟线：用于校验 TraceAlerts、Views.Analysis 与 Study.Compare 的确定性
        const long studyStart = 1704067200000L; // 2024-01-01 00:00 UTC
        var studyMinutes = SyntheticMinutes(studyStart, 15 * 1440);
        var book = new FrameBook(Btc, studyMinutes);
        foreach (int tf in FrameBook.Periods)
        {
            var frame = book.Frame(tf);
            var expected = ChanAlerts.Trace(frame).ToArray();
            Check(frame.TraceAlerts.SequenceEqual(expected), $"TimeFrame.TraceAlerts 与 ChanAlerts.Trace({tf}m) 不一致");
            Check(frame.TraceAlerts.SequenceEqual(ChanAlerts.Trace(frame).ToArray()), $"TimeFrame.TraceAlerts({tf}m) 重复调用不一致");
        }

        foreach (int tf in new[] { 1, 5, 60 }) VerifyAnalysis(book, tf, book.End, "合成盘面");

        var request = new StudyRequest(Btc, 5, book.End, Days: 10);
        var freshBook = new FrameBook(Btc, studyMinutes);
        byte[] studyA = JsonBytes(Study.Compare(book, request));
        byte[] studyB = JsonBytes(Study.Compare(book, request));
        byte[] studyC = JsonBytes(Study.Compare(freshBook, request));
        Check(studyA.AsSpan().SequenceEqual(studyB) && studyA.AsSpan().SequenceEqual(studyC),
            "Study.Compare 重复运行或独立实例 JSON 不一致");

        // 跨季度与多相位同时输入校验 ChanCloseFlow.Compute 并发与单相位分组一致
        const long q = 1711929600000L; // 2024-04-01 00:00 UTC
        long flowStart = q - ChanFlowFit.Guard - (ChanFlowFeatures.Warm + ChanFlowFit.MinRows + 60) * W;
        int flowMinutesCount = (int)((q + 40 * W - flowStart) / M);
        var flowMinutes = SyntheticMinutes(flowStart, flowMinutesCount);
        var points = new List<ChanCloseFlow.Point>();
        for (int shift = 0; shift < 5; shift++)
        {
            long offset = shift * M;
            points.Add(new(points.Count, q - W + offset, 1));
            points.Add(new(points.Count, q + offset, 1));
            points.Add(new(points.Count, q + 10 * W + offset, -1));
            points.Add(new(points.Count, q + 20 * W + offset, 1));
        }
        var combined = ChanCloseFlow.Compute(flowMinutes, points, points.Count);
        var combinedAgain = ChanCloseFlow.Compute(flowMinutes, points, points.Count);
        Check(combined.SequenceEqual(combinedAgain), "ChanCloseFlow.Compute 多相位重复计算不一致");
        for (int shift = 0; shift < 5; shift++)
        {
            var singlePhase = points.Where(p => (int)(p.At / M % 5) == shift).ToArray();
            var single = ChanCloseFlow.Compute(flowMinutes, singlePhase, points.Count);
            foreach (var p in singlePhase)
                Check(combined[p.Key] == single[p.Key], $"ChanCloseFlow.Compute 相位 {shift} 并发与单组不一致");
        }
        Console.WriteLine("OPTIMIZATION_FIXTURES_OK");
    }

    internal static void Archive()
    {
        Check(BoardIndicators.Version == "board-2.13.2", "实盘底本版本号");
        var root = MarketArchive.DataRoot();
        var archive = new MarketArchive(root, Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));
        const long end = 1798253700000; // 2026-12-26 02:55 UTC
        foreach (var market in MarketArchive.Markets)
        {
            var data = archive.Load(market, end, default);
            long[] cuts = [end - 30 * Day, end];
            foreach (int tf in new[] { 1, 5 })
            {
                var frame = data.Frame(tf);
                var traced = ChanAlerts.Trace(frame).ToArray();
                Check(frame.TraceAlerts.SequenceEqual(traced) && frame.TraceAlerts.SequenceEqual(ChanAlerts.Trace(frame).ToArray()),
                    $"{market} {tf}m TraceAlerts 确定性");
                foreach (long at in cuts)
                {
                    VerifyAnalysis(data, tf, at, $"{market} {at}");
                    byte[] chartA = JsonBytes(Views.Chart(data, tf, at, 240));
                    byte[] chartB = JsonBytes(Views.Chart(data, tf, at, 240));
                    Check(chartA.AsSpan().SequenceEqual(chartB), $"{market} {tf}m {at} Chart 重复调用 JSON 不一致");
                }
            }
            Console.WriteLine($"{market} 优化与确定性底本核验通过");
        }
    }
}

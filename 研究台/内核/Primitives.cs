using System.Globalization;

namespace MarketSync;

// 结构算法的最小输入契约。时间戳按 UTC 毫秒存储，显示时统一转到北京时间。
internal readonly record struct PriceBar(long Time, decimal Open, decimal High, decimal Low, decimal Close, decimal Volume)
{
    internal static PriceBar From(Candle c) => new(c.Time, c.Open, c.High, c.Low, c.Close, c.BaseVolume);
    internal PriceBar Extend(PriceBar next) => new(Time, Open, Math.Max(High, next.High),
        Math.Min(Low, next.Low), next.Close, Volume + next.Volume);
}
internal readonly record struct BollPoint(double Upper, double Mid, double Lower);
internal readonly record struct ZoneBand(decimal Low, decimal High);
internal readonly record struct ChartZone(long Start, long End, long ConfirmedAt, ZoneBand Band,
    int ExitSide = 0, ZoneBand? Outer = null, int Units = 3, string Phase = "初成");
internal readonly record struct CenterAnchor(long Start, long Formed);
internal readonly record struct CenterSeed(long Start, long End, long Formed, ZoneBand Core, ZoneBand Range);
internal readonly record struct DepartureCenters(int Count, CenterSeed? Previous, CenterSeed? Last);
internal readonly record struct ThirdPointOrigin(long CenterStart, long CenterFormed, long DepartureConfirmed)
{
    internal bool BrokeOuter {get; init;}
    internal bool DepartureDiverged {get; init;}
    internal bool ConfluentSecond {get; init;}
    internal bool ReversalThird {get; init;}
    internal decimal? RetraceRate {get; init;}
    internal decimal? EdgeBufferRatio {get; init;}
    internal double? MomentumRatio {get; init;}
    internal int CenterUnits {get; init;}
    internal decimal? OuterEdge {get; init;}
    internal bool FromRecombined {get; init;}
}

internal enum LinkBasis { Stroke, Segment }

internal static class StructureScale
{
    internal static string Unit(this LinkBasis depth) => depth == LinkBasis.Stroke ? "笔" : "段";
    internal static string Label(this LinkBasis depth) => depth.Unit() + "级";
}

internal static class TapeReport
{
    internal static string P(decimal price) => price.ToString("0.########", CultureInfo.InvariantCulture);
    internal static string Time(long stamp) => DateTimeOffset.FromUnixTimeMilliseconds(stamp)
        .ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);
}

internal sealed partial class FrameBook
{
    internal static readonly int[] Periods = [1, 5, 15, 30, 60, 240, 1440];
    internal static long Width(int tf) => tf * Candle.Minute;
    internal static string Name(int tf) => tf switch { 60 => "1小时", 240 => "4小时", 1440 => "日线", _ => tf+"分钟" };
    internal static long Floor(long time, int tf) => time - time % Width(tf);
    internal static long Now => Floor(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), 1);
    internal static void Check(int tf)
    {
        if (!Periods.Contains(tf)) throw new ArgumentException("无此周期");
    }
}

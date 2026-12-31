using System.Globalization;
using System.Security.Cryptography;

namespace MarketSync;

internal record MarketInfo(string Id, long? First, long? Last, decimal? Price, decimal? Change,
    decimal? High, decimal? Low, decimal? Volume, string? Problem = null);

/// <summary>Minute files in the project are immutable. Additional public quotes have their own store.</summary>
internal sealed class MarketArchive
{
    internal static readonly string[] Markets = ["BTC-USDT-SWAP", "ETH-USDT-SWAP"];
    internal const long M = Candle.Minute, Day = 1440 * M;
    internal string Root { get; }
    internal string Workspace { get; }
    internal string Venue { get; }

    internal MarketArchive(string root, string workspace,string venue="OKX")
    {
        Venue = venue is "OKX" or "Binance" ? venue : throw new ArgumentException("未知行情来源");
        Root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
        Workspace = Path.TrimEndingDirectorySeparator(Path.GetFullPath(workspace));
        if (Workspace.Equals(Root,StringComparison.OrdinalIgnoreCase) ||
            Workspace.StartsWith(Root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("缓存目录必须独立于原始行情目录");
    }

    internal static string Validate(string market) => Markets.Contains(market)
        ? market : throw new ArgumentException("仅支持 BTC 和 ETH 的 USDT 永续");

    internal static string DataRoot(string? argument = null)
    {
        if (!string.IsNullOrWhiteSpace(argument)) return Path.GetFullPath(argument);
        foreach (var start in new[] { AppContext.BaseDirectory, Environment.CurrentDirectory })
        {
            for (var dir = new DirectoryInfo(start); dir != null; dir = dir.Parent)
            {
                var data = Path.Combine(dir.FullName, "行情数据");
                if (Markets.Any(id => Directory.Exists(Path.Combine(data, "OKX", id, "1m")))) return data;
            }
        }
        return Path.Combine(AppContext.BaseDirectory, "行情数据");
    }

    internal static string StateRoot(string root)
    {
        string key = Convert.ToHexString(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(
            Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)).ToUpperInvariant())))[..16];
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "XYResearch", key);
    }

    string Source(string id) => Path.Combine(Root, Venue, Validate(id), "1m");
    internal string Extra(string id) => Path.Combine(Workspace, Venue, Validate(id), "1m");

    string[] Days(string id)
    {
        static IEnumerable<string> Files(string directory) => !Directory.Exists(directory) ? [] :
            Directory.EnumerateFiles(directory, "????-??-??.csv").Select(x => Path.GetFileNameWithoutExtension(x))
                .Where(x => DateOnly.TryParseExact(x, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out _));
        return Files(Source(id)).Union(Files(Extra(id))).Order(StringComparer.Ordinal).ToArray();
    }

    static IEnumerable<Candle> ReadDay(string dir, string date)
    {
        string path = Path.Combine(dir, date + ".csv");
        long start = DateTimeOffset.ParseExact(date, "yyyy-MM-dd", CultureInfo.InvariantCulture,
            DateTimeStyles.AssumeUniversal).ToUnixTimeMilliseconds();
        long prior = -1;
        foreach (var row in CandleStore.ReadFile(path))
        {
            if (row.Time <= prior || row.Time < start || row.Time >= start + Day)
                throw new InvalidDataException($"{date}.csv 含重复、倒序或跨日记录");
            prior = row.Time;
            yield return row;
        }
    }

    IEnumerable<Candle> Merge(string id, string date, long through)
    {
        using var a = ReadDay(Source(id), date).GetEnumerator();
        using var b = ReadDay(Extra(id), date).GetEnumerator();
        bool left = a.MoveNext(), right = b.MoveNext();
        while (left || right)
        {
            bool fromSource = left && (!right || a.Current.Time <= b.Current.Time);
            var row = fromSource ? a.Current : b.Current;
            if (row.Time + M > through) yield break;
            yield return row;
            if (left && a.Current.Time == row.Time) left = a.MoveNext();
            if (right && b.Current.Time == row.Time) right = b.MoveNext();
        }
    }

    internal MarketInfo Info(string id, long through)
    {
        try
        {
            var dates = Days(id);
            var tail = new List<PriceBar>(2880);
            foreach (var d in dates.Reverse())
            {
                tail.InsertRange(0, Merge(id, d, through).Select(PriceBar.From));
                if (tail.Count >= 1441) break;
            }
            if (tail.Count == 0) return new(id, null, null, null, null, null, null, null, "暂无收盘行情");
            var first = dates.SelectMany(d => Merge(id, d, through)).First().Time;
            return Describe(id, first, tail.ToArray(), tail.Count);
        }
        catch (Exception e) when (e is InvalidDataException or IOException or UnauthorizedAccessException)
        {
            return new(id, null, null, null, null, null, null, null, e.Message);
        }
    }

    internal static MarketInfo Describe(string id, long first, PriceBar[] rows, int n)
    {
        var last = rows[n-1];
        var data = new MarketInfo(id, first, last.Time+M, last.Close, null, null, null, null);
        if (n <= 1440 || last.Time - rows[n-1441].Time != Day) return data;
        decimal high = 0, low = decimal.MaxValue, volume = 0;
        for (int i = n-1440; i < n; i++)
        {
            high = Math.Max(high, rows[i].High);
            low = Math.Min(low, rows[i].Low);
            volume += rows[i].Volume;
        }
        return data with { Change = last.Close / rows[n-1441].Close - 1, High = high, Low = low, Volume = volume };
    }

    internal FrameBook Load(string id, long through, CancellationToken token)
        =>LoadDays(id,Days(id),through,token);

    // Large portable archives include years outside a particular benchmark. Read only
    // intersecting UTC days. FrameBook.Continuous still checks the precise minute window.
    internal FrameBook LoadRange(string id,long since,long through,CancellationToken token)
    {
        if(since<=0 || since>=through)throw new ArgumentException("需要完整的回放起止区间");
        static string DatePart(long t)=>DateTimeOffset.FromUnixTimeMilliseconds(t)
            .ToString("yyyy-MM-dd",CultureInfo.InvariantCulture);
        string first=DatePart(since),last=DatePart(through-1);
        var days=Days(id).Where(day=>string.CompareOrdinal(day,first)>=0 && string.CompareOrdinal(day,last)<=0).ToArray();
        return LoadDays(id,days,through,token);
    }

    FrameBook LoadDays(string id,string[] dates,long through,CancellationToken token)
    {
        if (dates.Length < 8)
        {
            var data = new List<PriceBar>(dates.Length * 1440);
            foreach (string date in dates)
            {
                token.ThrowIfCancellationRequested();
                foreach (var row in Merge(id, date, through)) data.Add(PriceBar.From(row));
            }
            return new(id, data.ToArray(), Venue);
        }
        var perDay = new PriceBar[dates.Length][];
        ParallelRun.For(0, dates.Length, token, i =>
        {
            token.ThrowIfCancellationRequested();
            var day = new List<PriceBar>(1440);
            foreach (var row in Merge(id, dates[i], through)) day.Add(PriceBar.From(row));
            perDay[i] = day.ToArray();
        });
        int total = 0;
        for (int i = 0; i < perDay.Length; i++) total += perDay[i].Length;
        var merged = new PriceBar[total];
        int offset = 0;
        for (int i = 0; i < perDay.Length; i++)
        {
            var chunk = perDay[i];
            if (chunk.Length == 0) continue;
            Array.Copy(chunk, 0, merged, offset, chunk.Length);
            offset += chunk.Length;
        }
        return new(id, merged, Venue);
    }

    internal void Append(string id, IReadOnlyList<Candle> rows, long through)
    {
        if (Venue!="OKX") throw new InvalidOperationException("跨市场验证只读历史行情");
        if (rows.Count == 0) return;
        if (rows.Any(r => !r.Closed || r.Time + M > through || r.Time % M != 0))
            throw new InvalidDataException("禁止写入未收盘或未对齐的行情");
        string dir = Extra(id);
        Directory.CreateDirectory(dir);
        using var lease = new FileStream(Path.Combine(dir, ".writer.lock"), FileMode.OpenOrCreate, FileAccess.Write, FileShare.None);
        foreach (var day in rows.GroupBy(x => x.Day))
        {
            var merged = ReadDay(dir, day.Key).ToDictionary(x => x.Time);
            foreach (var row in day) merged.TryAdd(row.Time, row);
            CandleStore.WriteFile(Path.Combine(dir, day.Key + ".csv"), merged.Values.OrderBy(x => x.Time));
        }
    }
}

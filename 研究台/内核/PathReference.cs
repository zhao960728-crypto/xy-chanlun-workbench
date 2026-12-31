namespace MarketSync;

internal sealed record RecentBand(int Step, double P10, double P90);
internal sealed record PathReference(long[] Starts, double P10, double P90, int Up, int Inside, int Down,
    RecentBand[] Bands);
internal sealed record HorizonReading(int Horizon, int Count, PriceBand? End, int Up, int Inside, int Down,
    string? Warning);

internal sealed partial class PathStudy
{
    // 不把同一组 24 根样本向前裁成短窗口。每种长度都独立排除尚未到期或重叠的历史。
    internal HorizonReading[] Durations(Projection projection)
    {
        return new[] {3,6,12,24}.Select(h =>
        {
            var p = h==horizon ? projection : new PathStudy(frame,index,h,cancellation).Read(false);
            return new HorizonReading(h,p.Samples.Length,p.Bands.LastOrDefault(),
                p.Routes[0].Count,p.Routes[1].Count,p.Routes[2].Count,p.Warning);
        }).ToArray();
    }

    // 此处只提供当次未按相似度筛选的分布。历史检验中也使用同一 Recent 方法。
    internal PathReference? Reference(Projection projection)
    {
        if (projection.Warning!=null) return null;
        var starts = Recent(index,projection.Samples.Length);
        if (starts.Length!=projection.Samples.Length) return null;
        var windows = starts.Select(j=>Sample(new(j,0))).ToArray();
        var bands = new RecentBand[horizon];
        for (int k=0; k<horizon; k++)
        {
            var values = windows.Select(s=>s.Steps[k]).Order().ToArray();
            double Level(double q) => (double)frame.Bars[index].Close + frame.Indicators[index].ATR*Quantile(values,q);
            if (Level(.1)<=0) return null;
            bands[k] = new(k+1,Level(.1),Level(.9));
        }
        return new(windows.Select(s=>s.Start).ToArray(),bands[^1].P10,bands[^1].P90,
            windows.Count(s=>s.First>0),windows.Count(s=>s.First==0),windows.Count(s=>s.First<0),bands);
    }
}

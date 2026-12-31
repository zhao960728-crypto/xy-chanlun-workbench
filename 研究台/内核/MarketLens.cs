namespace MarketSync;

// 盘面和分析共用一个收盘时钟。每一个大周期都要有该时点应有的收盘，不能把缺失当作走平。
internal sealed record FramePulse(int Tf, long? Closed, string State, int Side, double? Move);
internal sealed record PriceGates(decimal Low, decimal High, int Break, string Test);
internal sealed record PriceReference(int Side, decimal Price, string Source, long Known, int Reached, int Total);
internal sealed record MarketPulse(FramePulse[] Frames, PriceGates? Gates, double? Efficiency,
    double? MacdChange, double? AdxChange, double? WidthRank, double? VolumeShift);

internal static class MarketLens
{
    internal static PriceGates? Gates(TimeFrame f, int i)
    {
        if (i < 0 || f.Indicators[i].Count < 21) return null;
        var b = f.Bars[i];
        decimal low = decimal.MaxValue, high = decimal.MinValue;
        for (int j = i-20; j < i; j++)
        {
            low = Math.Min(low, f.Bars[j].Low);
            high = Math.Max(high, f.Bars[j].High);
        }
        // 突破已发生时跟踪旧边界的得失与突破柱的新极值。等价不算越界。
        if (b.Close > high) return new(high, b.High, 1, "收盘上破");
        if (b.Close < low) return new(b.Low, low, -1, "收盘下破");
        if (high == low) return null;
        string test = b.High > high && b.Low < low ? "双向试探" :
            b.High > high ? "上探回落" : b.Low < low ? "下探收回" :
            b.Close == high || b.Close == low ? "触及边界" : "区间内";
        return new(low, high, 0, test);
    }

    // 符号保留方向，绝对值反映六次收盘变化里有多少转化成了净位移。
    internal static double Efficiency(TimeFrame frame, int i)
    {
        double total = 0;
        for (int j = i; j > i-6; j--) total += Math.Abs((double)(frame.Bars[j].Close-frame.Bars[j-1].Close));
        return total == 0 ? 0 : (double)(frame.Bars[i].Close-frame.Bars[i-6].Close)/total;
    }

    // 第一关之外的下一处已知价位。仅使用活动中枢、本级旧通道和更大周期已经收完的区间。
    internal static PriceReference[] References(TimeFrame f, int i, PriceGates? gates, BoardCenter? center,
        TrendRow[] rows, SimilarWindow[] samples)
    {
        if (gates == null) return [];
        var t = f.Indicators[i];
        var levels = new List<(decimal Price,string Source,long Known)>();
        void Add(decimal? price,string source,long known)
        {
            if (price>0 && known<=t.ClosedAt) levels.Add((price.Value,source,known));
        }
        if (center is {Active:true})
        {
            Add(center.Low,"中枢下沿",t.ClosedAt);
            Add(center.High,"中枢上沿",t.ClosedAt);
        }
        Add((decimal)t.Low20,"前 20 根低点",t.ClosedAt-f.Width);
        Add((decimal)t.High20,"前 20 根高点",t.ClosedAt-f.Width);
        foreach (var r in rows.Where(r=>r.Tf>f.Period && r.Closed.HasValue))
        {
            Add(r.Support,FrameBook.Name(r.Tf)+"区间低点",r.Closed!.Value);
            Add(r.Resistance,FrameBook.Name(r.Tf)+"区间高点",r.Closed.Value);
        }
        var output = new List<PriceReference>();
        foreach (int side in new[] {1,-1})
        {
            decimal gate = side>0 ? gates.High : gates.Low;
            var next = levels.Where(x=>side*(x.Price-gate)>0).OrderBy(x=>side*x.Price).FirstOrDefault();
            if (next.Price<=0) continue;
            var cases = samples.Where(s=>s.First==side).ToArray();
            int reached = 0;
            foreach (var s in cases)
            {
                double z = (double)(next.Price-f.Bars[i].Close)/t.ATR;
                for (int j=s.Hit!.Value-1; j<(s.Reset??(s.Steps.Length+1))-1; j++)
                    if (side*(s.Steps[j]-z)>=0) { reached++; break; }
            }
            output.Add(new(side,next.Price,next.Source,next.Known,reached,cases.Length));
        }
        return output.ToArray();
    }

    internal static MarketPulse Read(FrameBook data, TimeFrame f, int i)
    {
        var t = f.Indicators[i];
        var frames = new FramePulse[FrameBook.Periods.Length];
        for (int p = 0; p < frames.Length; p++)
        {
            var frame = data.Frame(FrameBook.Periods[p]);
            int j = frame.LastClosed(t.ClosedAt);
            var state = Views.Classify(frame,j);
            frames[p] = new(frame.Period, j<0 ? null : frame.Indicators[j].ClosedAt, state.Name, state.Side,
                j>=0 && frame.Indicators[j].Count>=7 ? (double)(frame.Bars[j].Close/frame.Bars[j-6].Close-1) : null);
        }
        double? rank = null, shift = null;
        if (t.Count >= 120)
        {
            int below = 0, equal = 0;
            for (int j = i-100; j < i; j++)
            {
                double prev = f.Indicators[j].BollWidth;
                if (prev < t.BollWidth) below++;
                else if (prev == t.BollWidth) equal++;
            }
            rank = (below + equal*.5)/100;
        }
        if (t.Count >= 12)
        {
            double recent = 0, earlier = 0;
            for (int j = i; j > i-6; j--)
            {
                recent += (double)f.Bars[j].Volume;
                earlier += (double)f.Bars[j-6].Volume;
            }
            if (earlier > 0) shift = recent/earlier;
        }
        return new(frames, Gates(f,i), t.Count >= 7 ? Efficiency(f,i) : null,
            t.Count >= 35 ? f.Macd[i].Histogram - f.Macd[i-1].Histogram : null,
            t.Count >= 31 ? t.ADX-f.Indicators[i-3].ADX : null, rank, shift);
    }
}

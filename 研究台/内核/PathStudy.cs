namespace MarketSync;

// 收盘路径研究。仅供读图，交易策略和缠论账本都不消费这里的统计。
internal sealed record PriceBand(int Step, double P10, double P25, double Median, double P75, double P90);
internal sealed record SimilarWindow(long Start, long Known, double Distance, decimal Close, double Atr,
    double Move, double[] Steps, int First, int? Hit, int? Reset);
internal sealed record RouteCount(int Side, int Count, int Reversed, double? FirstAt, double? Median);
internal sealed record PathCheck(long Start, long Known, int Samples, double Price, double Actual,
    double Low, double Median, double High, double Error, double FlatError, int First,
    DistributionScore Similar, DistributionScore? Recent);
internal sealed record PathAudit(int Tested, PathCheck[] Scored);
internal sealed record Projection(string Version, int Horizon, int Lookback, int Limit, int Minimum,
    int Searched, int Eligible, SimilarWindow[] Samples, PriceBand[] Bands, RouteCount[] Routes,
    PathAudit Audit, string? Warning);
internal sealed record PathPreview(int Horizon, int Count, PriceBand[] Bands, string? Warning, string Version);
internal sealed record SeenPrice(long At, decimal Close);
internal sealed record FollowThrough(SeenPrice[] Prices, bool Broken, int First, int? Hit, int? Reset, long Due);

internal sealed partial class PathStudy
{
    internal const string Version = "path-1.0";
    internal const int Lookback = 12000, Limit = 80, Minimum = 20, TestCount = 40;
    readonly TimeFrame frame;
    readonly int horizon, index, begin;
    readonly Feature[] features;
    readonly Match[] buffer;
    readonly CancellationToken cancellation;

    // 连续区间内的坐标均为无量纲。只对相同的收盘位置（上破、区间、下破）找近邻。
    readonly record struct Feature(PriceGates? Gates, double Fast, double Slow, double Direction,
        double Strength, double Osc, double Macd, double Volume, double Efficiency, double ToLow, double ToHigh)
    {
        internal double Distance(in Feature b)
        {
            static double Sq(double x) => x*x;
            return Sq(Fast-b.Fast) + Sq(Slow-b.Slow) + Sq(Direction-b.Direction) + Sq(Strength-b.Strength)
                + Sq(Osc-b.Osc) + Sq(Macd-b.Macd) + Sq(Volume-b.Volume) + Sq(Efficiency-b.Efficiency)
                + Sq(ToLow-b.ToLow) + Sq(ToHigh-b.ToHigh);
        }
    }

    readonly record struct Match(int Index, double Distance) : IComparable<Match>
    {
        public int CompareTo(Match b) => Distance != b.Distance ? Distance.CompareTo(b.Distance) : b.Index.CompareTo(Index);
    }

    // 只需依次取最小值直至选够 80 段。距离相等时仍优先较新的起点，重叠过滤顺序保持不变。
    void Sift(int node,int count)
    {
        var entry=buffer[node];
        for(int left=2*node+1;left<count;left=2*node+1)
        {
            int child=left+1<count && buffer[left+1].CompareTo(buffer[left])<0 ? left+1:left;
            if(entry.CompareTo(buffer[child])<=0)break;
            buffer[node]=buffer[child];
            node=child;
        }
        buffer[node]=entry;
    }

    internal PathStudy(TimeFrame frame, int index, int horizon, CancellationToken cancellation = default)
    {
        if (horizon is not (3 or 6 or 12 or 24)) throw new ArgumentException("推演长度应为 3、6、12 或 24 根");
        this.frame = frame;
        this.index = index;
        this.horizon = horizon;
        this.cancellation = cancellation;
        begin = Math.Max(index-frame.Indicators[index].Count+1, index-Lookback-TestCount*horizon);
        features = new Feature[index-begin+1];
        buffer = new Match[Math.Min(Lookback,features.Length)];
        for (int i = begin; i <= index; i++)
        {
            if ((i & 511) == 0) cancellation.ThrowIfCancellationRequested();
            ref readonly var t = ref frame.Indicators[i];
            if (t.Count < 50 || !(t.ATR>0) || !double.IsFinite(t.RelativeVolume)) continue;
            var gates = MarketLens.Gates(frame,i);
            if (gates == null) continue;
            var close = frame.Bars[i].Close;
            double a = t.ATR;
            features[i-begin] = new(gates, Math.Tanh(((double)close-t.Ema20)/(2*a)),
                Math.Tanh((t.Ema20-t.Ema50)/(2*a)), Math.Tanh((t.PlusDI-t.MinusDI)/25),
                Math.Min(t.ADX/50,1), (t.Rsi14-50)/50, Math.Tanh(frame.Macd[i].Histogram/a),
                Math.Tanh(Math.Log(Math.Max(.05,t.RelativeVolume))), MarketLens.Efficiency(frame,i),
                Math.Tanh((double)(close-gates.Low)/(2*a)), Math.Tanh((double)(gates.High-close)/(2*a)));
        }
    }

    // 先只看当时特征选样。最后一个候选的结果也必须严格早于本次起点。
    // 相邻两个窗口允许共用端点，但不共用任何一根后续价格变化。
    Match[] Find(int i, out int searched, out int eligible)
    {
        searched = eligible = 0;
        ref readonly var target = ref features[i-begin];
        if (target.Gates == null) return [];
        int first = Math.Max(begin,i-Lookback);
        for (int j = i-horizon-1; j >= first; j--)
        {
            ref readonly var other = ref features[j-begin];
            if (other.Gates == null) continue;
            searched++;
            if (other.Gates.Break != target.Gates.Break) continue;
            buffer[eligible++] = new(j, target.Distance(other));
        }
        for(int k=eligible/2-1;k>=0;k--)Sift(k,eligible);
        var kept = new List<Match>(Limit);
        for (int remaining=eligible;remaining>0 && kept.Count<Limit;)
        {
            var match=buffer[0];
            buffer[0]=buffer[--remaining];
            if(remaining>1)Sift(0,remaining);
            bool overlap = false;
            foreach (var previous in kept)
                if (Math.Abs(previous.Index-match.Index) < horizon) { overlap = true; break; }
            if (!overlap) kept.Add(match);
        }
        return kept.ToArray();
    }

    internal static double Quantile(double[] sorted, double p)
    {
        double pos = (sorted.Length-1)*p;
        int k = (int)pos;
        return sorted[k]+(pos-k)*(sorted[Math.Min(sorted.Length-1,k+1)]-sorted[k]);
    }

    // 步长以样本自身起点的 ATR14 为单位，移到本次起点后才与本次冻结的两个关口比较。
    double Step(int j, int k) => (double)(frame.Bars[j+k].Close-frame.Bars[j].Close)/frame.Indicators[j].ATR;

    internal static (int First, int? Hit, int? Reset) FirstPass(double[] steps, double low, double high)
    {
        int first = 0;
        int? hit = null;
        for (int k = 0; k < steps.Length; k++)
        {
            if (first == 0)
            {
                first = steps[k] > high ? 1 : steps[k] < low ? -1 : 0;
                if (first != 0) hit = k+1;
            }
            else if (first > 0 ? steps[k] <= high : steps[k] >= low) return (first,hit,k+1);
        }
        return (first,hit,null);
    }

    SimilarWindow Sample(Match m)
    {
        int j = m.Index;
        var b = frame.Bars[j];
        var t = frame.Indicators[j];
        double[] steps = new double[horizon];
        for (int k = 1; k <= horizon; k++) steps[k-1] = Step(j,k);
        var gates = features[index-begin].Gates!;
        decimal close = frame.Bars[index].Close;
        double atr = frame.Indicators[index].ATR;
        var (first,hit,reset) = FirstPass(steps,(double)(gates.Low-close)/atr,(double)(gates.High-close)/atr);
        return new(t.ClosedAt, frame.Indicators[j+horizon].ClosedAt, Math.Sqrt(m.Distance), b.Close, t.ATR,
            (double)(frame.Bars[j+horizon].Close/b.Close-1),steps,first,hit,reset);
    }

    // 走步复核在每个旧起点独立选样，不能复用本次的 80 个样本。基线为价格不变。
    internal PathAudit Check()
    {
        var scored = new List<PathCheck>();
        int tested = 0;
        for (int i = index-horizon; i >= begin && tested < TestCount; i -= horizon)
        {
            cancellation.ThrowIfCancellationRequested();
            tested++;
            var matches = Find(i,out _,out _);
            if (matches.Length < Minimum) continue;
            var t = frame.Indicators[i];
            decimal close = frame.Bars[i].Close;
            var gates = features[i-begin].Gates!;
            double actual = Step(i,horizon);
            var steps = new double[horizon];
            for (int k = 1; k <= horizon; k++) steps[k-1] = Step(i,k);
            int first = FirstPass(steps,(double)(gates.Low-close)/t.ATR,(double)(gates.High-close)/t.ATR).First;
            var forecast = Distribution(i,matches.Select(x=>x.Index).ToArray(),first,actual);
            if(forecast==null)continue;
            var recent = Recent(i,matches.Length);
            double median = forecast.Middle;
            double Price(double z) => (double)close + z*t.ATR;
            var reference = recent.Length==matches.Length ? Distribution(i,recent,first,actual) : null;
            scored.Add(new(t.ClosedAt,frame.Indicators[i+horizon].ClosedAt,matches.Length,(double)close,
                (double)frame.Bars[i+horizon].Close,Price(forecast.Low),Price(median),Price(forecast.High),
                Math.Abs(actual-median),Math.Abs(actual),first,forecast,reference));
        }
        return new(tested,scored.ToArray());
    }

    internal PathPreview Preview()
    {
        var p = Read(false);
        return new(horizon,p.Samples.Length,p.Bands,p.Warning,Version);
    }

    internal Projection Read(bool audit = true)
    {
        var matches = Find(index,out int searched,out int eligible);
        var samples = matches.Select(Sample).ToArray();
        var t = frame.Indicators[index];
        string? warning = t.Count < 50 ? $"连续收盘 {t.Count}/50 根，等待预热" :
            !(t.ATR>0) ? "没有可用的真实波幅" : !double.IsFinite(t.RelativeVolume) ? "此前均量为零" :
            features[index-begin].Gates == null ? "区间重合，等待形成有效边界" :
            samples.Length < Minimum ? $"只有 {samples.Length} 个相似窗口，满 {Minimum} 个再绘制分布" : null;
        var bands = new List<PriceBand>();
        if (warning == null)
        {
            for (int k = 0; k < horizon; k++)
            {
                var values = samples.Select(s=>s.Steps[k]).Order().ToArray();
                double Q(double p) => (double)frame.Bars[index].Close + t.ATR*Quantile(values,p);
                if (Q(.1) <= 0)
                {
                    warning = "波动映射超出有效价格范围，已暂停绘制";
                    bands.Clear();
                    break;
                }
                bands.Add(new(k+1,Q(.1),Q(.25),Q(.5),Q(.75),Q(.9)));
            }
        }
        var routes = new[] {1,0,-1}.Select(side =>
        {
            var group = samples.Where(s=>s.First==side).ToArray();
            var hits = group.Where(s=>s.Hit.HasValue).Select(s=>(double)s.Hit!.Value).Order().ToArray();
            var ends = group.Select(s=>s.Steps[^1]).Order().ToArray();
            double? median = group.Length<5 || warning!=null ? null :
                (double)frame.Bars[index].Close + t.ATR*Quantile(ends,.5);
            return new RouteCount(side, group.Length, group.Count(s=>s.Reset!=null),
                hits.Length<5 ? null : Quantile(hits,.5), median>0 ? median : null);
        }).ToArray();
        return new(Version,horizon,Lookback,Limit,Minimum,searched,eligible,samples,bands.ToArray(),routes,
            audit ? Check() : new(0,[]),warning);
    }

    // 复盘是唯一可以查看推演起点之后的位置，只向前走到用户当前时钟。遇到缺口就停。
    internal FollowThrough Follow(long through)
    {
        long start = frame.Indicators[index].ClosedAt;
        if (through < start) throw new ArgumentException("复盘截止不能早于推演起点");
        int count = (int)Math.Min(horizon,(through-start)/frame.Width);
        var seen = new List<SeenPrice>();
        for (int k = 1; k <= count; k++)
        {
            if (index+k >= frame.Bars.Length || frame.Indicators[index+k].ClosedAt != start+k*frame.Width) break;
            seen.Add(new(start+k*frame.Width,frame.Bars[index+k].Close));
        }
        var gates = MarketLens.Gates(frame,index);
        var pass = gates == null ? default : FirstPass(seen.Select(x=>(double)x.Close).ToArray(),
            (double)gates.Low,(double)gates.High);
        return new(seen.ToArray(),seen.Count<count,pass.First,pass.Hit,pass.Reset,start+horizon*frame.Width);
    }
}

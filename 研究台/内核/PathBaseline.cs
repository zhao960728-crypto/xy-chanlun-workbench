namespace MarketSync;

// 分布与首越的验证另设近期无筛选基线。比较双方时共用时点、关口、样本数与 ATR 换算。
// 这些分数只在旧窗口结果到期后进入复核，不参与任意一次近邻选择。
internal sealed record DistributionScore(double Low, double Middle, double High, int Upper, int Lower,
    bool Covered, double IntervalScore, double RouteScore);

internal sealed partial class PathStudy
{
    int[] Recent(int i, int count)
    {
        var recent = new List<int>(count);
        int first = Math.Max(begin,i-Lookback);
        for (int j=i-horizon-1; j>=first && recent.Count<count;)
        {
            if (features[j-begin].Gates == null) { j--; continue; }
            recent.Add(j);
            j -= horizon;
        }
        return recent.ToArray();
    }

    DistributionScore? Distribution(int i, int[] starts, int first, double actual)
    {
        var t = frame.Indicators[i];
        var gates = features[i-begin].Gates!;
        decimal price = frame.Bars[i].Close;
        double top = (double)(gates.High-price)/t.ATR, bottom = (double)(gates.Low-price)/t.ATR;
        int upper=0, lower=0;
        var ends = new double[starts.Length];
        // 与逐步绘图采用相同的价格有效性。首越之后仍须检查，不能只检查末根。
        Span<int> nonpositive = stackalloc int[horizon];
        nonpositive.Clear();
        for (int q=0; q<starts.Length; q++)
        {
            int j=starts[q];
            bool hit=false;
            for (int k=1; k<=horizon; k++)
            {
                double z = Step(j,k);
                if(k==horizon)ends[q]=z;
                if((double)price+t.ATR*z<=0)nonpositive[k-1]++;
                if(hit)continue;
                if (z>top) { upper++; hit=true; }
                else if (z<bottom) { lower++; hit=true; }
            }
        }
        // 只有 P10 左侧顺序统计量可能非正时，才需要排序并复核插值。
        for(int k=1;k<horizon;k++)
        {
            if(nonpositive[k-1]<=(int)((starts.Length-1)*.1))continue;
            var column=starts.Select(j=>Step(j,k)).Order().ToArray();
            if((double)price+t.ATR*Quantile(column,.1)<=0)return null;
        }
        Array.Sort(ends);
        double lo = Quantile(ends,.1), hi = Quantile(ends,.9);
        if((double)price+t.ATR*lo<=0)return null;
        // 中央 80% 区间评分，过宽和超界均有代价。三类 Brier 分数不再除以类别数。
        double interval = hi-lo+10*(Math.Max(0,lo-actual)+Math.Max(0,actual-hi));
        double Error(int side, int n)
        {
            double e=(double)n/starts.Length-(first==side?1:0);
            return e*e;
        }
        double route=Error(1,upper)+Error(-1,lower)+Error(0,starts.Length-upper-lower);
        return new(lo,Quantile(ends,.5),hi,upper,lower,actual>=lo && actual<=hi,interval,route);
    }
}

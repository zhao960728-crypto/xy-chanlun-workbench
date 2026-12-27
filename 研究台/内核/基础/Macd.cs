namespace MarketSync;

internal readonly record struct MacdValue(double Dif, double Dea)
{
    public double Histogram => 2.0 * (Dif - Dea);
}

// 每个物理周期只有一条 EMA 历史。用第一根收盘价初始化快、慢线。
internal struct MacdSeries
{
    double fast, slow, signal;
    bool started;

    public MacdValue Close(decimal close)
    {
        double value = (double)close;
        if (!started)
        {
            started = true;
            fast = slow = value;
            return default;
        }
        fast += (2.0 / 13.0) * (value - fast);
        slow += (2.0 / 27.0) * (value - slow);
        double dif = fast - slow;
        signal += (2.0 / 10.0) * (dif - signal);
        return new(dif, signal);
    }

    public readonly MacdValue Preview(decimal close)
    {
        var copy = this;
        return copy.Close(close);
    }
}

namespace MarketSync;

internal enum StrokeMode { Strict, Standard, Loose }
internal enum DivergenceAlgo { MacdArea, MacdPeak, DifPeak, PriceSlope, VolumeWeighted }
internal enum CenterMergeMode { CoreFixed, OuterEnvelope, RunningTolerant }
internal enum ThirdStopAnchor { Extreme, CenterEdge }

internal sealed record ChanEngineProfile(
    StrokeMode Stroke = StrokeMode.Strict,
    DivergenceAlgo Divergence = DivergenceAlgo.MacdArea,
    CenterMergeMode CenterMode = CenterMergeMode.CoreFixed,
    ThirdStopAnchor ThirdStop = ThirdStopAnchor.Extreme)
{
    internal static readonly ChanEngineProfile Default = new();

    internal string StrokeLabel => Stroke switch
    {
        StrokeMode.Standard => "新笔",
        StrokeMode.Loose => "宽松笔",
        _ => "严格老笔"
    };

    internal string DivergenceLabel => MeasureLabel(Divergence);

    internal static string MeasureLabel(DivergenceAlgo metric) => metric switch
    {
        DivergenceAlgo.MacdPeak => "柱峰值",
        DivergenceAlgo.DifPeak => "DIF峰值",
        DivergenceAlgo.PriceSlope => "价格斜率",
        DivergenceAlgo.VolumeWeighted => "量能加权",
        _ => "柱面积"
    };

    internal string CenterLabel => CenterMode switch
    {
        CenterMergeMode.OuterEnvelope => "外围并枢",
        CenterMergeMode.RunningTolerant => "奔走容忍",
        _ => "核心固定"
    };

    internal string Label => $"{StrokeLabel} · {DivergenceLabel} · {CenterLabel}";
}

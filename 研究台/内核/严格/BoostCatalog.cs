namespace MarketSync;

// Identical signals to G7p9. All new sizing is restricted to this study.
internal static class BoostCatalog
{
    internal const string LockSha256="8422bc3c0bf4d20a761d8986b3e65c9507116e811f24c1657c4468cdf57c6df2";
    internal const string Version="XY-R2.5.0";
    internal static readonly StrictStrategy Selected=RestartCatalog.Selected with
    {
        Id="boost", Name="长线增配试验", BudgetBp=975, FastParts=640, SwingParts=8
    };
    internal static decimal Scale(int route,decimal equity,decimal peak)
        =>equity<peak*.952m?(route>=6?1.35m:.5m):1m;
}

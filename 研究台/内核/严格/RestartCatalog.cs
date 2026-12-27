namespace MarketSync;

// Additional full-history tuning. The original strict selection stays reproducible.
internal static class RestartCatalog
{
    internal const string LockSha256="8ce3e7e25dbf6500fc6ec04ad5287d14dc3c390b9be16be001e56dc4dd25b914";
    internal static readonly StrictStrategy Selected=StrictCatalog.Selected with
    {
        Id="restart", Name="跨起点试验", BudgetBp=964, FastParts=340, SwingParts=9,
        Factors=[65,60,75,100,120,120,100,100],
        BtcHold=240, EthHold=360, BtcDistance=100, EthDistance=93, Arms=0
    };
}

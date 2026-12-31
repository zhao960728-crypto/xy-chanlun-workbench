using MarketSync;

if (args.Contains("--pulse-walk"))
{
    PulseWalk.Run(args.Contains("--phases"));
    return;
}

if (args.Contains("--environment-walk"))
{
    EnvironmentWalk.Run();
    return;
}

if (args.Contains("--path-walk"))
{
    PathWalk.Run(args.Contains("--q3") ? 3 : 2);
    return;
}

StrictFixtures.Run(StrictCatalog.Selected);
Console.WriteLine("严格成交验收通过");
BoardFixtures.Run();
PathFixtures.Run();
EnvironmentFixtures.Run();
PulseFixtures.Run();
ChanFixtures.Run();
OptimizationFixtures.Run();
if (args.Contains("--board-data"))
{
    BoardFixtures.Archive();
    OptimizationFixtures.Archive();
}

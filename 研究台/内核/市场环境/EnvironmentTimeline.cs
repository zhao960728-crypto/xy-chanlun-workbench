namespace MarketSync;

// 图中每个光标都使用自己的时钟。外部指标按分钟首见，不能随四小时行情一起取整。
internal sealed record MarketActivity(double? InterestDay, decimal? VixMove, long? VixDate, int? PreviousUp);
internal sealed record MarketSlice(MarketBreadth Breadth, decimal?[] Prices);

internal sealed partial class MarketEnvironment
{
    internal MarketActivity Activity(string coin, long at)
    {
        long t=CloseAt(at);
        var prior=Badge(t-Width);
        var vix=observations.Where(x=>x.Key=="VIX" && Available(x,at))
            .OrderBy(x=>x.Date).ThenBy(x=>x.Seen).LastOrDefault();
        return new(interest.TryGetValue(coin,out var series)?Change(series,t,Day):null,
            vix?.Value-vix?.Prior, vix?.Date, prior.Available==8?prior.Up:null);
    }

    // 截至本次起点的 13 个四小时收盘，相邻端点共 48 小时。缺点留空，不连线、不补价格。
    internal MarketSlice[] Timeline(long at)
    {
        var slices = new MarketSlice[13];
        long first=CloseAt(at)-(slices.Length-1)*Width;
        for(int i=0;i<slices.Length;i++)
        {
            long t=first+i*Width;
            slices[i]=new(Badge(t),Coins.Select(k=>spot[k].TryGetValue(t,out var v)?(decimal?)v:null).ToArray());
        }
        return slices;
    }

    // 只同步内置历史以后的数据。下次仍检查上次未返回的中间档，不能只认最新一档。
    internal long SeedEnd(bool oi)=>(oi?SeedInterest:SeedPrices).Value[^1].Closed;
    internal bool Has(string symbol,bool oi,long closed)=>(oi?interest:spot)[symbol].ContainsKey(closed);
}

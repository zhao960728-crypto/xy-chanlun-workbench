namespace MarketSync;

internal sealed record PairReading(string Other, long At, int Intervals, double[] Current, double[] Peer,
    double? CurrentMove, double? PeerMove, double? Correlation, string? Problem);
internal sealed record TrendTurn(long At, string Before, string After, int Side, decimal Price);

// 两个市场的比较只用于行情说明，不影响路径选择。任一侧缺收盘都不能沿用对照币旧价。
internal static class MarketContext
{
    internal static PairReading LoadPeer(MarketArchive archive, TimeFrame main, int i, CancellationToken token)
    {
        string id = MarketArchive.Markets.Single(x=>x!=main.Market);
        long at = main.Indicators[i].ClosedAt;
        try
        {
            var book = archive.LoadRange(id,Math.Max(Candle.Minute,at-49*main.Width),at,token);
            return Compare(main,i,book.Frame(main.Period));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException or
                                    ArgumentException or FormatException or OverflowException)
        {
            token.ThrowIfCancellationRequested();
            return new(id,at,0,[],[],null,null,null,"对照币行情缺失或不可用");
        }
    }

    internal static PairReading Compare(TimeFrame main, int i, TimeFrame peer)
    {
        if (main.Period!=peer.Period || main.Market==peer.Market) throw new ArgumentException("需要同周期的另一合约");
        long at = main.Indicators[i].ClosedAt;
        int j = peer.LastClosed(at);
        if (j<0) return new(peer.Market,at,0,[],[],null,null,null,"对照币缺少同刻收盘");
        int length = Math.Min(49,Math.Min(main.Indicators[i].Count,peer.Indicators[j].Count));
        if (length<7) return new(peer.Market,at,length-1,[],[],null,null,null,"两币尚无连续 7 根共同收盘");

        double[] Path(TimeFrame f,int last)
        {
            int first = last-length+1;
            return Enumerable.Range(first,length).Select(k=>(double)(f.Bars[k].Close/f.Bars[first].Close-1)).ToArray();
        }
        static double Move(TimeFrame f,int last,int n) => (double)(f.Bars[last].Close/f.Bars[last-n].Close-1);
        double? corr = null;
        if (length==49)
        {
            var a = Enumerable.Range(i-47,48).Select(k=>Move(main,k,1)).ToArray();
            var b = Enumerable.Range(j-47,48).Select(k=>Move(peer,k,1)).ToArray();
            double am = a.Average(), bm = b.Average(), xx=0, yy=0, xy=0;
            for (int k=0;k<a.Length;k++)
            {
                double x = a[k]-am, y = b[k]-bm;
                xx+=x*x;
                yy+=y*y;
                xy+=x*y;
            }
            if (xx>0 && yy>0 && a.Min()!=a.Max() && b.Min()!=b.Max()) corr = Math.Clamp(xy/Math.Sqrt(xx*yy),-1,1);
        }
        return new(peer.Market,at,length-1,Path(main,i),Path(peer,j),Move(main,i,6),Move(peer,j,6),corr,null);
    }

    internal static TrendTurn[] Turns(TimeFrame f, int i)
    {
        var turns = new List<TrendTurn>();
        var after = Views.Classify(f,i);
        for (int j=i; j>i-240 && f.Indicators[j].Count>50 && turns.Count<4; j--)
        {
            var before = Views.Classify(f,j-1);
            if (after.Name!=before.Name)
                turns.Add(new(f.Indicators[j].ClosedAt,before.Name,after.Name,after.Side,f.Bars[j].Close));
            after=before;
        }
        return turns.ToArray();
    }
}

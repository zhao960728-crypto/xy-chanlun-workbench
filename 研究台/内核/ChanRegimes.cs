namespace MarketSync;

// 每条观察只带收盘当下可见的背景。原信号、价格结果、确认结果仍走各自的时钟。
internal sealed record PriceBackground(int Key,long At,long? Through,string Regime,double? Z,long? PriorTurn);
internal sealed record PriceContext(string Version,PriceBackground[] Rows,string PriorVersion,PriorExample[] Prior);

internal static class ChanRegimes
{
    internal const string Version = "chan-regime-1.0";
    const int Changes=72;

    // i 是触发收盘的柱，背景严格止于 i-1。Count 在行情断点归一。
    internal static PriceBackground Before(TimeFrame f,int i,int key,long? priorTurn=null)
    {
        if(f.Period!=5 || (uint)i>=f.Bars.Length)throw new ArgumentOutOfRangeException(nameof(i));
        long at=f.Bars[i].Time+f.Width;
        if(priorTurn>=at)throw new InvalidDataException("同版分型必须早于本次快验");
        if(f.Indicators[i].Count<Changes+2)
            return new(key,at,null,"未预热",null,priorTurn);
        int start=i-1-Changes;
        double first=(double)f.Bars[start].Close;
        double prev=first,square=0;
        for(int j=start+1;j<i;j++)
        {
            double price=(double)f.Bars[j].Close;
            double diff=price-prev;
            square+=diff*diff;
            prev=price;
        }
        double z=square>0?(prev-first)/Math.Sqrt(square):0;
        return new(key,at,f.Bars[i-1].Time+f.Width,z>=1?"上行":z<=-1?"下行":"震荡",z,priorTurn);
    }

    internal static PriceContext? Read(TimeFrame f,PriceLog? log)
    {
        if(f.Period!=5 || log==null)return null;
        var rows=new PriceBackground[log.Notices.Length];
        for(int j=0;j<rows.Length;j++)
        {
            var item=log.Notices[j];
            var source=f.PriceSources[item.Key];
            var bg=Before(f,source.Index,item.Key,source.PriorTurn);
            if(bg.At!=item.At || (bg.PriorTurn!=null && (!item.Quick || item.Extension!=false || bg.PriorTurn<item.Seen)))
                throw new InvalidDataException("发报时点与行情背景不符");
            rows[j]=bg;
        }
        var past=log.Notices.Where(r=>r.Quick).Select(r=>f.PriorExamples[r.Key]??
            throw new InvalidDataException("快验历史索引缺失")).ToArray();
        return new(Version,rows,ChanPrior.Version,past);
    }
}

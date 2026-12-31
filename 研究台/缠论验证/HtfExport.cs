using MarketSync;

// 仅给研究底稿使用。大周期的中枢与笔按各自的可见收盘释放。
internal static class HtfExport
{
    const long Width=300_000;
    internal readonly record struct Frame(long? ClosedAt, decimal? Low, decimal? High, long? Formed, long? Changed,
        StrokeMark? PenStart, StrokeMark? PenEnd)
    {
        internal decimal? Mid => (Low + High)/2m;
        internal int? Direction => PenEnd?.Side;
    }

    // 只接受 UTC 整周期。第一组不满从后一个边界开始，尾端未封闭的柱不进入结构计算。
    static Frame[] Build(string market, PriceBar[] five, int minutes)
    {
        int count=minutes/5;
        int begin=(int)((count-five[0].Time/Width%count)%count);
        var bars=new PriceBar[Math.Max(0,(five.Length-begin)/count)];
        if(bars.Length==0) return Array.Empty<Frame>();
        for(int i=0; i<bars.Length; i++)
        {
            int k=begin+i*count;
            PriceBar b=five[k];
            for(int j=1;j<count;j++) b=b.Extend(five[k+j]);
            bars[i]=b;
        }
        var tf=new TimeFrame(market,minutes,bars);
        var structure=tf.Structure;
        var pens=structure.Marks(bars[0].Time,bars[^1].Time+tf.Width,false);
        var rows=new Frame[bars.Length];
        int known=0;
        for(int i=0; i<bars.Length; i++)
        {
            long close=bars[i].Time+tf.Width;
            var c=structure.Center(close);
            if(c is {} q && (q.Formed>close || q.ChangedAt>close)) throw new InvalidDataException("中枢时间超前");
            if(c is {Interrupted:true} || c?.EndTime!=null) c=null;
            // 两端均按实际确认时间释放。初笔可在同一收盘同时提供起点与终点。
            while(known<pens.Length && pens[known].ConfirmedAt<=close) known++;
            StrokeMark? start=null,end=null;
            if(known>=2 && pens[known-2].Chain==pens[known-1].Chain)
            {
                var a=pens[known-2];
                var b=pens[known-1];
                if(a.Time>=b.Time || a.ConfirmedAt>b.ConfirmedAt || b.Time+tf.Width>b.ConfirmedAt ||
                   b.ConfirmedAt>close || a.Side!=-b.Side || Math.Sign(b.Price-a.Price)!=b.Side)
                    throw new InvalidDataException("已确认笔端点时序或方向异常");
                start=a; end=b;
            }
            rows[i]=new Frame(close,c?.Core.Low,c?.Core.High,c?.Formed,c?.ChangedAt,start,end);
        }
        return rows;
    }

    static Frame At(Frame[] table, long at, int minutes)
    {
        if(table.Length==0 || at<table[0].ClosedAt!.Value) return default;
        long w=minutes*60_000L;
        int index=checked((int)((at-table[0].ClosedAt!.Value)/w));
        if(index>=table.Length || table[index].ClosedAt!=at-at%w) throw new InvalidDataException("高周期未正确对齐");
        return table[index];
    }

    internal static void Write(TimeFrame f,string folder)
    {
        if(f.Period!=5)throw new ArgumentException("需要五分钟底本");
        var a=Build(f.Market,f.Bars,15);
        var b=Build(f.Market,f.Bars,30);
        var c=Build(f.Market,f.Bars,60);
        using var writer=new StreamWriter(Path.Combine(folder,f.Market[..3]+"_htf.csv"));
        writer.WriteLine("at,mid15,pen15,mid30,pen30,mid60,pen60");
        static string Fields(Frame f)=>$"{(f.Mid?.ToString()??"NaN")},{f.Direction??0}";
        foreach(var bar in f.Bars)
        {
            long at=bar.Time+Width;
            writer.WriteLine($"{at},{Fields(At(a,at,15))},{Fields(At(b,at,30))},{Fields(At(c,at,60))}");
        }
    }
}

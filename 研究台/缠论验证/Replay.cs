using MarketSync;

internal static class Replay
{
    static long Utc(int y,int m,int d)=>new DateTimeOffset(y,m,d,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();
    internal static readonly long Start=Utc(2025,8,18), Begin=Utc(2025,12,1), Development=Utc(2026,6,1), Lock=Utc(2026,9,1);
    internal const long End=1798253700000;
    internal const int Horizon=48;

    internal static void Export(TimeFrame f,long end,string folder)
    {
        var s=f.Structure;
        string name=f.Market[..3]+"_"+f.Period;
        using var log=new StreamWriter(Path.Combine(folder,name+"_watch.csv"));
        using var original=new StreamWriter(Path.Combine(folder,name+"_strict.csv"));
        const string shared="id,kind,side,follow,version,extreme,price,at,close,age,move6,boundary";
        log.WriteLine(shared+",seen,wait,span,extending,opposite,move,momentum,match,resolved,status,aligned,eligible,reason,drawdown,fastSeen,first,impulse,selected,quick,firstSelected,firstQuick");
        original.WriteLine(shared);
        if(f.Period==5)
        {
            using var prices=new StreamWriter(Path.Combine(folder,name+"_prices.csv"));
            prices.WriteLine("at,open,high,low,close");
            foreach(var c in f.Bars)
                prices.WriteLine($"{c.Time+f.Width},{c.Open},{c.High},{c.Low},{c.Close}");
        }
        string Row(SignalRevision r,int i)
        {
            var p=r.Signal;
            var b=f.Bars[i];
            var at=b.Time+f.Width;
            var direction=Direction(f,i,p.Side);
            return $"{p.Id},{p.Kind},{p.Side},{p.FollowLevel},{r.Version},{p.ExtremeTime},{p.Price},{at},{b.Close},{(at-p.ExtremeTime)/f.Width-1},{direction.Move},{direction.Barrier}";
        }
        int total=0,strict=0,miss=0,live=0;
        foreach (var r in s.Changes(0,end))
        {
            if(s.VisiblePreview(r))total++;
            if (r.Phase!=SignalPhase.Confirmed || !r.Signal.Valid) continue;
            strict++;
            original.WriteLine(Row(r,f.LastClosed(r.ObservedAt)));
        }
        int seen=0;
        var peaks=new decimal[6];
        var projected=new bool[6];
        static int Flag(bool value)=>value?1:0;
        foreach (var alert in ChanAlerts.Trace(f))
        {
            var b=alert.Reading;
            if (b.Wait==0) seen++;
            bool aligned=b.Turn.Side==b.Signal.Side && b.Turn.Extreme==b.Signal.ExtremeTime;
            if (!aligned)miss++;
            var r=b.Source;
            var (status,resolved,note)=s.Outcome(r,Math.Min(end,b.At+Horizon*f.Width));
            bool hit=status=="原极值确认";
            if (resolved<=b.At || b.Wait<0 || b.Age<0 || f.Bars[b.Index].Time+f.Width!=b.At)
                throw new InvalidDataException("读取了已失效的版本或时钟异常");
            var c=f.Bars[b.Index];
            var t=f.Indicators[b.Index];
            var p=r.Signal;
            int key=(p.Kind-1)*2+(p.Side>0?0:1);
            if(b.Wait==0){peaks[key]=0;projected[key]=false;}
            peaks[key]=Math.Max(peaks[key],p.Side*((p.Side>0?c.High:c.Low)-p.Price));
            double distance=t.ATR>0?(double)peaks[key]/t.ATR:double.NaN;
            bool fastSeen=projected[key];
            if(b.Projected)projected[key]=true;
            string reason=note.Length>32?status:note.Replace(',','，').ReplaceLineEndings(" ");
            double momentum=f.Macd[b.Index].Histogram*p.Side;
            log.WriteLine($"{Row(r,b.Index)},{r.ObservedAt},{b.Wait},{b.Turn.Span},{Flag(b.Turn.Extending)},{Flag(b.Turn.Opposite)},{b.Move},{momentum},{Flag(hit)},{resolved},{status},{Flag(aligned)},{Flag(b.Eligible)},{reason},{distance-b.Move},{Flag(fastSeen)},{Flag(alert.First)},{Flag(b.Impulse)},{Flag(b.Selected)},{Flag(b.Quick)},{Flag(alert.Selected)},{Flag(alert.Quick)}");
            live++;
        }
        if (total!=seen) throw new InvalidDataException($"漏记有效候选 {total}/{seen}");
        Console.WriteLine($"{name}: bars={f.Bars.Length}, strict={strict}, preview={total}, live={live}, differentTurn={miss}");
    }

    // 仅事后诊断，不参加任何提示。以提示后的下一根开盘为起点，同柱双触先算不利。
    internal static (double? Move,int? Barrier) Direction(TimeFrame f,int i,int side)
    {
        if(i+6>=f.Bars.Length || f.Bars[i+6].Time-f.Bars[i].Time!=6*f.Width)return (null,null);
        decimal entry=f.Bars[i+1].Open;
        double move=(double)((f.Bars[i+6].Close/entry-1)*side);
        double atr=f.Indicators[i].ATR;
        if(i+12>=f.Bars.Length || !(atr>0) || f.Bars[i+12].Time-f.Bars[i].Time!=12*f.Width)return (move,null);
        for(int j=1;j<=12;j++)
        {
            var b=f.Bars[i+j];
            if ((double)((side>0?b.Low:b.High)-entry)*side<=-atr) return (move,-1);
            if ((double)((side>0?b.High:b.Low)-entry)*side>=atr) return (move,1);
        }
        return (move,0);
    }
}

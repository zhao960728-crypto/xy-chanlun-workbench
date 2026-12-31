using System.Globalization;

namespace MarketSync;

// 原快验、逐分试算、仅余一分钟是三套独立的首报。真实正式点总是另起一条。
// 当刻读数内没有处置或价格结果。两个试算都不能写入结构、策略或原来的快验。
internal sealed record CloseMeasures(int Used, decimal StandardHigh, decimal StandardLow, decimal High,
    decimal Low, decimal Atr, decimal Distance, decimal Margin, decimal VolumeRatio);
internal sealed record CloseEvent(SignalRevision Source,int MainIndex,int MinuteIndex,long At,bool Quick,
    bool Trial,bool Last,bool Formal,bool Extension,CloseMeasures? Measures);
internal sealed record CloseNotice(int Key,long At,long MainAt,long Seen,string Id,string Name,int Side,int Kind,
    int Follow,int Version,long Extreme,decimal Price,decimal Close,bool Ready,bool Quick,bool Trial,bool Last,
    bool Formal,bool Extension,CloseMeasures? Measures);
internal sealed record CloseTrialLog(string Version,long? First,CloseNotice[] Notices,
    PriceOutcome[] Outcomes,PricePath[] Paths);

internal sealed partial class FrameBook
{
    CloseEvent[]? closeEvents;
    object? closeEventsGate;
    internal CloseEvent[] CloseEvents=>LazyInitializer.EnsureInitialized(ref closeEvents,ref closeEventsGate,
        ()=>ChanCloseTrial.Build(this,Frame(5)));
}

internal static class ChanCloseTrial
{
    internal const string Version="chan-close-1.0";
    const long M=Candle.Minute, W=5*M, Day=86_400_000L;

    // start 是未闭合五分钟桶的第一分钟。仅查看该桶前 used 条完整分钟。
    // 前 20 桶也只取各自前 used 分钟，不能把一部分量与完整五分钟量相除。
    internal static CloseMeasures? Check(PriceBar[] minutes,int start,int used,long mainAt,
        SignalEvent p,decimal standardHigh,decimal standardLow,decimal atr)
    {
        if(used is <1 or >4 || start<100 || start+used>minutes.Length || atr<=0 || standardHigh<standardLow ||
           minutes[start-100].Time!=mainAt-100*M || minutes[start+used-1].Time+M!=mainAt+used*M)
            return null;
        var b=minutes[start];
        for(int j=1;j<used;j++)b=b.Extend(minutes[start+j]);
        if(b.Volume<=0 || b.High<=b.Low || (2*b.Close-b.High-b.Low)*p.Side<0)return null;
        if((p.Side>0 ? b.Low<=p.Price : b.High>=p.Price) ||
           SignalLedger.PriceBreach(p,b.Low,b.High)!=null)return null;
        bool above=b.High>standardHigh && b.Low>standardLow;
        bool below=b.High<standardHigh && b.Low<standardLow;
        if(!above && !below)return null;
        decimal margin=above? b.Close-standardLow:standardHigh-b.Close;
        decimal distance=p.Side*(b.Close-p.Price);
        // 缓冲按剩余完整分钟数的平方根增加，同号只发一次。均为正数，比较平方。
        decimal scale=(5-used)*atr*atr;
        if(4*margin*margin<scale || 16*distance*distance<9*scale)return null;
        decimal sum=0;
        for(int i=start-100;i<start;i+=5)
            for(int j=0;j<used;j++)sum+=minutes[i+j].Volume;
        if(40*b.Volume>3*sum || sum<=0)return null;
        return new(used,standardHigh,standardLow,b.High,b.Low,atr,distance/atr,margin/atr,20*b.Volume/sum);
    }

    internal static CloseEvent[] Build(FrameBook data,TimeFrame frame)
    {
        if(frame.Period!=5)throw new ArgumentException("临收试算只接受五分钟主结构");
        if(frame.Bars.Length==0)return [];
        var seen=new Dictionary<(string,int), (bool Quick,bool Trial,bool Last)>();
        List<CloseEvent> output=[];
        foreach(var alert in frame.TraceAlerts)
        {
            var now=alert.Reading;
            var p=now.Signal;
            var key=(p.Id,p.FollowLevel);
            var done=seen.GetValueOrDefault(key);
            if(done.Quick)continue;
            if(alert.Quick)
            {
                output.Add(new(now.Source,now.Index,data.Cut(now.At)-1,now.At,true,!done.Trial,!done.Last,
                    false,now.Selected,null));
                seen[key]=(true,true,true);
                continue;
            }
            if(done.Trial && done.Last || !now.Eligible || !now.Turn.Opposite)continue;
            var unit=frame.Indicators[now.Index].ATR;
            if(!double.IsFinite(unit) || unit<=0)continue;
            var atr=decimal.Parse(unit.ToString("R",CultureInfo.InvariantCulture),NumberStyles.Float,
                CultureInfo.InvariantCulture);
            int start=data.Cut(now.At);
            for(int used=1;used<5;used++)
            {
                bool trial=!done.Trial,last=!done.Last && used==4;
                if(!trial && !last)continue;
                var check=Check(data.Minutes,start,used,now.At,p,now.Turn.StandardHigh,now.Turn.StandardLow,atr);
                if(check==null)continue;
                output.Add(new(now.Source,now.Index,start+used-1,now.At+used*M,false,trial,last,false,false,check));
                done.Trial|=trial;
                done.Last|=last;
                seen[key]=done;
            }
        }
        foreach(var r in frame.Structure.Changes(0,long.MaxValue))
        {
            if(r.Phase!=SignalPhase.Confirmed || !r.Signal.Valid)continue;
            int i=frame.Visible(r.ObservedAt)-1;
            if(i<0 || frame.Bars[i].Time+W!=r.ObservedAt)throw new InvalidDataException("正式点缺少主柱");
            output.Add(new(r,i,data.Cut(r.ObservedAt)-1,r.ObservedAt,false,false,false,true,false,null));
        }
        return output.OrderBy(x=>x.At).ThenBy(x=>x.Formal).ThenBy(x=>x.Source.Signal.Kind)
            .ThenByDescending(x=>x.Source.Signal.Side).ThenBy(x=>x.Source.Signal.FollowLevel).ToArray();
    }

    internal static CloseTrialLog Read(FrameBook data,long from,long through) =>
        Window(data,data.Frame(5),data.CloseEvents,from-ChanPriceView.Days90,through);

    internal static CloseTrialLog Window(FrameBook data,TimeFrame frame,CloseEvent[] records,long after,long through)
    {
        var bars=data.Minutes;
        int lo=HistoryIndex.After(records,after,x=>x.At),hi=HistoryIndex.After(records,through,x=>x.At);
        long? first=frame.Bars.Length>0 && frame.Bars[0].Time+W<=through? frame.Bars[0].Time+W:null;
        if(hi<=lo)return new(Version,first,[],[],[]);
        var notices=new CloseNotice[hi-lo];
        List<PriceOutcome> outcomes=[];
        List<PricePath> paths=[];
        for(int j=lo;j<hi;j++)
        {
            var x=records[j];
            var p=x.Source.Signal;
            int i=x.MinuteIndex,k=x.MainIndex;
            long start=frame.Bars[k+1-frame.Indicators[k].Count].Time+W;
            bool ready=(x.At/Day+3)/7-(start/Day+3)/7>=ChanPriceModel.MinGroups;
            if(bars[i].Time+M!=x.At || x.Source.ObservedAt>x.At)throw new InvalidDataException("临收试算时间不一致");
            notices[j-lo]=new(j,x.At,frame.Bars[k].Time+W,x.Source.ObservedAt,p.Id,p.Name,p.Side,p.Kind,
                p.FollowLevel,x.Source.Version,p.ExtremeTime,p.Price,bars[i].Close,ready,x.Quick,x.Trial,x.Last,
                x.Formal,x.Extension,x.Measures);
            if(!x.Formal)
            {
                var res=frame.Structure.Outcome(x.Source,Math.Min(through,x.At+240*M));
                if(res.At is long t)
                {
                    if(t<=x.At)throw new InvalidDataException("原版处置不应早于临收试报或与其同时");
                    outcomes.Add(new(j,t,res.Status,res.Note));
                }
            }
            if(x.At+30*M<=through && i+30<bars.Length && bars[i+30].Time+M==x.At+30*M)
            {
                var entry=bars[i+1].Open;
                var end=bars[i+30].Close;
                paths.Add(new(j,x.At+30*M,entry,end,(end/entry-1)*p.Side));
            }
        }
        return new(Version,first,notices,outcomes.OrderBy(x=>x.At).ToArray(),paths.ToArray());
    }
}

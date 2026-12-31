namespace MarketSync;

internal enum TurnReason : byte { None, Feature, ReverseFeature, SubscaleBridge }
internal readonly record struct StrokeMark(long Time, decimal Price, int Side, long ConfirmedAt, int Chain, TurnReason Reason=TurnReason.None);
internal readonly record struct Sketch(StrokeMark From, StrokeMark To, bool AwaitReverse=false);

internal readonly record struct PriceRange(decimal High, decimal Low, long HighAt, long LowAt)
{
    public bool Includes(PriceRange other) =>
        (High>=other.High && Low<=other.Low) || (other.High>=High && other.Low<=Low);
    public bool Above(PriceRange other) => High>other.High && Low>other.Low;
    public PriceRange Merge(PriceRange other,bool rising)
    {
        bool h=rising ? other.High>=High : other.High<=High;
        bool l=rising ? other.Low>=Low : other.Low<=Low;
        return new(h?other.High:High,l?other.Low:Low,h?other.HighAt:HighAt,l?other.LowAt:LowAt);
    }
    public static int Fractal(PriceRange a,PriceRange b,PriceRange c) =>
        b.Above(a)&&b.Above(c)?1:a.Above(b)&&c.Above(b)?-1:0;
}

internal sealed class StrokeDirection(StrokeMode mode=StrokeMode.Strict)
{
    readonly record struct Pivot(StrokeMark Mark,long Index,ZoneBand Neighborhood);
    readonly record struct PendingPivot(StrokeMark Mark,long Index,ZoneBand LeftAndCenter);
    PendingPivot? pending;
    decimal runHigh=decimal.MinValue,runLow=decimal.MaxValue,legHigh=decimal.MinValue,legLow=decimal.MaxValue;
    PriceRange? seedUp,seedDown,lastRaw,left,middle;
    PriceRange tail;
    bool initialized,rising,locked;
    long tailIndex;
    Pivot? previous,turning;
    decimal? priorHigh,high,priorLow,low;
    public int? Direction { get; private set; }
    internal Func<StrokeMark,StrokeMark,long,bool>? SubscaleConfirmed {get;set;}
    public Sketch? Draft => previous is Pivot a && turning is Pivot b ? new(a.Mark,b.Mark) : null;

    // 只观察当前收盘可见的标准 K 线，不调用 Accept，也不封口仍可发生包含合并的右翼。
    internal TurnProgress Progress(int index)
    {
        if (turning is not Pivot last || previous is null) return new(index,0,0,0,false,false);
        int side = -last.Mark.Side;
        long span = tailIndex-last.Index;
        bool extending = side>0 ? rising && tail.High>last.Neighborhood.High &&
                tail.High>=runHigh && tail.Low>last.Mark.Price :
            !rising && tail.Low<last.Neighborhood.Low && tail.Low<=runLow && tail.High<last.Mark.Price;
        bool opposite = false;
        if (pending is PendingPivot p && p.Mark.Side==side && p.Index-last.Index>=4)
        {
            var box = new ZoneBand(Math.Min(p.LeftAndCenter.Low,tail.Low),Math.Max(p.LeftAndCenter.High,tail.High));
            opposite = Separates(last,new(p.Mark,p.Index,box)) &&
                (side>0 ? p.Mark.Price>=runHigh : p.Mark.Price<=runLow);
        }
        // runLow / runHigh 只到已处理的标准柱。当前中柱与未封口尾柱还须算入。
        decimal margin=middle is not PriceRange center ? 0 : side>0
            ? Math.Min(runLow,Math.Min(center.Low,tail.Low))-last.Mark.Price
            : last.Mark.Price-Math.Max(runHigh,Math.Max(center.High,tail.High));
        return new TurnProgress(index,last.Mark.Time,side,checked((int)span),extending,opposite)
            { Clearance=margin, StandardHigh=tail.High, StandardLow=tail.Low };
    }

    public bool Observe(PriceBar bar,long at,int chain,List<StrokeMark> marks,List<StrokeMark> fractals)
    {
        var incoming=new PriceRange(bar.High,bar.Low,bar.Time,bar.Time);
        if(!initialized)
        {
            if(lastRaw==null){lastRaw=seedUp=seedDown=incoming;return false;}
            if(lastRaw.Value.Includes(incoming))
            {
                seedUp=seedUp!.Value.Merge(incoming,true);
                seedDown=seedDown!.Value.Merge(incoming,false);
                lastRaw=incoming;return false;
            }
            rising=incoming.Above(lastRaw.Value);
            tail=(rising?seedUp:seedDown)!.Value;
            initialized=true;
        }
        if(tail.Includes(incoming)){tail=tail.Merge(incoming,rising);return false;}
        bool reconsidered=pending.HasValue;
        // 此时右侧标准 K 线才完整。分型位置可先显示，笔以完整三根的价格区间判断。
        if(middle is PriceRange evaluated)
        {
            if(turning.HasValue)
            {
                runHigh=Math.Max(runHigh,evaluated.High);runLow=Math.Min(runLow,evaluated.Low);
                if(previous.HasValue){legHigh=Math.Max(legHigh,evaluated.High);legLow=Math.Min(legLow,evaluated.Low);}
            }
            if(pending is PendingPivot candidate)
            {
                var box=new ZoneBand(Math.Min(candidate.LeftAndCenter.Low,tail.Low),Math.Max(candidate.LeftAndCenter.High,tail.High));
                Accept(new(candidate.Mark with{ConfirmedAt=at},candidate.Index,box),marks);pending=null;
            }
        }
        rising=incoming.Above(tail);
        left=middle;middle=tail;tail=incoming;tailIndex++;
        if(left is not PriceRange a || middle is not PriceRange b)return reconsidered;
        int side=PriceRange.Fractal(a,b,tail);
        if(side==0)return reconsidered;
        var mark=new StrokeMark(side>0?b.HighAt:b.LowAt,side>0?b.High:b.Low,side,at,chain);
        fractals.Add(mark);
        pending=new(mark,tailIndex-1,new(Math.Min(a.Low,b.Low),Math.Max(a.High,b.High)));
        return true;
    }

    static bool Separates(Pivot a,Pivot b)
    {
        var top=a.Mark.Side>0?a:b;var bottom=a.Mark.Side<0?a:b;
        return top.Mark.Price>bottom.Neighborhood.High && bottom.Mark.Price<top.Neighborhood.Low;
    }
    void SetTurning(Pivot p)
    {
        turning=p;runHigh=decimal.MinValue;runLow=decimal.MaxValue;
    }
    void Accept(Pivot next,List<StrokeMark> marks)
    {
        if(turning is not Pivot last){SetTurning(next);return;}
        int side=next.Mark.Side;
        if(side==last.Mark.Side)
        {
            if(side>0?next.Mark.Price<last.Mark.Price:next.Mark.Price>last.Mark.Price)return;
            if(previous is Pivot start)
            {
                // 相反分型首次连接已经通过完整三翼检查。反向笔成立前，严格创新高/低的
                // 同向分型是原候选的延伸，只在完整右翼封口且抵达区间极值后接受。
                if(side>0?next.Mark.Price<legHigh:next.Mark.Price>legLow)return;
                if(next.Mark.Price==last.Mark.Price && (mode!=StrokeMode.Strict || !Separates(start,next)))return;
            }
            SetTurning(next);return;
        }
        int minSpan=mode==StrokeMode.Loose?3:4;
        bool sep=mode==StrokeMode.Strict?Separates(last,next):(side>0?next.Mark.Price>last.Mark.Price:next.Mark.Price<last.Mark.Price);
        bool extremeOk=!(side>0?next.Mark.Price<runHigh:next.Mark.Price>runLow);
        bool subscaleBridge=false;
        if(next.Index-last.Index<minSpan)
        {
            if(mode!=StrokeMode.Loose && next.Index-last.Index==3 && sep && extremeOk &&
               SubscaleConfirmed?.Invoke(last.Mark,next.Mark,next.Mark.ConfirmedAt)==true)
            {
                subscaleBridge=true;
            }
            else return;
        }
        else if(!sep || !extremeOk)return;
        if(previous is Pivot origin)
        {
            long at=next.Mark.ConfirmedAt;
            if(!locked){Lock(origin.Mark with {ConfirmedAt=at},marks);locked=true;}
            Lock(last.Mark with {ConfirmedAt=at,Reason=subscaleBridge?TurnReason.SubscaleBridge:last.Mark.Reason},marks);
        }
        previous=last;legHigh=runHigh;legLow=runLow;SetTurning(subscaleBridge?next with{Mark=next.Mark with{Reason=TurnReason.SubscaleBridge}}:next);
    }
    void Lock(StrokeMark mark,List<StrokeMark> marks)
    {
        marks.Add(mark);
        if(mark.Side>0){priorHigh=high;high=mark.Price;}else{priorLow=low;low=mark.Price;}
        if(priorHigh.HasValue && priorLow.HasValue)
            Direction=high>priorHigh&&low>priorLow?1:high<priorHigh&&low<priorLow?-1:0;
    }
}

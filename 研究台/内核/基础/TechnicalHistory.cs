using System.Globalization;

namespace MarketSync;

internal readonly record struct TechnicalReading(long ClosedAt,int Count,double ATR,double PlusDI,double MinusDI,double ADX,
    double High20,double Low20,double High10,double Low10,double RelativeVolume,
    double BollMid=double.NaN,double BollUpper=double.NaN,double BollLower=double.NaN,double BollWidth=double.NaN)
{
    internal double Rsi14 {get;init;} = double.NaN;
    internal double Ema20 {get;init;} = double.NaN;
    internal double Ema50 {get;init;} = double.NaN;
    internal double Ema200 {get;init;} = double.NaN;
    public int Direction => PlusDI>MinusDI?1:MinusDI>PlusDI?-1:0;
    public bool Supports(int side) => ADX>=20 && Direction==side && RelativeVolume>=1;
    public string TrendVerdict(int side)
    {
        if(!double.IsFinite(ADX) || !double.IsFinite(RelativeVolume))return "指标预热或量能缺失";
        if(Supports(side))return "通过";
        var failed=new List<string>(3);
        if(ADX<20)failed.Add("ADX<20");
        if(Direction!=side)failed.Add("DI方向不符");
        if(RelativeVolume<1)failed.Add("量比<1");
        return string.Join(" / ",failed);
    }
    public string Strength => double.IsFinite(ADX)?(ADX>=20?"方向性较强":"方向性较弱"):"预热中";
    public static string Number(double value,string format="0.##") =>
        double.IsFinite(value)?value.ToString(format,CultureInfo.InvariantCulture):"—";
    public string Summary => $"ADX14 {Number(ADX)}  ·  +DI {Number(PlusDI)} / −DI {Number(MinusDI)}  ·  量比 {Number(RelativeVolume)}";
    public string BollSummary => double.IsFinite(BollMid)
        ? $"BOLL(20,2) 中轨 {Number(BollMid,"0.######")} · 区间 {Number(BollLower,"0.######")}–{Number(BollUpper,"0.######")} · 带宽 {BollWidth:P2}"
        : "BOLL(20,2) 预热中";
    public string Detail => $"{Summary}。ATR14 {Number(ATR,"0.######")}，前20根通道 {Number(Low20,"0.######")}–{Number(High20,"0.######")}，前10根退出区间 {Number(Low10,"0.######")}–{Number(High10,"0.######")}。{BollSummary}。RSI14 {Number(Rsi14)}，EMA20 / 50 / 200 为 {Number(Ema20)} / {Number(Ema50)} / {Number(Ema200)}。";
}

// 从最近收盘价减去统一基准再计算总体方差，避免高价窄幅波动时两个大平方数相减。
internal static class Bollinger20
{
    internal static BollPoint Read(decimal close,int index,Func<int,PriceBar> barAt)
    {
        double origin=(double)close, sum=0, sumSq=0;
        for(int d=1;d<20;d++)
        {
            double delta=(double)barAt(index-d).Close-origin;
            sum+=delta;
            sumSq+=delta*delta;
        }
        return FromDeltas(origin,sum,sumSq);
    }
    internal static BollPoint FromDeltas(double origin,double sum,double sumSq)
    {
        double mean=sum/20, mid=origin+mean;
        double half=2*Math.Sqrt(Math.Max(0,sumSq/20-mean*mean));
        return new(mid+half,mid,mid-half);
    }
}

// 仅批量回测保留前 20 根转换后的价格与成交量，不放大逐块存档的 WilderState。
internal readonly record struct IndicatorBar(double High,double Low,double Close,double Volume)
{
    internal const int Capacity=32; // 至少 21 个位置，取二次幂便于环形寻址
    internal static int Slot(int index)=>index&(Capacity-1);
    internal IndicatorBar(in PriceBar bar):this((double)bar.High,(double)bar.Low,(double)bar.Close,(double)bar.Volume) {}
}

// 可复制的 Wilder 状态。快照只保留每个块开始前的状态，回放与顺序回测采用相同的更新。
internal struct WilderState
{
    const int Period=14;
    int count;
    long lastOpen;
    decimal lastHigh,lastLow;
    double lastClose,atrSum,diTR,positiveDM,negativeDM,adx;
    double gain,loss,ema20,ema50,ema200;
    internal readonly double Atr14=>count>Period?atrSum/Period:double.NaN;
    public void Push(PriceBar bar,long width)
    {
        if(count>0 && bar.Time-lastOpen!=width)this=default;
        double high=(double)bar.High,low=(double)bar.Low,close=(double)bar.Close;
        if(count==0)ema20=ema50=ema200=close;
        else
        {
            ema20+=(close-ema20)*(2d/21);
            ema50+=(close-ema50)*(2d/51);
            ema200+=(close-ema200)*(2d/201);
            if(count>Period){gain-=gain/Period;loss-=loss/Period;}
            gain+=Math.Max(0,close-lastClose);
            loss+=Math.Max(0,lastClose-close);
            double tr=Math.Max(high-low,Math.Max(Math.Abs(high-lastClose),Math.Abs(low-lastClose)));
            // 等幅向外扩展不贡献方向运动。先按行情原始十进制精度比较，避免相减误差误判方向。
            decimal up=bar.High-lastHigh,down=lastLow-bar.Low;
            double plus=up>0 && up>down?(double)up:0,minus=down>0 && down>up?(double)down:0;
            if(count>Period)atrSum-=atrSum/Period;
            atrSum+=tr;
            if(count>=Period)
            {
                diTR-=diTR/Period;positiveDM-=positiveDM/Period;negativeDM-=negativeDM/Period;
            }
            diTR+=tr;positiveDM+=plus;negativeDM+=minus;
            if(count>=Period)
            {
                double total=positiveDM+negativeDM;
                double dx=total>0?100*Math.Abs(positiveDM-negativeDM)/total:0;
                if(count<2*Period)
                {
                    adx+=dx;
                    if(count==2*Period-1)adx/=Period;
                }
                else if(total>0)adx+=(dx-adx)/Period;
            }
        }
        lastOpen=bar.Time;lastHigh=bar.High;lastLow=bar.Low;lastClose=close;count++;
    }

    public readonly TechnicalReading Read(int index,long width,Func<int,PriceBar> barAt)
    {
        Span<IndicatorBar> window=stackalloc IndicatorBar[IndicatorBar.Capacity];
        if(count>10)
            for(int d=0;d<=Math.Min(20,count-1);d++)
                window[IndicatorBar.Slot(index-d)]=new(barAt(index-d));
        return Read(index,width,window);
    }

    internal readonly TechnicalReading Read(int index,long width,ReadOnlySpan<IndicatorBar> window)
    {
        double missing=double.NaN,hi20=missing,lo20=missing,hi10=missing,lo10=missing,rvol=missing;
        double bollMid=missing,bollUpper=missing,bollLower=missing,bollWidth=missing;
        if(count>10)
        {
            // count 在缺口处归零，绝不回看上一段。布林使用含本根的 20 根，
            // 高低通道与相对量只取此前收盘。逆序累加与图表计算保持一致。
            ref readonly var current=ref window[IndicatorBar.Slot(index)];
            hi10=double.NegativeInfinity;lo10=double.PositiveInfinity;
            int prior=Math.Min(20,count-1);double high=hi10,low=lo10,volume=0;
            double sum=0,sumSq=0;
            for(int d=1;d<=prior;d++)
            {
                ref readonly var b=ref window[IndicatorBar.Slot(index-d)];
                high=Math.Max(high,b.High);low=Math.Min(low,b.Low);volume+=b.Volume;
                if(d<20)
                {
                    double delta=b.Close-current.Close;
                    sum+=delta;sumSq+=delta*delta;
                }
                if(d==10){hi10=high;lo10=low;}
            }
            if(prior==20)
            {
                hi20=high;lo20=low;
                if(volume>0)rvol=current.Volume/(volume/20);
            }
            if(count>=20)
            {
                (bollUpper,bollMid,bollLower)=Bollinger20.FromDeltas(current.Close,sum,sumSq);
                bollWidth=bollMid>0?(bollUpper-bollLower)/bollMid:missing;
            }
        }
        double plus=count<=Period?missing:diTR>0?100*positiveDM/diTR:0;
        double minus=count<=Period?missing:diTR>0?100*negativeDM/diTR:0;
        return new(lastOpen+width,count,Atr14,plus,minus,
            count>=2*Period?adx:missing,hi20,lo20,hi10,lo10,rvol,bollMid,bollUpper,bollLower,bollWidth)
        {
            Rsi14=count<=Period?missing:gain+loss>0?100*gain/(gain+loss):50,
            Ema20=ema20,Ema50=ema50,Ema200=ema200
        };
    }
}

internal static class TechnicalHistory
{
    public static TechnicalReading[] Build(PriceBar[] bars,int minutes,CancellationToken token=default,int? end=null)
    {
        var state=new WilderState();long width=FrameBook.Width(minutes);
        int count=end??bars.Length;
        if((uint)count>(uint)bars.Length)throw new ArgumentOutOfRangeException(nameof(end));
        token.ThrowIfCancellationRequested();
        var result=new TechnicalReading[count];
        Span<IndicatorBar> window=stackalloc IndicatorBar[IndicatorBar.Capacity];
        for(int i=0;i<result.Length;i++)
        {
            if((i&1023)==0)token.ThrowIfCancellationRequested();
            window[IndicatorBar.Slot(i)]=new(bars[i]);
            state.Push(bars[i],width);result[i]=state.Read(i,width,window);
        }
        return result;
    }
}

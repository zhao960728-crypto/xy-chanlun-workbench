namespace MarketSync;

// 五分钟收盘当刻可见的价量。高周期不使用正在形成的桶。换段时从头累计。
internal sealed record FlowMeasures(long Closed15,long Closed60,long Closed240,
    double Move15,double Move60,double Move240,double? VolumeRatio,double? RecentVolumeRatio,
    double Efficiency6,double Efficiency36,double Activity);

internal sealed class ChanFlowFeatures
{
    internal const int Size=66, Warm=300;
    internal const long W=5*Candle.Minute;
    readonly PriceBar[] bars,minutes;
    readonly int origin,firstMinute;
    readonly double[] closes,changes,trueRange,quantity,turnover,minuteVol;
    internal readonly long FirstClose;
    internal readonly int Length;

    // 一次只处理一个无缺口的连续段。累计量的下标是右端以外的第一个位置。
    internal ChanFlowFeatures(PriceBar[] five,PriceBar[] minute,int begin,int end)
    {
        origin=begin;
        bars=five;
        minutes=minute;
        FirstClose=five[begin].Time+W;
        Length=end-begin;
        firstMinute=HistoryIndex.After(minutes,FirstClose-W-1,m=>m.Time);
        int stop=firstMinute+5*Length;
        if(Length<=0 || stop>minutes.Length || minutes[firstMinute].Time!=FirstClose-W ||
           minutes[stop-1].Time+Candle.Minute!=FirstClose+(Length-1)*W)
            throw new InvalidDataException("量价背景缺少连续分钟");
        closes=new double[Length];
        changes=new double[Length+1];
        trueRange=new double[Length+1];
        quantity=new double[Length+1];
        turnover=new double[Length+1];
        minuteVol=new double[5*Length+1];
        for(int i=0;i<Length;i++)
        {
            ref readonly var bar=ref five[i+begin];
            double close=closes[i]=(double)bar.Close,prev=i>0?closes[i-1]:close;
            if(bar.Time!=FirstClose+(i-1)*W)throw new InvalidDataException("五分钟行情断点");
            changes[i+1]=changes[i]+Math.Abs(close-prev);
            trueRange[i+1]=trueRange[i]+(Math.Max(prev,(double)bar.High)-Math.Min(prev,(double)bar.Low));
            quantity[i+1]=quantity[i]+(double)bar.Volume;
            turnover[i+1]=turnover[i]+close*(double)bar.Volume;
        }
        for(int j=0;j<5*Length;j++)minuteVol[j+1]=minuteVol[j]+(double)minute[firstMinute+j].Volume;
    }

    static double Ratio(double x,double y)=>y>0?x/y:0;
    static double Average(double[] a,int end,int n)=>(a[end+1]-a[end+1-n])/n;
    static double Change(double x,double y)=>y>0?Math.Tanh(Math.Log(Math.Clamp(x/y,.01,100))):0;
    static double Position(double c,double h,double l)=>Ratio(2*c-h-l,h-l);

    internal int Before(long exclusive) => (int)Math.Clamp((exclusive-FirstClose+W-1)/W,0,Length);
    internal int Label(int i)=>Math.Sign(bars[origin+i+6].Close-bars[origin+i+1].Open);

    int Complete(int i,int step)
    {
        // 按 UTC 固定相位。缺口后重新预热，不能把缺口后一根当作日界。
        long phase=(FirstClose+i*W)/W;
        return i-(int)(phase%step);
    }

    double Strength(int end,int step)
    {
        double sum=0,square=0;
        for(int k=0;k<4;k++)
        {
            int at=end-step*k;
            double delta=closes[at]-closes[at-step];
            sum+=delta;square+=delta*delta;
        }
        return Ratio(sum,Math.Sqrt(4*square));
    }

    internal void Fill(int i,Span<double> x)
    {
        if(i<Warm || i>=Length || x.Length!=Size)throw new ArgumentOutOfRangeException(nameof(i));
        int j=i*5+4;
        ref readonly var b=ref bars[i+origin];
        ref readonly var minute=ref minutes[firstMinute+j];
        double c=closes[i],open=(double)b.Open,high=(double)b.High,low=(double)b.Low;
        double tr=Math.Max(Average(trueRange,i,24),c*1e-7);
        double norm=Math.Max(Average(changes,i,48),tr*.15);
        int p=0;
        ReadOnlySpan<int> periods=[1,3,6,12,24,48,96,288];
        foreach(int k in periods)x[p++]=Math.Tanh((c-closes[i-k])/(norm*Math.Sqrt(k)));
        x[p++]=Math.Tanh((c-open)/tr);
        x[p++]=Position(c,high,low);
        x[p++]=Math.Tanh((open-closes[i-1])/(tr*.1));
        ReadOnlySpan<int> micro=[1,2,4,8,15];
        foreach(int k in micro)
            x[p++]=Math.Tanh((c-(double)minutes[firstMinute+j-k].Close)/(norm*Math.Sqrt(k/5.0)));
        x[p++]=Position(c,(double)minute.High,(double)minute.Low);
        x[p++]=Math.Tanh((c-(double)minute.Open)/tr*2);
        ReadOnlySpan<int> aligned=[3,12,48];
        foreach(int k in aligned)
        {
            int last=Complete(i,k);
            x[p++]=Strength(last,k);
            x[p++]=Math.Tanh((closes[last]-closes[last-k])/(norm*Math.Sqrt(k)));
        }
        double trend=(x[18]+x[20]+x[22])/3;
        x[p++]=trend;
        x[p++]=(Math.Sign(x[18])+Math.Sign(x[20])+Math.Sign(x[22]))/3.0;
        double brief=x[p++]=Ratio(c-closes[i-6],Average(changes,i,6)*6);
        double slow=x[p++]=Ratio(c-closes[i-36],Average(changes,i,36)*36);
        ReadOnlySpan<int> volumes=[3,12,48,144];
        foreach(int k in volumes)
        {
            double v=Average(quantity,i,k);
            x[p++]=v>0?Math.Tanh((c-Average(turnover,i,k)/v)/(tr*Math.Sqrt(k)*.5)):0;
        }
        x[p++]=trend*Math.Abs(brief);
        x[p++]=brief*Math.Abs(trend);
        x[p++]=trend*Math.Abs(trend);
        x[p++]=x[2]*brief*slow;
        ReadOnlySpan<double> background=[
            Change((double)b.Volume,Average(quantity,i-1,20)),
            Change(Average(quantity,i,6),Average(quantity,i-6,36)),
            Change(Average(changes,i,6),Average(changes,i-6,72)),
            Math.Tanh((high-low)/tr-1),Math.Abs(slow),Math.Abs(trend)];
        foreach(double z in background)
        {
            x[p++]=x[0]*z;
            x[p++]=x[2]*z;
            x[p++]=x[11]*z;
            x[p++]=trend*z;
        }
        ReadOnlySpan<double> impulse=[
            Change((double)minute.Volume,Average(minuteVol,j-1,20)),
            Change(Average(minuteVol,j,3),Average(minuteVol,j-3,60))];
        foreach(double z in impulse)
        {
            x[p++]=x[11]*z;
            x[p++]=x[13]*z;
            x[p++]=x[9]*z;
        }
        if(p!=Size)throw new InvalidDataException("量价列数不符");
    }

    internal FlowMeasures Describe(int index,int side,ReadOnlySpan<double> x)
    {
        long Known(int step)=>FirstClose+Complete(index,step)*W;
        double? Multiple(double a,double b)=>b>0?a/b:null;
        return new(Known(3),Known(12),Known(48),side*x[18],side*x[20],side*x[22],
             Multiple((double)bars[index+origin].Volume,Average(quantity,index-1,20)),
             Multiple(Average(quantity,index,6),Average(quantity,index-6,36)),
             side*x[26],side*x[27],Change(Average(changes,index,6),Average(changes,index-6,72)));
    }
}

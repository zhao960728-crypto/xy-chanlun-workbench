namespace MarketSync;

// 同一页的所有复核起点共享前缀和。读取时只允许用该起点及以前的完整收盘。
internal sealed class PulseFeatures
{
    readonly FrameBook book;
    readonly TimeFrame frame;
    readonly int tf,day,start;
    // 前缀求和使用原始十进制，避免视图或复核长度改变浮点累加误差。
    readonly decimal[] ranges,volumes,moves;

    internal PulseFeatures(FrameBook book, TimeFrame frame, int first, int last)
    {
        this.book=book;
        this.frame=frame;
        tf=frame.Period;
        day=1440/tf;
        start=Math.Max(1,first-7*day+1);
        int size=Math.Max(1,last-start+2);
        ranges=new decimal[size];
        volumes=new decimal[size];
        moves=new decimal[size];
        for(int k=start;k<=last;k++)
        {
            int j=k-start+1;
            ref readonly var bar=ref frame.Bars[k];
            decimal prev=frame.Bars[k-1].Close;
            ranges[j]=ranges[j-1]+(Math.Max(bar.High,prev)-Math.Min(bar.Low,prev));
            volumes[j]=volumes[j-1]+bar.Volume;
            moves[j]=moves[j-1]+Math.Abs(bar.Close-prev);
        }
    }

    internal Dictionary<string,double>? Local(int i,PriceGates gates)
    {
        ref readonly var t=ref frame.Indicators[i];
        double atr=t.ATR;
        int at=i-start+1;
        if(t.Count<=7*day || at<7*day || !(atr>0) || !double.IsFinite(atr))return null;
        double Mean(decimal[] a,int n)=>(double)(a[at]-a[at-n])/n;
        double week=Mean(volumes,7*day);
        if(!(week>0))return null;
        static double L(double value)=>Math.Log(Math.Clamp(value,.05,20));
        ref readonly var b=ref frame.Bars[i];
        double p=(double)b.Close,hi=(double)b.High,lo=(double)b.Low;
        double bottom=(double)gates.Low,top=(double)gates.High;
        var x=new Dictionary<string,double>(160,StringComparer.Ordinal)
        {
            ["l_eth"]=book.Id.StartsWith("ETH-",StringComparison.Ordinal)?1:0,
            ["l_atrp"]=Math.Log(atr/p),
            ["l_body"]=Math.Min(4,Math.Abs(p-(double)b.Open)/atr),
            ["l_box"]=L((top-bottom)/atr),
            ["l_eff"]=Math.Abs(p-(double)frame.Bars[i-6].Close)/Math.Max(Mean(moves,6)*6,1e-8),
            ["r_pos"]=(2*p-hi-lo)/Math.Max(hi-lo,atr*.05),
            ["r_rank"]=Math.Clamp((2*p-bottom-top)/Math.Max(top-bottom,atr*.05),-1,1),
            ["r_sweep"]=Math.Tanh((hi+lo-bottom-top)/atr/2)
        };
        foreach(int n in new[]{1,3,6,24,72,day,7*day})x["l_tr"+n]=L(Mean(ranges,n)/atr);
        foreach(int n in new[]{1,6,24,day})x["l_vol"+n]=L(Mean(volumes,n)/week);
        foreach(int n in new[]{6,24})x["l_ab"+n]=L(Mean(moves,n)/atr);
        foreach(int n in new[]{1,3,6,12,24,72})
            x["r_ret"+n]=Math.Tanh((p-(double)frame.Bars[i-n].Close)/atr/Math.Sqrt(n));
        x["r_vol"]=x["r_ret1"]*x["l_vol1"];
        x["r_retrace"]=x["r_pos"]*x["l_tr1"];
        x["r_impact"]=x["r_ret6"]*x["l_vol6"];
        if(tf>1)
        {
            int j=book.Cut(t.ClosedAt)-1;
            foreach(int n in new[]{1,3})
                x["r_micro"+n]=Math.Tanh((p-(double)book.Minutes[j-n].Close)/atr*Math.Sqrt((double)tf/n));
        }
        Calendar(t.ClosedAt,tf,x);
        return x;
    }

    // UTC 日界。美东常见活跃时段只取日历规则，不读取事件结果、事后日历或当天最终量。
    internal static void Calendar(long at,int tf,Dictionary<string,double> x)
    {
        static double Bit(bool v)=>v?1:0;
        var utc=DateTimeOffset.FromUnixTimeMilliseconds(at);
        int minute=utc.Hour*60+utc.Minute, day=((int)utc.DayOfWeek+6)%7;
        bool weekend=day>=5;
        foreach(int k in new[]{1,2,3,4,6,8})
        {
            double z=2*Math.PI*k/1440*minute;
            x["t_cos"+k]=Math.Cos(z);
            x["t_sin"+k]=Math.Sin(z);
            if(k<=2)
            {
                x["t_wCos"+k]=weekend?Math.Cos(z):0;
                x["t_wSin"+k]=weekend?Math.Sin(z):0;
            }
        }
        x["t_weekend"]=Bit(weekend);
        foreach(int d in new[]{0,4,5})x["t_day"+d]=Bit(day==d);
        if(tf<60)for(int q=0;q<3;q++)x["t_quarter"+q]=Bit(utc.Minute/15==q);
        if(tf<15)x["t_at15"]=Bit(minute%15==0);
        if(tf<5)x["t_at5"]=Bit(minute%5==0);
        DateTimeOffset Sunday(int month,int nth,int hour)
        {
            var first=new DateTimeOffset(utc.Year,month,1,hour,0,0,TimeSpan.Zero);
            return first.AddDays((7-(int)first.DayOfWeek)%7+7*(nth-1));
        }
        int east=(minute+1440-(utc>=Sunday(3,2,7) && utc<Sunday(11,1,6)?240:300))%1440;
        foreach(var (a,b) in new[]{(480,510),(510,570),(570,630),(900,960),(960,1020)})
            x["t_east"+a]=Bit(!weekend && east>=a && east<b);
        for(int h=0;h<24;h++)x["a_utc"+h]=Bit(utc.Hour==h);
        if(tf<=15)foreach(int n in new[]{0,15,30,45})
            x["a_core"+n]=Bit(utc.Minute==n && minute>=720 && minute<1020);
        if(tf<=5)foreach(int n in new[]{0,5,10,15,25,30,35,55})x["a_min"+n]=Bit(utc.Minute==n);
    }
}

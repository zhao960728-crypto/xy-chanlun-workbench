using System.Numerics;

namespace MarketSync;

// 用单市场已收完的五分钟线估计未来六根的方向。系数按 UTC 周更新，分数不是概率。
// 在快验条件成立或正式确认当根读取，原笔、原快验和正式确认均不依赖这个模型。
internal sealed class ChanPriceModel(TimeFrame f,bool frozen=false,bool withSplit=false)
{
    internal const int MinGroups=10, MaxGroups=156, Warmup=300, Horizon=6;
    internal const string SplitVersion="chan-split-1.0";
    internal const int HalfWeeks=26, WeekBars=7*288;
    const int N=75;
    const double Penalty=.005;
    const long Day=86_400_000;
    static long Week(long close)=>(close/Day+3)/7;
    internal readonly record struct SplitScore(double Earlier,double Later,double Annual)
    {
        public bool Both=>Earlier>0 && Later>0;
        internal SplitScore Signed(int side)=>new(Earlier*side,Later*side,Annual*side);
    }
    internal readonly record struct Estimate(long Through,int Samples,double Value,SplitScore? Split=null);

    // 缓存本段各周的充分统计量。维护一个滚动和，只在首个用到该周的候选上求解一次。
    readonly Queue<WeekStats> history=new();
    readonly WeekStats total=new();
    readonly double[] coefficients=new double[N];
    readonly double[] features=new double[N];
    readonly SplitFit? halves=withSplit?new():null;
    int begin=-1,start,last=-1,groups;
    bool solved;
    Estimate? estimate;
    double[]? openD,highD,lowD,closeD,volD;

    void EnsureBars()
    {
        if(openD!=null)return;
        var bars=f.Bars;
        int len=bars.Length;
        openD=new double[len];
        highD=new double[len];
        lowD=new double[len];
        closeD=new double[len];
        volD=new double[len];
        for(int i=0;i<len;i++)
        {
            ref readonly var bar=ref bars[i];
            openD[i]=(double)bar.Open;
            highD[i]=(double)bar.High;
            lowD[i]=(double)bar.Low;
            closeD[i]=(double)bar.Close;
            volD[i]=(double)bar.Volume;
        }
    }

    internal Estimate? Read(int index)
    {
        if(f.Period!=5 || index<last || (uint)index>=(uint)f.Bars.Length)
            throw new ArgumentException("仅支持按时间顺序读取五分钟线");
        if(index==last)return estimate;
        EnsureBars();
        last=index;
        int origin=index+1-f.Indicators[index].Count;
        if(begin!=origin)
        {
            begin=start=origin;
            history.Clear();
            total.Clear();
            groups=0;
            solved=false;
        }
        long now=Week(f.Bars[index].Time+f.Width);
        while(Week(f.Bars[start].Time+f.Width)<now)
        {
            long current=Week(f.Bars[start].Time+f.Width);
            int end=start+1;
            while(end<=index && Week(f.Bars[end].Time+f.Width)==current)end++;
            if(end>index)throw new InvalidDataException("周界不完整");
            // end 为新周第一根收盘的索引。最后一个标签的收盘最多是 end-1。
            int lo=Math.Max(begin+Warmup,start-Horizon),hi=end-Horizon;
            WeekStats week;
            if(history.Count==MaxGroups)
            {
                week=history.Dequeue();
                total.Merge(week,-1);
                week.Clear();
            }
            else week=new WeekStats();
            for(int i=lo;i<hi;i++)
            {
                Fill(i,features);
                int target=Math.Sign(f.Bars[i+Horizon].Close-f.Bars[i+1].Open);
                week.Add(features,target);
            }
            total.Merge(week,1);
            history.Enqueue(week);
            groups++;
            start=end;
            solved=false;
        }
        if(groups<MinGroups || total.Count==0 || f.Indicators[index].ATR<=0)return estimate=null;
        if(!solved)
        {
            int window=Math.Min(start-begin,MaxGroups*WeekBars);
            total.Solve(coefficients,Penalty*window);
            halves?.Fit(history);
            solved=true;
        }
        Fill(index,features);
        double value=0;
        for(int j=0;j<N;j++)value+=features[j]*coefficients[j];
        long through=f.Bars[start-1].Time+f.Width;
        if(Week(through)>=now || !double.IsFinite(value))throw new InvalidDataException("训练时界或预测读数异常");
        return estimate=new Estimate(through,total.Count,value,halves?.Score(features));
    }

    // 固定过去 52 个完整标签周。在早、晚两个不重叠的 26 周内各求一次，
    // 不把最初不足整周的样本补进来。只复用训练矩阵，原方向模型保持原时钟。
    sealed class SplitFit
    {
        const int Size=HalfWeeks*WeekBars;
        readonly WeekStats sum=new(),full=new();
        readonly double[] earlier=new double[N],later=new double[N],annual=new double[N];
        bool ready;

        internal void Fit(Queue<WeekStats> history)
        {
            ready=false;
            if(history.Count<2*HalfWeeks)return;
            sum.Clear();
            full.Clear();
            int i=0;
            foreach(var week in history.Skip(history.Count-2*HalfWeeks))
            {
                if(week.Count!=WeekBars)return;
                sum.Merge(week,1);
                if(++i==HalfWeeks)
                {
                    sum.Solve(earlier,Penalty*Size);
                    full.Merge(sum,1);
                    sum.Clear();
                }
            }
            sum.Solve(later,Penalty*Size);
            full.Merge(sum,1);
            full.Solve(annual,Penalty*2*Size);
            ready=true;
        }

        internal SplitScore? Score(double[] x)
        {
            if(!ready)return null;
            double a=0,b=0,y=0;
            for(int j=0;j<N;j++){a+=earlier[j]*x[j];b+=later[j]*x[j];y+=annual[j]*x[j];}
            if(!double.IsFinite(a) || !double.IsFinite(b) || !double.IsFinite(y))
                throw new InvalidDataException("双段分数异常");
            return new(a,b,y);
        }
    }

    // 25 个当时可见的方向变量和 5×10 个交互项。训练和逐根观察使用同一个函数。
    void Fill(int i,Span<double> x)
    {
        ref readonly var t=ref f.Indicators[i];
        double c=closeD![i],h=highD![i],l=lowD![i],o=openD![i],atr=t.ATR;
        static double Norm(double v,double scale)=>Math.Tanh(v/Math.Max(1e-12,scale));
        static double Pos(double close,double high,double low)=>(2*close-high-low)/Math.Max(1e-12,high-low);

        ReadOnlySpan<int> delays=[1,3,6,12,24,48,96,288];
        for(int j=0;j<delays.Length;j++)
        {
            int n=delays[j];
            x[j]=Norm(c-closeD[i-n],atr*Math.Sqrt(n)*1.1);
        }
        x[8]=Norm(c-t.Ema20,Math.Sqrt(20)*atr*.55);
        x[9]=Norm(c-t.Ema50,Math.Sqrt(50)*atr*.55);
        x[10]=Norm(c-t.Ema200,Math.Sqrt(200)*atr*.55);
        x[11]=Norm(f.Macd[i].Histogram,atr*.55);
        x[12]=Norm(t.Rsi14-50,22);
        x[13]=Norm(t.PlusDI-t.MinusDI,20);
        x[14]=Pos(c,h,l);
        x[15]=Norm(c-(h+l)/2,atr);
        x[16]=Norm(c-o,atr);
        x[17]=Norm(o-closeD[i-1],atr*.10);

        double high=h,low=l,weight=0,volume=0,atrTotal=0;
        for(int n=1;n<=288;n++)
        {
            int k=i+1-n;
            double vol=volD![k];
            weight+=closeD[k]*vol;
            volume+=vol;
            atrTotal+=n<=t.Count-14?f.Indicators[k].ATR:0;
            if(n<=96)
            {
                high=Math.Max(high,highD[k]);
                low=Math.Min(low,lowD[k]);
            }
            if(n is 3 or 12 or 48 or 288)
            {
                int p=n switch{3=>18,12=>19,48=>20,_=>21};
                double scale=n switch{3=>1,12=>1.7,48=>3,_=>8};
                // 无量区间没有加权均价。1.0 的旧分母仅供独立复算原冻结结果。
                x[p]=volume>0 || frozen ? Norm(c-weight/Math.Max(1e-12*n,volume),atr*scale) : 0;
            }
            if(n is 6 or 24 or 96)x[n==6?22:n==24?23:24]=Pos(c,high,low);
        }
        Span<double> state=stackalloc double[5];
        state[0]=double.IsFinite(t.RelativeVolume)?Math.Tanh(Math.Log(Math.Max(t.RelativeVolume,.05))):0;
        state[1]=Norm(t.ADX-25,20);
        state[2]=Norm(Math.Log(Math.Max(1e-6,atr/(atrTotal/288))),.6);
        state[3]=Norm((h-l)/atr-1,.8);
        state[4]=Norm(atr/c*1e4-14,12);
        ReadOnlySpan<int> selected=[0,2,4,6,8,10,12,14,15,16];
        int offset=25;
        foreach(double s in state)
            foreach(int j in selected)x[offset++]=s*x[j];
        for(int j=0;j<N;j++)if(!double.IsFinite(x[j]))x[j]=0;
    }

    // 只存对称矩阵下三角。正则项保证 Cholesky 分解正定。
    sealed class WeekStats
    {
        readonly double[] matrix=new double[N*(N+1)/2];
        readonly double[] rhs=new double[N];
        internal int Count {get;private set;}
        internal void Clear(){Array.Clear(matrix);Array.Clear(rhs);Count=0;}
        internal void Add(double[] x,int y)
        {
            int offset=0;
            for(int j=0;j<N;j++)
            {
                double v=x[j];
                rhs[j]+=v*y;
                int k=0;
                if(Vector.IsHardwareAccelerated)
                {
                    var a=new Vector<double>(v);
                    for(;k+Vector<double>.Count<=j+1;k+=Vector<double>.Count)
                    {
                        var sum=new Vector<double>(matrix,offset+k)+a*new Vector<double>(x,k);
                        sum.CopyTo(matrix,offset+k);
                    }
                }
                for(;k<=j;k++)matrix[offset+k]+=v*x[k];
                offset+=j+1;
            }
            Count++;
        }
        internal void Merge(WeekStats other,int sign)
        {
            for(int i=0;i<matrix.Length;i++)matrix[i]+=sign*other.matrix[i];
            for(int i=0;i<N;i++)rhs[i]+=sign*other.rhs[i];
            Count+=sign*other.Count;
        }
        internal void Solve(double[] result,double penalty)
        {
            double[] l=(double[])matrix.Clone();
            static int Row(int i)=>i*(i+1)/2;
            for(int i=0;i<N;i++)
            {
                int a=Row(i);
                for(int j=0;j<=i;j++)
                {
                    int b=Row(j);
                    double value=l[a+j];
                    for(int k=0;k<j;k++)value-=l[a+k]*l[b+k];
                    l[a+j]=i==j?Math.Sqrt(value+penalty):value/l[b+j];
                }
                double z=rhs[i];
                for(int j=0;j<i;j++)z-=l[a+j]*result[j];
                result[i]=z/l[a+i];
            }
            for(int i=N-1;i>=0;i--)
            {
                double z=result[i];
                for(int j=i+1;j<N;j++)z-=l[Row(j)+i]*result[j];
                result[i]=z/l[Row(i)+i];
            }
        }
    }
}

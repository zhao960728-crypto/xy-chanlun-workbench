using System.Numerics;

namespace MarketSync;

// D2。按同币连续普通时钟拟合方向。升降方向对称，无截距。
// 每个季度只纳入两年内且已满 240 分钟、再隔一天的记录。
internal sealed class ChanFlowFit(ChanFlowFeatures data,bool directionOnly=false)
{
    internal const long Guard=86_400_000L+48*ChanFlowFeatures.W;
    internal const int MinRows=60*288;
    const int P=ChanFlowFeatures.Size;
    const double Penalty=.02;
    readonly double[] gram=new double[P*P],rhs=new double[P],weights=new double[P];
    readonly Queue<Block> blocks=new();
    int first,until;
    internal long Quarter {get;private set;}
    internal long WindowStart {get;private set;}
    internal long? FirstRow=>Rows==0?null:data.FirstClose+first*ChanFlowFeatures.W;
    internal long? LastRow=>Rows==0?null:data.FirstClose+(until-1)*ChanFlowFeatures.W;
    internal long? Through=>Rows<MinRows?null:LastRow;
    internal int Rows=>until-first;
    internal double? Boundary {get;private set;}

    sealed record Block(int Start,int Stop,double[] Features);

    internal static long QuarterOf(long time)
    {
        var d=DateTimeOffset.FromUnixTimeMilliseconds(time);
        return new DateTimeOffset(d.Year,1+(d.Month-1)/3*3,1,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();
    }

    void Update(ReadOnlySpan<double> x,int i,int sign)
    {
        int y=data.Label(i)*sign;
        for(int r=0;r<P;r++)
        {
            double val=x[r]*sign;
            rhs[r]+=x[r]*y;
            int row=r*P,limit=r+1,j=0;
            if(Vector.IsHardwareAccelerated)
            {
                var v=new Vector<double>(val);
                for(;j+Vector<double>.Count<=limit;j+=Vector<double>.Count)
                {
                    var sum=new Vector<double>(gram,row+j)+v*new Vector<double>(x[j..]);
                    sum.CopyTo(gram,row+j);
                }
            }
            for(;j<limit;j++)gram[row+j]+=val*x[j];
        }
    }

    // 带正则的对称正定矩阵，按下三角分解。逐季更新内积，不保存历史结局。
    void Solve()
    {
        var a=gram.ToArray();
        for(int i=0;i<P;i++)
        {
            int row=i*P;
            a[row+i]+=Penalty*Rows;
            double v=rhs[i];
            for(int j=0;j<=i;j++)
            {
                double entry=a[row+j];
                for(int k=0;k<j;k++)entry-=a[row+k]*a[j*P+k];
                if(i==j)
                {
                    if(!(entry>0) || !double.IsFinite(entry))throw new InvalidDataException("量价拟合异常");
                    a[row+i]=Math.Sqrt(entry);
                }
                else
                {
                    a[row+j]=entry/a[j*P+j];
                    v-=a[row+j]*weights[j];
                }
            }
            weights[i]=v/a[row+i];
        }
        for(int i=P-1;i>=0;i--)
        {
            double v=weights[i];
            for(int j=i+1;j<P;j++)v-=a[j*P+i]*weights[j];
            weights[i]=v/a[i*P+i];
        }
    }

    internal static double Quantile(ReadOnlySpan<double> ordered,double fraction)
    {
        if(ordered.IsEmpty || fraction<0 || fraction>1)throw new ArgumentOutOfRangeException(nameof(fraction));
        double pos=(ordered.Length-1)*fraction;
        int i=(int)pos;
        double low=ordered[i];
        return i==ordered.Length-1?low:low+(pos-i)*(ordered[i+1]-low);
    }

    double Dot(ReadOnlySpan<double> x)
    {
        double value=0;
        for(int j=0;j<P;j++)value+=x[j]*weights[j];
        return value;
    }

    internal double? Score(ReadOnlySpan<double> x,int side)=>
        Through==null || (!directionOnly && Boundary==null)?null:Math.Round(Dot(x)*side,10);

    // 临收只看方向。滑出训练窗时按原收盘重建同一行，无需保留两年样本以计算分位数。
    void RollDirection(int a,int b)
    {
        Span<double> x=stackalloc double[P];
        for(;first<a;first++)
        {
            data.Fill(first,x);
            Update(x,first,-1);
        }
        for(;until<b;until++)
        {
            data.Fill(until,x);
            Update(x,until,1);
        }
    }

    void RollDistribution(int a,int b)
    {
        while(first<a)
        {
            var block=blocks.Peek();
            int last=Math.Min(block.Stop,a);
            for(;first<last;first++)Update(block.Features.AsSpan((first-block.Start)*P,P),first,-1);
            if(first==block.Stop)blocks.Dequeue();
        }
        while(until<b)
        {
            int start=until,stop=Math.Min(until+4096,b);
            var x=new double[(stop-start)*P];
            for(;until<stop;until++)
            {
                var row=x.AsSpan((until-start)*P,P);
                data.Fill(until,row);
                Update(row,until,1);
            }
            blocks.Enqueue(new(start,stop,x));
        }
    }

    internal void Advance(long at)
    {
        long quarter=QuarterOf(at);
        if(quarter==Quarter)return;
        if(quarter<Quarter)throw new InvalidDataException("量价时钟逆行");
        Quarter=quarter;
        WindowStart=DateTimeOffset.FromUnixTimeMilliseconds(quarter).AddYears(-2).ToUnixTimeMilliseconds();
        int a=Math.Max(ChanFlowFeatures.Warm,data.Before(WindowStart));
        int b=Math.Max(a,data.Before(quarter-Guard));
        if(b>data.Length || b>ChanFlowFeatures.Warm && b+6>data.Length)
            throw new InvalidDataException("量价标签缺少终点");
        if(until<=a)
        {
            blocks.Clear();
            Array.Clear(gram);Array.Clear(rhs);
            first=until=a;
        }
        if(directionOnly)RollDirection(a,b);
        else RollDistribution(a,b);
        Boundary=null;
        if(Rows<MinRows)return;
        if(Through+Guard>=Quarter)throw new InvalidDataException("量价训练突破季度隔离");
        Solve();
        if(directionOnly)return;
        var values=new double[Rows];
        int n=0;
        foreach(var chunk in blocks)
            for(int i=Math.Max(chunk.Start,first);i<chunk.Stop;i++)
                values[n++]=Math.Abs(Dot(chunk.Features.AsSpan((i-chunk.Start)*P,P)));
        if(n!=Rows)throw new InvalidDataException("量价训练样本不一致");
        Array.Sort(values);
        Boundary=Math.Round(Quantile(values,1.0/3),10);
    }
}

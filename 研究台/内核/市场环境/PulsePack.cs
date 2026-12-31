using System.IO.Compression;
using System.Text.Json;

namespace MarketSync;

// 只读的逐步校准参数。没有在线训练，不随用户正在查看的历史区间重估。
internal sealed record PulseCoefficients(string[] Keys,double[] Center,double[] Scale,
    double[][] Beta,double[] Intercept)
{
    internal bool Valid()
    {
        int n=Keys.Length;
        return n>0 && Center.Length==n && Scale.Length==n && Beta.Length==n &&
            Intercept.Length==24 && Scale.All(v=>v>0 && double.IsFinite(v)) &&
            Center.All(double.IsFinite) && Intercept.All(double.IsFinite) &&
            Beta.All(row=>row.Length==24 && row.All(double.IsFinite));
    }

    internal void Linear(Dictionary<string,double> fields,Span<double> values)
    {
        Intercept.AsSpan(0,values.Length).CopyTo(values);
        for(int j=0;j<Keys.Length;j++)
        {
            if(!fields.TryGetValue(Keys[j],out double f) || !double.IsFinite(f))
                throw new InvalidDataException("校准输入不足");
            double w=Math.Clamp((f-Center[j])/Scale[j],-5,5);
            for(int k=0;k<values.Length;k++)values[k]+=w*Beta[j][k];
        }
    }
}

internal sealed record PulseVariant(string Tag,PulseCoefficients Scale,PulseCoefficients? Bias,
    double[][] Shape,double[] Inner,double[] Outer)
{
    internal PulseEstimate? Estimate(Dictionary<string,double> x,int h,double[] gain,
        double p,double atr,PriceGates gates)
    {
        Span<double> scale=stackalloc double[h],shift=stackalloc double[h];
        Scale.Linear(x,scale);
        shift.Clear();
        Bias?.Linear(x,shift);
        var bands=new PriceBand[h];
        for(int k=0;k<h;k++)
        {
            double vol=scale[k]=Math.Exp(Math.Clamp(scale[k],-1.5,1.5));
            double width=Outer[k]*vol,inner=Inner[k]*vol;
            double mid=shift[k]=width*Math.Clamp(shift[k]*gain[k],-.3,.3);
            double Price(double d)=>p+atr*d;
            if(!(Price(mid-width)>0) || !double.IsFinite(Price(mid+width)))return null;
            bands[k]=new(k+1,Price(mid-width),Price(mid-inner),Price(mid),Price(mid+inner),Price(mid+width));
        }
        // 一条轨迹和它的镜像共享来源，权重分母是 2N，独立参考窗口仍为 N。
        double low=((double)gates.Low-p)/atr,high=((double)gates.High-p)/atr;
        int up=0,down=0;
        foreach(var row in Shape)
        {
            bool hit=false,mirror=false;
            for(int k=0;k<h;k++)
            {
                double d=row[k]*scale[k],m=shift[k];
                if(!hit)
                {
                    if(m+d>high){up++;hit=true;}
                    else if(m+d<low){down++;hit=true;}
                }
                if(!mirror)
                {
                    if(m-d>high){up++;mirror=true;}
                    else if(m-d<low){down++;mirror=true;}
                }
                if(hit && mirror)break;
            }
        }
        return new(Tag,bands,up,down,Shape.Length*2);
    }
}

internal sealed record PulsePack(string Version,int Tf,long TrainStart,long TrainedThrough,long Active,
    int Examples,long[] Reference,double[] Gains,PulseVariant[] Variants)
{
    internal const long Effective=1788220800000L; // 2026-09-01 00:00 UTC
    internal const string Edition="pulse-1.0";
    static readonly Dictionary<int,Lazy<PulsePack>> Packs=new[]{1,5,15,30,60}
        .ToDictionary(tf=>tf,tf=>new Lazy<PulsePack>(()=>Read(tf)));
    internal static PulsePack? For(int period)=>Packs.GetValueOrDefault(period)?.Value;

    static PulsePack Read(int period)
    {
        using var input=typeof(PulsePack).Assembly.GetManifestResourceStream($"pulse/{period}.json.gz")
            ??throw new InvalidDataException("缺少校准参数");
        using var zip=new GZipStream(input,CompressionMode.Decompress);
        var model=JsonSerializer.Deserialize<PulsePack>(zip,new JsonSerializerOptions(JsonSerializerDefaults.Web))
            ??throw new InvalidDataException("校准参数为空");
        if(model.Version!=Edition || model.Tf!=period || model.Active!=Effective ||
            model.TrainStart>=model.TrainedThrough || model.TrainedThrough>=model.Active ||
            model.Examples<1 || model.Reference.Length<1 ||
            model.Reference.Any(v=>v<model.TrainStart || v+24*FrameBook.Width(period)>model.TrainedThrough) ||
            model.Gains.Length!=24 || model.Gains.Any(v=>!double.IsFinite(v) || v<0 || v>.55) ||
            !model.Variants.Select(v=>v.Tag).SequenceEqual(new[]{"local","slow","market"}) ||
            model.Variants.Any(v=>!v.Scale.Valid() || (v.Bias!=null)!= (period<=15) || v.Bias?.Valid()==false ||
                v.Inner.Length!=24 || v.Outer.Length!=24 ||
                v.Inner.Where((a,k)=>!(a>0 && v.Outer[k]>a && double.IsFinite(v.Outer[k]))).Any() ||
                v.Shape.Length!=model.Reference.Length || v.Shape.Any(row=>row.Length!=24 || !row.All(double.IsFinite))))
            throw new InvalidDataException("校准版次、训练时点或参考轨迹异常");
        return model;
    }
}

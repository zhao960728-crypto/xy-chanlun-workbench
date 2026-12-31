using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.Json;

namespace MarketSync;

internal sealed record PulseQuarter(long Closed, double[] Prices, double Major, double Other);
internal sealed record PulseBreadth(long Closed, double[] Changes, int Up, int Down,
    double MajorVolume, double OtherVolume, double Movement);

// 六币快照需要六个已确认收盘。按整行保存，缺任何一个都不把上一档价格带过来。
internal sealed class PulseMarket
{
    internal const long Width=15*Candle.Minute;
    internal static readonly string[] Symbols=MarketEnvironment.Coins[..6];
    static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
    static readonly Lazy<PulseQuarter[]> Seed=new(ReadSeed);
    readonly Dictionary<long,PulseQuarter> extra;
    internal readonly PulseQuarter[] Tail;
    internal readonly string? Warning;
    internal static long SeedEnd=>Seed.Value[^1].Closed;
    internal static string FileOf(MarketArchive archive)=>Path.Combine(archive.Workspace,"market-six15-v1.json");

    static PulseQuarter[] ReadSeed()
    {
        using var input=typeof(PulseMarket).Assembly.GetManifestResourceStream("pulse/okx-six15m.csv.gz")
            ??throw new InvalidDataException("缺少 15 分钟现货底本");
        using var stream=new GZipStream(input,CompressionMode.Decompress);
        using var text=new StreamReader(stream,Encoding.ASCII);
        if(text.ReadLine()!="closedUTCms,"+string.Join(',',Symbols)+",majorUSDT,otherUSDT")
            throw new InvalidDataException("15 分钟现货列名异常");
        var rows=new List<PulseQuarter>();
        while(text.ReadLine() is {} line)
        {
            var fields=line.Split(',');
            if(fields.Length!=9)throw new InvalidDataException("15 分钟现货行不完整");
            double Num(int i)=>double.Parse(fields[i],NumberStyles.Float,CultureInfo.InvariantCulture);
            var row=new PulseQuarter(long.Parse(fields[0],CultureInfo.InvariantCulture),
                [Num(1),Num(2),Num(3),Num(4),Num(5),Num(6)],Num(7),Num(8));
            Check(row);
            if(rows.Count>0 && row.Closed-rows[^1].Closed!=Width)throw new InvalidDataException("现货底本缺档");
            rows.Add(row);
        }
        if(rows.Count<673)throw new InvalidDataException("现货底本不足七天");
        return rows.ToArray();
    }

    static void Check(PulseQuarter? row)
    {
        static bool Bad(double v)=>!double.IsFinite(v) || v<=0 || v>1e15;
        if(row==null || row.Closed<=0 || row.Closed%Width!=0 || row.Prices?.Length!=6 ||
           row.Prices.Any(Bad) || Bad(row.Major) || Bad(row.Other))
            throw new InvalidDataException("六币现货时钟、价格或成交额无效");
    }
    internal PulseMarket(PulseQuarter[] tail,string? warning=null)
    {
        extra=new(tail.Length);
        foreach(var p in tail)
        {
            Check(p);
            if(p.Closed<=SeedEnd || !extra.TryAdd(p.Closed,p))
                throw new InvalidDataException("六币缓存时间重复");
        }
        Tail=tail;
        Warning=warning;
    }

    internal static PulseMarket Load(MarketArchive archive,bool strict)
    {
        try
        {
            string path=FileOf(archive);
            if(!File.Exists(path))return new([]);
            using var input=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete);
            if(input.Length>32*1024*1024)throw new InvalidDataException("六币缓存超过上限");
            return new(JsonSerializer.Deserialize<PulseQuarter[]>(input,Json)??throw new InvalidDataException("六币缓存为空"));
        }
        catch(Exception e) when(!strict && MarketEnvironment.IsDataError(e))
        {
            return new([],"六币缓存无法读取，仅用内置记录");
        }
    }

    internal void Save(MarketArchive archive)
    {
        Directory.CreateDirectory(archive.Workspace);
        string path=FileOf(archive),tmp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            using(var file=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                JsonSerializer.Serialize(file,Tail,Json);
                if(file.Length>32*1024*1024)throw new InvalidDataException("六币缓存超过上限");
                file.Flush(true);
            }
            File.Move(tmp,path,true);
        }
        finally{if(File.Exists(tmp))File.Delete(tmp);}
    }

    internal PulseQuarter? At(long t)
    {
        var a=Seed.Value;
        if(t<a[0].Closed || t%Width!=0)return null;
        if(t>SeedEnd)return extra.GetValueOrDefault(t);
        return a[(int)((t-a[0].Closed)/Width)];
    }

    internal PulseBreadth? Read(long at,Dictionary<string,double> x)
    {
        long until=at/Width*Width;
        var now=At(until);
        if(now==null)return null;
        double week=0,major=0,other=0;
        double[] changes=new double[6];
        var prev=now;
        double hourMajor=0,hourOther=0,hourMove=0,first=0,hour=0,session=0,day=0;
        for(int k=1;k<=672;k++)
        {
            var past=At(until-k*Width);
            if(past==null)return null;
            double v=0;
            for(int j=0;j<6;j++)
            {
                v+=Math.Abs(Math.Log(prev.Prices[j]/past.Prices[j]));
                if(k==4)changes[j]=now.Prices[j]/past.Prices[j]-1;
            }
            week+=v/6;
            major+=prev.Major;
            other+=prev.Other;
            if(k==1)first=week;
            if(k==4){hour=week/4;hourMajor=major/4;hourOther=other/4;}
            if(k==16)session=week/16;
            if(k==96)
            {
                day=week/96;
                x["q_pair96"]=major/96;
                x["q_rest96"]=other/96;
            }
            prev=past;
        }
        week/=672;
        major/=672;
        other/=672;
        if(!(week>0 && major>0 && other>0))return null;
        static double L(double ratio)=>Math.Log(Math.Clamp(ratio,.05,20));
        var old=At(until-Width)!;
        var delta=Enumerable.Range(0,6).Select(j=>Math.Log(now.Prices[j]/old.Prices[j])).ToArray();
        double avg=delta.Average();
        x["s_week"]=Math.Log(week);
        x["s_mean1"]=L(first/week);
        x["s_mean4"]=L(hour/week);
        x["s_mean16"]=L(session/week);
        x["s_mean96"]=L(day/week);
        x["s_disp1"]=L(Math.Sqrt(delta.Average(v=>(v-avg)*(v-avg)))/week);
        x["s_agree1"]=Math.Abs(delta.Skip(2).Average(v=>(double)Math.Sign(v)));
        x["q_pair1"]=L(now.Major/major);
        x["q_pair4"]=L(hourMajor/major);
        x["q_pair96"]=L(x["q_pair96"]/major);
        x["q_rest1"]=L(now.Other/other);
        x["q_rest4"]=L(hourOther/other);
        x["q_rest96"]=L(x["q_rest96"]/other);
        hourMove=hour/week;
        return new(until,changes,changes.Count(v=>v>0),changes.Count(v=>v<0),
                   hourMajor/major,hourOther/other,hourMove);
    }
}

internal sealed partial class MarketEnvironment
{
    readonly Lazy<PulseMarket> pulse;
    internal PulseMarket Quarters=>pulse.Value;

    // 十币现货只需当时已收完的 43 档。先算跨币平均绝对变化，再按最近七天的典型波幅归一。
    internal bool FourHourInputs(long at,int coin,Dictionary<string,double> x)
    {
        long t=CloseAt(at);
        double[] prices=new double[10],previous=new double[10],delta=new double[10];
        for(int j=0;j<10;j++)
        {
            if(!spot[Coins[j]].TryGetValue(t,out decimal v))return false;
            prices[j]=previous[j]=(double)v;
        }
        double sum=0;
        for(int k=1;k<=42;k++)
        {
            for(int j=0;j<10;j++)
            {
                if(!spot[Coins[j]].TryGetValue(t-k*Width,out decimal v))return false;
                sum+=Math.Abs(Math.Log(previous[j]/(double)v))/10;
                previous[j]=(double)v;
                if(k is 1 or 6 or 42)delta[j]=Math.Log(prices[j]/(double)v);
            }
            if(k is not (1 or 6 or 42))continue;
            double pair=(delta[0]+delta[1])/2,alts=delta.Skip(2).Average();
            double breadth=delta.Skip(2).Average(v=>(double)Math.Sign(v));
            x["d_pair"+k]=pair;
            x["d_alts"+k]=alts;
            x["d_breadth"+k]=breadth;
            x["d_diff"+k]=delta[coin]-delta[1-coin];
            x["d_gap"+k]=pair-alts;
            if(k==1)
            {
                x["w_mean1"]=sum;
                double mean=delta.Average();
                x["w_disp1"]=Math.Sqrt(delta.Average(y=>(y-mean)*(y-mean)));
            }
            if(k==6)
            {
                x["w_agree6"]=Math.Abs(breadth);
                x["w_mag6"]=delta.Average(Math.Abs);
                x["w_mean6"]=sum/6;
            }
        }
        double week=sum/42;
        if(!(week>0))return false;
        x["w_week"]=Math.Log(week);
        foreach(var key in new[]{"w_mean1","w_disp1","w_mean6","w_mag6"})
            x[key]=Math.Log(Math.Clamp(x[key]/(key=="w_mag6"?week*Math.Sqrt(6):week),.05,20));
        foreach(int k in new[]{1,6,42})
            foreach(var key in new[]{"d_pair","d_alts","d_diff","d_gap"})
                x[key+k]=Math.Tanh(x[key+k]/(week*Math.Sqrt(k)));
        return true;
    }
}

using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.Json;

namespace MarketSync;

internal sealed record MarketPoint(string Symbol,long Closed,decimal Value);
internal sealed record EnvironmentTail(MarketPoint[] Spot,MarketPoint[] Interest,OutsideReading[] Outside)
{
    internal static readonly EnvironmentTail Empty=new([],[],[]);
    internal static string PathOf(MarketArchive archive)=>Path.Combine(archive.Workspace,"market-environment-v1.json");
    static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);

    internal static EnvironmentTail Load(MarketArchive archive)
    {
        string file=PathOf(archive);
        if (!File.Exists(file))return Empty;
        using var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete);
        if(stream.Length>32*1024*1024)throw new InvalidDataException("市场环境缓存过大");
        var data=JsonSerializer.Deserialize<EnvironmentTail>(stream,Json);
        if(data?.Spot==null || data.Interest==null || data.Outside==null ||
            data.Spot.Any(v=>v==null) || data.Interest.Any(v=>v==null) || data.Outside.Any(v=>v==null))
            throw new InvalidDataException("市场环境数据格式异常");
        return data;
    }

    internal void Save(MarketArchive archive)
    {
        Directory.CreateDirectory(archive.Workspace);
        string file=PathOf(archive),tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                JsonSerializer.Serialize(f,this,Json);
                f.Flush(true);
            }
            File.Move(tmp,file,true);
        }
        finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
}

internal sealed partial class MarketEnvironment
{
    static readonly CultureInfo Inv=CultureInfo.InvariantCulture;
    static MarketPoint[] Seed(string name,string[] keys)
    {
        using var f=typeof(MarketEnvironment).Assembly.GetManifestResourceStream(name) ??
            throw new InvalidDataException("缺少市场环境底本");
        using var text=new StreamReader(f,Encoding.ASCII);
        if(text.ReadLine()!="closedUTCms,"+string.Join(',',keys))throw new InvalidDataException("环境列名异常");
        var points=new List<MarketPoint>();
        long prev=0;
        while(text.ReadLine() is {} line)
        {
            var parts=line.Split(',');
            long t=long.Parse(parts[0],Inv);
            if(parts.Length!=keys.Length+1 || t<=prev)throw new InvalidDataException("环境时间顺序异常");
            prev=t;
            for(int k=0;k<keys.Length;k++)
                if(parts[k+1]!="")points.Add(new(keys[k],t,decimal.Parse(parts[k+1],NumberStyles.Float,Inv)));
        }
        return points.ToArray();
    }

    internal static MarketEnvironment Load(MarketArchive archive,bool strict=false)
    {
        try{return new(archive,EnvironmentTail.Load(archive));}
        catch(Exception e) when(!strict && IsDataError(e))
        {return new(archive,EnvironmentTail.Empty,"市场环境增量无法核对，已保留只读底本");}
    }

    internal static bool IsDataError(Exception e)=>e is IOException or UnauthorizedAccessException or
        JsonException or FormatException or OverflowException or InvalidDataException or ArgumentException;

    internal MarketEnvironment(MarketArchive archive,EnvironmentTail extra,string? warning=null)
    {
        Tail=extra;
        pulse=new(()=>PulseMarket.Load(archive,strict:false));
        foreach(string k in Coins)spot[k]=new();
        foreach(string k in Core)interest[k]=new();
        void Read(Dictionary<string,SortedDictionary<long,decimal>> series, IEnumerable<MarketPoint> values)
        {
            foreach(var x in values)
            {
                if(!series.TryGetValue(x.Symbol,out var row) || x.Closed%Width!=0 || x.Closed<=0 ||
                    x.Value is <=0 or >1000000000000000m || !row.TryAdd(x.Closed,x.Value))
                    throw new InvalidDataException("环境数据无效或重复");
            }
        }
        Read(spot,SeedPrices.Value);
        Read(interest,SeedInterest.Value);
        Read(spot,extra.Spot);
        Read(interest,extra.Interest);
        foreach(var s in extra.Outside)
            if(!OutsideKeys.Contains(s.Key)||s.Seen<=0||s.Seen%Candle.Minute!=0||s.Date%Day!=0||
               s.PriorDate%Day!=0||s.PriorDate<=0||s.PriorDate>=s.Date||s.Date>s.Seen||
               s.Release>s.Seen||s.Release<s.Date||!ValidValue(s.Key,s.Value)||!ValidValue(s.Key,s.Prior))
                throw new InvalidDataException("外部市场时间或取值异常");
        observations=extra.Outside;
        foreach(long t in spot.Values.SelectMany(a=>a.Keys).Distinct())breadth[t]=Compute(t);
        var notes=new List<string>();
        if(warning!=null)notes.Add(warning);
        foreach(string k in Core)
        {
            try { funding[k]=Charges(archive,k); }
            catch(Exception e) when(IsDataError(e))
            {funding[k]=[];notes.Add(k+" 实际费率附表无法核对");}
        }
        issue=notes.Count==0?null:string.Join("，",notes);
    }
    internal static bool ValidValue(string key, decimal v)=>key switch
    {
        "VIX" => v>0 && v<1000,
        "US10Y" => v is >-10 and <100,
        "BROAD" => v>0 && v<10000,
        "FNG" => v is >=0 and <=100 && decimal.Truncate(v)==v,
        _=>false
    };

    internal long Last(string key,bool oi)=>(oi?interest:spot)[key].Keys.Last();

    // 仅读取实际费率。不能把回测在缺失期使用的费率假设当成可见的市场指标。
    static FundingReading[] Charges(MarketArchive archive,string symbol)
    {
        var book=new SortedDictionary<long,decimal>();
        if(archive.Venue!="OKX")return [];
        var path=Path.Combine(archive.Root,"行情附表","OKX",symbol+".xyq");
        if(File.Exists(path))
        {
            using var input=ZipFile.OpenRead(path);
            var item=input.GetEntry("funding.csv");
            if(item==null || item.Length>5_000_000)throw new InvalidDataException("结算附表缺失");
            using var text=new StreamReader(item.Open(),Encoding.ASCII);
            if(text.ReadLine()!="actual_time_utc_ms,rate,source,booked_utc_ms")
                throw new InvalidDataException("资金费表头异常");
            while(text.ReadLine() is string line)
            {
                var a=line.Split(',');
                if(a.Length!=4)throw new InvalidDataException("资金费字段异常");
                long booked=long.Parse(a[3],Inv),actual=long.Parse(a[0],Inv);
                var v=decimal.Parse(a[1],NumberStyles.Float,Inv);
                if(actual<=0 || booked!=(actual+Candle.Minute-1)/Candle.Minute*Candle.Minute ||
                    Math.Abs(v)>=.05m || !book.TryAdd(booked,v))
                    throw new InvalidDataException("资金费率时点无效");
            }
        }
        foreach(var row in new SettlementTail(archive,symbol).Funding())
            if(!book.TryAdd(row.At,row.Rate))throw new InvalidDataException("资金费时点重复");
        return book.Select(x=>new FundingReading(symbol,x.Key,x.Value)).ToArray();
    }
}

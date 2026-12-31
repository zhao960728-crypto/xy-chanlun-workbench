using System.Globalization;
using System.Text;
using System.Text.Json;
using MarketSync;

// 每分钟只在五个有固定 UTC 余数的桶中各推进一次。两端不足五根的桶不输出。
internal static class MinuteBuckets
{
    const long Minute=60_000L;
    const long W=Minute*5;
    static readonly string[] Headers=[
        "open_ms,open,high,low,close,base_volume",
        "open_time_utc_ms,open,high,low,close,volume_base,volume_quote"
    ];

    internal static void Export(string[] args)
    {
        if(args.Length!=5 || args[2] is not ("BTC" or "ETH"))
            throw new ArgumentException("minute-buckets 输入清单.json BTC|ETH 输出根目录 UTC截止毫秒");
        string[] files=JsonSerializer.Deserialize<string[]>(File.ReadAllBytes(args[1]))!;
        string root=Path.GetFullPath(args[3]);
        long end=long.Parse(args[4]);
        if(files.Length==0 || end%W!=0)throw new ArgumentException("清单为空或截止不在整五分");
        var buckets=new PriceBar[5];
        var count=new int[5];
        var writers=new StreamWriter?[5];
        long next=0, first=0;
        try
        {
            for(int a=0;a<5;a++)
            {
                string dir=Path.Combine(root,a.ToString(CultureInfo.InvariantCulture));
                Directory.CreateDirectory(dir);
                var output=new FileStream(Path.Combine(dir,args[2]+"_bars.csv"),FileMode.CreateNew,FileAccess.Write);
                writers[a]=new StreamWriter(output,new UTF8Encoding(false),262144){NewLine="\n"};
                writers[a]!.WriteLine(Headers[0]);
            }
            foreach(var path in files)
            {
                using var input=new StreamReader(path);
                int header=Array.IndexOf(Headers,input.ReadLine());
                if(header<0)throw new InvalidDataException("未知行情文件 "+Path.GetFileName(path));
                while(next<end && input.ReadLine() is {} line)
                {
                    var cols=line.Split(',');
                    long at=long.Parse(cols[0]);
                    if(first==0){ first=next=at; if(first%W!=0)throw new InvalidDataException("起点不符"); }
                    if(cols.Length!=6+header || at!=next)
                        throw new InvalidDataException($"分钟底稿在 {next} 不连续");
                    decimal Read(int i)=>decimal.Parse(cols[i],NumberStyles.Float,CultureInfo.InvariantCulture);
                    var b=new PriceBar(at,Read(1),Read(2),Read(3),Read(4),Read(5));
                    if(b.Low<=0 || b.Low>Math.Min(b.Open,b.Close) || b.High<Math.Max(b.Open,b.Close) || b.Volume<0)
                        throw new InvalidDataException("分钟价量不符");
                    next+=Minute;
                    for(int a=0;a<5;a++)
                    {
                        if(at<first+a*Minute)break;
                        var m=buckets[a]=(at-a*Minute)%W==0 ? b : buckets[a].Extend(b);
                        if(next==m.Time+W)
                        {
                            if((m.Time-a*Minute)%W!=0 || m.Time!=first+a*Minute+count[a]*W)
                                throw new InvalidDataException("五分桶错位");
                            writers[a]!.WriteLine($"{m.Time},{m.Open},{m.High},{m.Low},{m.Close},{m.Volume}");
                            count[a]++;
                        }
                    }
                }
                if(next==end)break;
            }
            if(next!=end || count[0]*W!=end-first || count.Skip(1).Any(v=>v!=count[0]-1))
                throw new InvalidDataException("分钟错位或不完整");
        }
        finally
        {
            foreach(var writer in writers)writer?.Dispose();
        }
        Console.WriteLine(JsonSerializer.Serialize(new {coin=args[2],first,end,minutes=(end-first)/Minute,count}));
    }
}

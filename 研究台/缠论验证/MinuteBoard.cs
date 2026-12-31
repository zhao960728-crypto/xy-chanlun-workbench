using MarketSync;
using System.Globalization;
using System.Text.Json;

// 从原始分钟另走一次桌面 FrameBook。不会把 Python 构造的候选或试算结果传给内核。
internal static class MinuteBoard
{
    const long M=60_000;
    internal static void Run(string[] args)
    {
        if(args.Length!=6 || args[2] is not ("BTC" or "ETH"))
            throw new ArgumentException("minute-board 输入清单.json BTC|ETH 起始毫秒 截止毫秒 目标.json");
        var files=JsonSerializer.Deserialize<string[]>(File.ReadAllBytes(args[1]))!;
        var begin=long.Parse(args[3]);
        var end=long.Parse(args[4]);
        if(end<=begin || begin%(5*M)!=0 || end%M!=0 || files.Length==0)
            throw new ArgumentException("输入时钟无效");
        var bars=ReadMinutes(files,begin,end);
        Export(args,begin,end,bars);
    }

    internal static PriceBar[] ReadMinutes(string[] files,long begin,long end)
    {
        var bars=new PriceBar[checked((int)((end-begin)/M))];
        int i=0;
        foreach(var path in files)
        {
            using var f=new StreamReader(path);
            var header=f.ReadLine();
            if(header is not ("open_ms,open,high,low,close,base_volume" or "open_time_utc_ms,open,high,low,close,volume_base,volume_quote"))
                throw new InvalidDataException("缺少分钟栏位");
            while(i<bars.Length && f.ReadLine() is {} line)
            {
                var cols=line.Split(',');
                var t=long.Parse(cols[0]);
                if(t!=begin+i*M)throw new InvalidDataException("分钟输入不连续");
                decimal Value(int n)=>decimal.Parse(cols[n],NumberStyles.Float,CultureInfo.InvariantCulture);
                bars[i++]=new(t,Value(1),Value(2),Value(3),Value(4),Value(5));
            }
            if(i==bars.Length)break;
        }
        if(i!=bars.Length)throw new InvalidDataException("历史尾部不完整");
        return bars;
    }

    static void Export(string[] args,long begin,long end,PriceBar[] bars)
    {
        int i=bars.Length;
        var series=new FrameBook(args[2]+"-USDT-SWAP",bars);
        var frame=series.Frame(5);
        var full=ChanPriceView.Read(frame,begin,end)!;
        var wait=ChanTiming.Read(frame,begin,end)!;
        var minute=ChanMinuteTiming.Read(series,begin,end,full,wait)!;
        var edge=ChanMinuteTiming.ReadEdge(series,begin,end);
        var origin=full.Notices.Where(r=>r.Quick).Select(r=>new {r.Key,r.Id,r.Follow,r.At,r.Version,r.Price,r.Extreme,Plan="quick"})
            .Concat(wait.Notices.Select(r=>new {r.Key,r.Id,r.Follow,r.At,r.Version,r.Price,r.Extreme,r.Plan})).ToArray();
        using var target=new FileStream(args[5],FileMode.CreateNew,FileAccess.Write);
        JsonSerializer.Serialize(target,new {begin,end,count=i,origin,minute,edge},new JsonSerializerOptions(JsonSerializerDefaults.Web));
        Console.WriteLine($"{series.Id} 原始分钟 {i}，快验及分档与等到分型 {origin.Length}，分钟反转 {minute.Notices.Length}，收盘越界 {edge.Notices.Length}，延迟取价 {minute.Delayed.Length+edge.Delayed.Length}");
    }
}

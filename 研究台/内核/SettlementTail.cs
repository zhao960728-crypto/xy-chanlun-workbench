using System.Globalization;
using System.Text.Json;

namespace MarketSync;

// Optional, public post-snapshot observations. A candle belongs to its UTC open,
// a payment to the first minute end at or after the exchange's settlement time.
internal sealed class SettlementTail
{
    internal readonly record struct Mark(long Time,decimal Open,decimal High,decimal Low,decimal Close);
    internal readonly record struct Payment(long Time,decimal Rate)
    {
        internal long At=>(Time+M-1)/M*M;
    }
    const long M=Candle.Minute,D=MarketArchive.Day,Cut=SettlementBook.SnapshotEnd;
    readonly string root;
    internal SettlementTail(MarketArchive archive,string symbol)
    {
        if(archive.Venue!="OKX" || symbol is not ("BTC" or "ETH"))throw new ArgumentException("附表仅支持双币永续");
        root=Path.Combine(archive.Workspace,"OKX",symbol+"-USDT-SWAP","settlement");
    }
    string FileOf(long day)=>Path.Combine(root,DateTimeOffset.FromUnixTimeMilliseconds(day)
        .ToString("yyyy-MM-dd",CultureInfo.InvariantCulture)+".json");
    string Charges=>Path.Combine(root,"funding.json");

    static T[] Read<T>(string file)
    {
        if(!File.Exists(file))return [];
        using var f=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete);
        return JsonSerializer.Deserialize<T[]>(f)??throw new InvalidDataException("附表为空");
    }
    static void Save<T>(string file,IEnumerable<T> items)
    {
        var tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                JsonSerializer.Serialize(f,items);
            File.Move(tmp,file,true);
        }
        finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
    FileStream Lease()
    {
        Directory.CreateDirectory(root);
        return new(Path.Combine(root,".writer.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
    }
    static void Check(Mark m,long day)
    {
        if(m.Time<Cut || m.Time/M*M!=m.Time || m.Time/D*D!=day || m.Low<=0 ||
            m.Low>Math.Min(m.Open,m.Close) || m.High<Math.Max(m.Open,m.Close) || m.High>=90000000000m)
            throw new InvalidDataException("附表分钟时间或标记价格无效");
    }
    static void Check(Payment p)
    {
        if(p.Time<=Cut || Math.Abs(p.Rate)>=.05m || p.At<=Cut)
            throw new InvalidDataException("结算时间或费率无效");
    }
    internal Mark[] Day(long day)
    {
        var a=Read<Mark>(FileOf(day));
        long prev=0;
        foreach(var m in a)
        {
            Check(m,day);
            if(m.Time<=prev)throw new InvalidDataException("标记价重复或乱序");
            prev=m.Time;
        }
        return a;
    }
    internal Payment[] Funding()
    {
        var a=Read<Payment>(Charges);
        long prev=0;
        foreach(var p in a)
        {
            Check(p);
            if(p.At<=prev)throw new InvalidDataException("结算记录重复或乱序");
            prev=p.At;
        }
        return a;
    }
    internal void AppendMarks(IEnumerable<Mark> marks,long until)
    {
        using var lease=Lease();
        foreach(var group in marks.GroupBy(t=>t.Time/D*D))
        {
            var a=Day(group.Key).ToDictionary(m=>m.Time);
            bool changed=false;
            foreach(var mark in group)
            {
                Check(mark,group.Key);
                if(mark.Time+M>until)throw new InvalidDataException("拒绝写入未收盘标记价");
                if(a.TryAdd(mark.Time,mark))changed=true;
                else if(a[mark.Time]!=mark)throw new InvalidDataException("已保存的标记价与来源不一致");
            }
            if(changed)Save(FileOf(group.Key),a.Values.OrderBy(m=>m.Time));
        }
    }
    internal void AppendFunding(IEnumerable<Payment> payments,long until)
    {
        using var lease=Lease();
        var a=Funding().ToDictionary(p=>p.At);
        bool changed=false;
        foreach(var row in payments)
        {
            Check(row);
            if(row.At>until)throw new InvalidDataException("拒绝写入尚未发生的结算");
            if(a.TryAdd(row.At,row))changed=true;
            else if(a[row.At].Time!=row.Time || a[row.At].Rate!=row.Rate)
                throw new InvalidDataException("已保存资金费与来源不一致");
        }
        if(changed)Save(Charges,a.Values.OrderBy(p=>p.Time));
    }
}

using System.Globalization;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

namespace MarketSync;

internal sealed record SettlementSource(string Symbol,int Minutes,int Marked,int ActualPayments,int EstimatedPayments,
    long? FirstMark,long? LastMark,string Sha256)
{
    public int Proxied=>Minutes-Marked;
}

// All entries are keyed on UTC. Only the open field is available to order sizing.
// An observed payment is charged at the first minute-close at or after its timestamp.
internal sealed class SettlementBook
{
    internal const long SnapshotEnd=1798253700000;
    const long M=Candle.Minute,Day=MarketArchive.Day,Period=480*M;
    const decimal Scale=100000000m;
    readonly PriceBar[][] prices;
    readonly long[][] marks;
    readonly Dictionary<int,decimal>[] rates=[[],[]];
    internal SettlementSource[] Sources {get;}=new SettlementSource[2];
    internal bool HasEstimates=>Sources.Any(s=>s.Proxied>0 || s.EstimatedPayments>0);

    internal SettlementBook(FiveMinuteStudy.Market[] raw,MarketArchive? archive,CancellationToken token,string? folder=null)
    {
        prices=[raw[0].Bars,raw[1].Bars];
        marks=[new long[prices[0].Length*4],new long[prices[1].Length*4]];
        folder??=Find(archive);
        for(int k=0;k<2;k++)
        {
            string file=folder==null?"":Path.Combine(folder,raw[k].Symbol+".xyq");
            using var input=File.Exists(file)?ZipFile.OpenRead(file):null;
            Sources[k]=Read(k,raw[k].Symbol,input,archive,token);
        }
    }

    static string? Find(MarketArchive? archive)
    {
        if (archive is null) return null;
        var folder=Path.Combine(archive.Root,"行情附表",archive.Venue);
        return Directory.Exists(folder) ? folder : null;
    }

    internal decimal Open(int k,int i)=>marks[k][4*i] is >0 and var v?v/Scale:prices[k][i].Open;
    internal decimal Close(int k,int i)=>marks[k][4*i+3] is >0 and var v?v/Scale:prices[k][i].Close;
    internal decimal Adverse(int k,int i,int side)
    {
        var v=marks[k][4*i+(side>0?2:1)];
        return v>0?v/Scale:side>0?prices[k][i].Low:prices[k][i].High;
    }
    internal decimal Funding(int k,int i)=>rates[k].GetValueOrDefault(i);

    // Fixed omissions in the source catalog, independent of future realized rates.
    // The 18:54 UTC payment on 2022-12-18 is booked late, not backdated to 16:00.
    static bool Unavailable(long t)=>t<1630425600000 || t>=1633017600000 && t<1642348800000 ||
        t==1645776000000 || t>SnapshotEnd;

    SettlementSource Read(int k,string symbol,ZipArchive? file,MarketArchive? archive,CancellationToken token)
    {
        string venue=archive?.Venue??"OKX";
        var bars=prices[k];
        long start=bars[60].Time,end=bars[^1].Time+M;
        var book=rates[k];
        long? first=null,last=null;
        int n=0,actual=0,estimated=0;
        using var hash=IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        void Line(string s)=>hash.AppendData(Encoding.ASCII.GetBytes(s+"\n"));
        Line(FormattableString.Invariant($"XYMARK1,{venue},{symbol},{start},{end}"));
        if(file!=null)
        {
            if(!BitConverter.IsLittleEndian)throw new PlatformNotSupportedException();
            StreamReader Text(string name)=>new((file.GetEntry(name)??throw new InvalidDataException("缺少附表 "+name)).Open(),Encoding.ASCII);
            using(var spec=Text("format.txt"))
                if(spec.ReadToEnd()!="XYMARK1,OHLC,100000000,UTC,Int64LE")throw new InvalidDataException("标记价格式无效");
            var buffer=new byte[1440*32];
            for(long d=start/Day*Day;d<end;d+=Day)
            {
                token.ThrowIfCancellationRequested();
                string day=DateTimeOffset.FromUnixTimeMilliseconds(d).ToString("yyyy-MM-dd",CultureInfo.InvariantCulture);
                var entry=file.GetEntry(day);
                // A partial day at the beginning of the public feed ends at UTC midnight.
                bool tail=entry==null;
                entry??=file.GetEntry(day+".tail");
                if(entry==null)continue;
                if(entry.Length is <=0 or >1440*32 || entry.Length%32!=0)throw new InvalidDataException("无效标记价文件 "+day);
                using var reads=entry.Open();
                reads.ReadExactly(buffer.AsSpan(0,(int)entry.Length));
                long anchor=tail?d+Day-entry.Length/32*M:d;
                long lo=Math.Max(start,anchor),hi=Math.Min(end,anchor+entry.Length/32*M);
                if(lo>=hi)continue;
                int i=(int)((lo-start)/M)+60,count=(int)((hi-lo)/M);
                var chunk=buffer.AsSpan((int)((lo-anchor)/M)*32,count*32);
                chunk.CopyTo(MemoryMarshal.AsBytes(marks[k].AsSpan(i*4,count*4)));
                Line(FormattableString.Invariant($"{lo},{hi}"));
                hash.AppendData(chunk);
                for(int j=i*4;j<(i+count)*4;j+=4)
                {
                    var q=marks[k];
                    if(q[j+2]<=0 || q[j+2]>Math.Min(q[j],q[j+3]) || q[j+1]<Math.Max(q[j],q[j+3]))
                        throw new InvalidDataException("标记价异常 "+day);
                }
                n+=count;first??=lo;last=hi;
            }
            using var reader=Text("funding.csv");
            if(reader.ReadLine()!="actual_time_utc_ms,rate,source,booked_utc_ms")
                throw new InvalidDataException("资金费格式无效");
            while(reader.ReadLine() is string line)
            {
                var a=line.Split(',');
                long t=long.Parse(a[3],CultureInfo.InvariantCulture);
                if(t<=start || t>end)continue;
                long source=long.Parse(a[0],CultureInfo.InvariantCulture);
                decimal rate=decimal.Parse(a[1],NumberStyles.Float,CultureInfo.InvariantCulture);
                int i=(int)((t-start)/M)+59;
                if(t!=(source+M-1)/M*M || Math.Abs(rate)>=.05m || !book.TryAdd(i,rate))
                    throw new InvalidDataException("结算时间或资金费率无效");
                Line(line);
                actual++;
            }
        }
        if(archive!=null && venue=="OKX" && end>SnapshotEnd)
        {
            var extra=new SettlementTail(archive,symbol);
            var a=new long[4];
            for(long day=Math.Max(start,SnapshotEnd)/Day*Day;day<end;day+=Day)
            {
                token.ThrowIfCancellationRequested();
                foreach(var m in extra.Day(day))
                {
                    if(m.Time<start || m.Time>=end)continue;
                    int i=(int)((m.Time-start)/M)+60;
                    if(marks[k][i*4]!=0)throw new InvalidDataException("标记价附表区间重叠");
                    static long Units(decimal x)=>checked((long)decimal.Round(x*Scale));
                    a[0]=Units(m.Open);a[1]=Units(m.High);a[2]=Units(m.Low);a[3]=Units(m.Close);
                    if(a[2]<=0)throw new InvalidDataException("标记价精度无效");
                    a.CopyTo(marks[k],i*4);
                    Line(FormattableString.Invariant($"{m.Time},{a[0]},{a[1]},{a[2]},{a[3]}"));
                    n++;first??=m.Time;last=m.Time+M;
                }
            }
            foreach(var pay in extra.Funding())
            {
                if(pay.At<=start || pay.At>end)continue;
                book.Add((int)((pay.At-start)/M)+59,pay.Rate);
                Line(FormattableString.Invariant($"{pay.Time},{pay.Rate:G29},OKX,{pay.At}"));
                actual++;
            }
        }
        for(long t=(start/Period+1)*Period;t<=end;t+=Period)
        {
            if(file!=null && (venue!="OKX" || !Unavailable(t)))continue;
            if(!book.TryAdd((int)((t-start)/M)+59,.0001m))continue;
            Line(t.ToString(CultureInfo.InvariantCulture)+",assumed,0.0001");
            estimated++;
        }
        return new(symbol,bars.Length-60,n,actual,estimated,first,last,Convert.ToHexString(hash.GetHashAndReset()));
    }
}

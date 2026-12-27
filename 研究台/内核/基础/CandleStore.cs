using System.Buffers;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace MarketSync;

internal sealed record Candle(long Time, decimal Open, decimal High, decimal Low,
    decimal Close, decimal BaseVolume, decimal QuoteVolume, bool Closed)
{
    public const long Minute = 60_000;
    public DateTime LocalTime => DateTimeOffset.FromUnixTimeMilliseconds(Time).LocalDateTime;
    public string Day => DateTimeOffset.FromUnixTimeMilliseconds(Time).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);

    static decimal ParseStr(JsonElement el)
    {
        if(el.ValueKind==JsonValueKind.String && decimal.TryParse(el.GetString(),NumberStyles.Float,CultureInfo.InvariantCulture,out var n))return n;
        if(el.ValueKind==JsonValueKind.Number && el.TryGetDecimal(out var d))return d;
        throw new IOException("交易所行情数值无效");
    }

    static Candle Validate(long time,decimal open,decimal high,decimal low,decimal close,decimal baseVol,decimal quoteVol,bool closed)
    {
        if(time<=0 || time>253402300799999 || time%Minute!=0)
            throw new IOException("交易所返回的时间戳无效");
        if(low<=0 || low>Math.Min(open,close) || high<Math.Max(open,close) || baseVol<0 || quoteVol<0)
            throw new IOException("交易所行情高低价或成交量无效");
        return new(time,open,high,low,close,baseVol,quoteVol,closed);
    }

    public static Candle FromOkx(JsonElement row, bool swap)
    {
        if(row.ValueKind!=JsonValueKind.Array || row.GetArrayLength()<9)
            throw new IOException("交易所行情行缺少字段");
        string Field(int i) => row[i].ValueKind==JsonValueKind.String?row[i].GetString()!:
            throw new IOException("交易所行情字段格式不符");
        decimal Number(int i) => decimal.TryParse(Field(i),NumberStyles.Float,CultureInfo.InvariantCulture,out var n)?n:
            throw new IOException("交易所行情数值无效");
        bool hasTime=long.TryParse(Field(0),CultureInfo.InvariantCulture,out long time);
        var state = Field(8);
        if (!hasTime || state is not ("0" or "1"))
            throw new IOException("交易所返回的时间或收盘标志无效");
        return Validate(time, Number(1), Number(2), Number(3), Number(4), Number(swap ? 6 : 5), Number(7), state == "1");
    }

    public string ToCsv() => FormattableString.Invariant($"{Time},{Open},{High},{Low},{Close},{BaseVolume},{QuoteVolume}");

    public static Candle FromCsv(ReadOnlySpan<char> span)
    {
        static ReadOnlySpan<char> NextField(ref ReadOnlySpan<char> rest)
        {
            int idx = rest.IndexOf(',');
            if (idx < 0) throw new InvalidDataException("行情文件字段不完整");
            var field = rest[..idx];
            rest = rest[(idx + 1)..];
            return field;
        }
        var f0 = NextField(ref span);
        var f1 = NextField(ref span);
        var f2 = NextField(ref span);
        var f3 = NextField(ref span);
        var f4 = NextField(ref span);
        var f5 = NextField(ref span);
        if (span.IndexOf(',') >= 0) throw new InvalidDataException("行情文件字段不完整");
        long time = long.Parse(f0, CultureInfo.InvariantCulture);
        decimal o = decimal.Parse(f1, CultureInfo.InvariantCulture),
            h = decimal.Parse(f2, CultureInfo.InvariantCulture),
            l = decimal.Parse(f3, CultureInfo.InvariantCulture),
            c = decimal.Parse(f4, CultureInfo.InvariantCulture),
            bv = decimal.Parse(f5, CultureInfo.InvariantCulture),
            qv = decimal.Parse(span, CultureInfo.InvariantCulture);
        if(time<=0 || time>253402300799999 || time%Minute!=0 || l<=0 || l>Math.Min(o,c) || h<Math.Max(o,c) || bv<0 || qv<0)
            throw new InvalidDataException("行情文件记录数值无效");
        return new Candle(time,o,h,l,c,bv,qv,true);
    }
}

internal readonly record struct MinuteGap(long Start,long End)
{
    public long Count=>(End-Start)/Candle.Minute;
}

internal static class CandleStore
{
    public const string Header = "open_time_utc_ms,open,high,low,close,volume_base,volume_quote";

    public static IEnumerable<Candle> ReadFile(string path)
    {
        if (!File.Exists(path)) yield break;
        using var file = new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete,1,FileOptions.SequentialScan);
        using var reader = new StreamReader(file, Encoding.UTF8, detectEncodingFromByteOrderMarks: true, bufferSize: 8192);
        if (reader.ReadLine() != Header) throw new InvalidDataException("行情文件表头不匹配：" + path);
        // 分块解析，跨块仅移动最后一个未读完的记录。避免逐行创建字符串和逐文件分配大对象。
        char[] buffer=ArrayPool<char>.Shared.Rent(16384);
        int number=1;
        Candle? ParseRow(int offset,int length,bool terminated)
        {
            number++;
            try {return Candle.FromCsv(buffer.AsSpan(offset,length));}
            catch(Exception ex) when(ex is FormatException or OverflowException or InvalidDataException)
            {
                // 只忽略未写完且没有换行的末行，防止追加时将已经损坏的完整行留在文件中间。
                if(!terminated)return null;
                throw new InvalidDataException($"行情文件第 {number} 行无法读取：{path}",ex);
            }
        }
        try
        {
            int keep=0;
            bool afterCr=false;
            while(true)
            {
                int read=reader.Read(buffer,keep,buffer.Length-keep);
                if(read==0)
                {
                    if(keep>0 && ParseRow(0,keep,false) is {} last)yield return last;
                    yield break;
                }
                int end=keep+read,offset=0;
                while(offset<end)
                {
                    if(afterCr && buffer[offset]=='\n')offset++;
                    afterCr=false;
                    int length=buffer.AsSpan(offset,end-offset).IndexOfAny('\r','\n');
                    if(length<0)break;
                    yield return ParseRow(offset,length,true)!;
                    offset+=length+1;
                    afterCr=buffer[offset-1]=='\r';
                }
                keep=end-offset;
                if(keep==buffer.Length)throw new InvalidDataException($"行情文件第 {number+1} 行过长：{path}");
                if(keep>0 && offset!=0)Array.Copy(buffer,offset,buffer,0,keep);
            }
        }
        finally{ArrayPool<char>.Shared.Return(buffer);}
    }

    public static void WriteFile(string path,IEnumerable<Candle> rows)
    {
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        try
        {
            using(var stream=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                using var wr=new StreamWriter(stream,new UTF8Encoding(false),leaveOpen:true);
                wr.WriteLine(Header);
                foreach(var b in rows) wr.WriteLine(b.ToCsv());
                wr.Flush();stream.Flush(false);
            }
            for(int attempt=0;;attempt++)
            {
                try{File.Move(temp,path,true);break;}
                catch(Exception e) when(attempt<3 && e is IOException or UnauthorizedAccessException){Thread.Sleep(25);}
            }
        }
        finally{if(File.Exists(temp))File.Delete(temp);}
    }
}

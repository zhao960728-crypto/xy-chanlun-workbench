using MarketSync;
using System.Globalization;
using System.Text.Json;
using Mark=MarketSync.SettlementTail.Mark;
using Payment=MarketSync.SettlementTail.Payment;

namespace XYResearch;

// Post-snapshot public data only. Non-public routes are not available to this client.
internal sealed class SettlementSync(MarketArchive archive,HttpClient client)
{
    const long M=Candle.Minute,D=MarketArchive.Day,Start=SettlementBook.SnapshotEnd;
    static decimal Value(JsonElement e)=>decimal.Parse(e.GetString()!,NumberStyles.Float,CultureInfo.InvariantCulture);
    static long Time(JsonElement e)=>long.Parse(e.GetString()!,CultureInfo.InvariantCulture);

    async Task<JsonElement> Request(string path,CancellationToken token)
    {
        using var response=await client.GetAsync("https://www.okx.com/api/v5/"+path,token);
        response.EnsureSuccessStatusCode();
        using var data=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));
        var root=data.RootElement;
        if(root.GetProperty("code").GetString()!="0")throw new InvalidDataException("公开附表接口状态异常");
        return root.GetProperty("data").Clone();
    }

    async Task Marks(SettlementTail tail,string id,long until,CancellationToken token,Action<string> progress)
    {
        for(long day=Start/D*D;day<until;day+=D)
        {
            token.ThrowIfCancellationRequested();
            long hi=Math.Min(until,day+D);
            var exists=tail.Day(day).Select(v=>v.Time).ToHashSet();
            var received=new List<Mark>();
            try
            {
                for(long lo=Math.Max(day,Start);lo<hi;)
                {
                    if(exists.Contains(lo)){lo+=M;continue;}
                    long stop=Math.Min(hi,lo+100*M);
                    progress("补齐 "+TapeReport.Time(lo)+" 起的公开标记价");
                    var rows=new SortedDictionary<long,Mark>();
                    foreach(string api in new[]{"mark-price-candles","history-mark-price-candles"})
                    {
                        if(api=="mark-price-candles" && until-lo>1100*M)continue;
                        var data=await Request($"market/{api}?instId={id}&bar=1m&limit=100&after={stop}&before={lo-M}",token);
                        foreach(var a in data.EnumerateArray())
                        {
                            long t=Time(a[0]);
                            if(t<lo || t>=stop || a[5].GetString()!="1")continue;
                            var mark=new Mark(t,Value(a[1]),Value(a[2]),Value(a[3]),Value(a[4]));
                            if(rows.TryGetValue(t,out var old) && old!=mark)throw new InvalidDataException("同分钟标记价冲突");
                            rows[t]=mark;
                        }
                        if(rows.ContainsKey(lo))break;
                    }
                    if(!rows.ContainsKey(lo))throw new InvalidDataException(TapeReport.Time(lo)+" 标记价暂缺");
                    while(lo<stop && rows.TryGetValue(lo,out var v))
                    {
                        if(!exists.Contains(lo))received.Add(v);
                        lo+=M;
                    }
                    if(lo<until)await Task.Delay(145,token);
                }
            }
            finally{if(received.Count>0)tail.AppendMarks(received,until);}
        }
    }

    async Task Funding(SettlementTail tail,string id,long until,CancellationToken token)
    {
        long earliest=Math.Max(Start,until-85*D),cursor=until+1;
        // Refresh the public interval. A saved rate cannot silently be replaced.
        var received=new List<Payment>();
        while(cursor>earliest)
        {
            var data=await Request($"public/funding-rate-history?instId={id}&limit=100&after={cursor}",token);
            if(data.GetArrayLength()==0)break;
            long oldest=cursor;
            foreach(var a in data.EnumerateArray())
            {
                if(a.GetProperty("instId").GetString()!=id)throw new InvalidDataException("资金费品种不符");
                long t=Time(a.GetProperty("fundingTime"));
                oldest=Math.Min(oldest,t);
                if(t<=earliest || t>until)continue;
                if(!a.TryGetProperty("realizedRate",out var rate) || string.IsNullOrWhiteSpace(rate.GetString()))continue;
                received.Add(new(t,Value(rate)));
            }
            if(oldest>=cursor)throw new InvalidDataException("资金费分页未前进");
            cursor=oldest;
            if(cursor>earliest)await Task.Delay(250,token);
        }
        if(received.Count>0)tail.AppendFunding(received,until);
    }
    internal async Task<string> Update(string id,long until,CancellationToken token,Action<string> progress)
    {
        if(until<=Start)return "";
        if(id is not ("BTC-USDT-SWAP" or "ETH-USDT-SWAP"))throw new ArgumentException("仅同步 BTC 和 ETH 永续附表");
        var tail=new SettlementTail(archive,id[..3]);
        var incomplete=new List<string>();
        async Task Try(string what,Func<Task> task)
        {
            try{await task();}
            catch(OperationCanceledException)when(token.IsCancellationRequested){throw;}
            catch(Exception e) when(e is HttpRequestException or OperationCanceledException or IOException
                or InvalidDataException or JsonException or FormatException or KeyNotFoundException)
            {incomplete.Add(what+"部分缺失");}
        }
        progress("核对实际资金费");
        await Try("资金费",()=>Funding(tail,id,until,token));
        await Try("标记价",()=>Marks(tail,id,until,token,progress));
        return incomplete.Count>0?"，"+string.Join("、",incomplete)+"，回测列明估算":"";
    }
}

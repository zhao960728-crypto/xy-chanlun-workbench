using System.Globalization;
using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;
using MarketSync;

namespace XYResearch;

// 公开数据。外部日频序列仅记录抓取时能看到的末值与前值，不把今天下载的修订序列回填到旧时钟。
internal static class EnvironmentSources
{
    static readonly CultureInfo Inv=CultureInfo.InvariantCulture;
    internal const string Vix="https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv";
    internal const string Broad="https://www.federalreserve.gov/releases/h10/current/";
    internal const string Mood="https://api.alternative.me/fng/?limit=10&format=json";
    internal static string Yield(int year)=>$"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv";
    static InvalidDataException Invalid()=>new("外部市场数据格式或可用时间不符");
    static string Text(JsonElement e)=>e.GetString()??throw Invalid();
    static decimal Money(JsonElement e)=>decimal.Parse(Text(e),NumberStyles.Float,Inv);
    static long Unix(DateTime t)=>new DateTimeOffset(DateTime.SpecifyKind(t.Date,DateTimeKind.Utc)).ToUnixTimeMilliseconds();
    static JsonElement Rows(string body)
    {
        using var doc=JsonDocument.Parse(body);
        var root=doc.RootElement;
        if(root.GetProperty("code").GetString()!="0" || root.GetProperty("data").ValueKind!=JsonValueKind.Array)
            throw Invalid();
        return root.GetProperty("data").Clone();
    }

    internal static (long Closed,decimal Price,decimal Turnover)[] Quarters(string body,long until)
    {
        var points=new SortedDictionary<long,(long,decimal,decimal)>();
        foreach(var a in Rows(body).EnumerateArray())
        {
            if(a.GetArrayLength()<9)throw Invalid();
            long open=long.Parse(Text(a[0]),Inv);
            if(open<=0 || open%PulseMarket.Width!=0)throw Invalid();
            long close=checked(open+PulseMarket.Width);
            if(close>until || Text(a[8])!="1")continue;
            decimal start=Money(a[1]),price=Money(a[4]),amount=Money(a[7]);
            if(Money(a[3])<=0 || Money(a[3])>Math.Min(start,price) || Money(a[2])<Math.Max(start,price) ||
               Money(a[5])<0 || amount<0 || !points.TryAdd(close,(close,price,amount)))throw Invalid();
        }
        return points.Values.ToArray();
    }

    internal static MarketPoint[] FourHours(string body,string symbol,bool oi,long until)
    {
        var rows=Rows(body);
        var items=new SortedDictionary<long,MarketPoint>();
        foreach(var a in rows.EnumerateArray())
        {
            if(a.GetArrayLength()<(oi?4:9))throw Invalid();
            long open=long.Parse(Text(a[0]),Inv);
            if(open<=0 || open%MarketEnvironment.Width!=0)throw Invalid();
            long close=checked(open+MarketEnvironment.Width);
            // 持仓量最新一档可在周期内变化，按该档结束后才可见。现货同时要求交易所确认收盘。
            if(close>until || !oi && Text(a[8])!="1")continue;
            decimal value=Money(a[oi?2:4]);
            if(value<=0 || value>1000000000000000m || !oi &&
               (Money(a[3])<=0 || Money(a[3])>Math.Min(Money(a[1]),value) ||
                Money(a[2])<Math.Max(Money(a[1]),value) || Money(a[5])<0))
                throw Invalid();
            if(!items.TryAdd(close,new(symbol,close,value)))throw Invalid();
        }
        return items.Values.ToArray();
    }

    static OutsideReading Last(string key,long seen,IEnumerable<(long Date,decimal Value)> rows,long? release=null)
    {
        var pair=rows.OrderByDescending(x=>x.Date).Take(2).ToArray();
        if(pair.Length<2 || pair[0].Date<=pair[1].Date || pair[0].Date>seen ||
           pair[0].Date-pair[1].Date>7*MarketEnvironment.Day || pair[1].Date<=0 ||
           pair.Any(x=>!MarketEnvironment.ValidValue(key,x.Value)) || release>seen || release<pair[0].Date)
            throw Invalid();
        var r=new OutsideReading(key,pair[0].Date,pair[1].Date,release,seen,pair[0].Value,pair[1].Value);
        if(!MarketEnvironment.Available(r,seen))throw new InvalidDataException("该数据源已过期");
        return r;
    }

    internal static OutsideReading Daily(string key,string body,long seen,string? prior=null)
    {
        string target=key=="US10Y"?"10 Yr":key=="VIX"?"CLOSE":throw Invalid();
        var values=new List<(long,decimal)>();
        foreach(string? csv in new[]{body,prior})
        {
            if(csv==null)continue;
            using var stream=new StringReader(csv);
            var header=stream.ReadLine()?.TrimStart('\uFEFF').Replace("\"","").Split(',')??throw Invalid();
            int k=Array.IndexOf(header,target);
            if(k<1 || !string.Equals(header[0],"DATE",StringComparison.OrdinalIgnoreCase))throw Invalid();
            while(stream.ReadLine() is {} line)
            {
                if(string.IsNullOrWhiteSpace(line))continue;
                var a=line.Replace("\"","").Split(',');
                if(k>=a.Length || !DateTime.TryParseExact(a[0].Trim(),"M/d/yyyy",Inv,DateTimeStyles.None,out var day))
                    throw Invalid();
                if(a[k].Trim() is "" or "N/A" or "ND")continue;
                if(!decimal.TryParse(a[k],NumberStyles.Float,Inv,out decimal v))throw Invalid();
                values.Add((Unix(day),v));
            }
        }
        return Last(key,seen,values);
    }

    internal static OutsideReading Sentiment(string body,long seen)
    {
        using var doc=JsonDocument.Parse(body);
        var root=doc.RootElement;
        if(root.GetProperty("metadata").GetProperty("error").ValueKind!=JsonValueKind.Null)throw Invalid();
        return Last("FNG",seen,root.GetProperty("data").EnumerateArray().Select(row=>
        {
            long ts=checked(long.Parse(Text(row.GetProperty("timestamp")),Inv)*1000);
            if(ts%MarketEnvironment.Day!=0)throw Invalid();
            return (ts,Money(row.GetProperty("value")));
        }));
    }

    internal static OutsideReading Dollar(string html,long seen)
    {
        // 只读 H.10 当前周的 1) BROAD，使用列头的实际观测日期。节假日 ND 不当作零。
        var limit=TimeSpan.FromMilliseconds(250);
        const RegexOptions flags=RegexOptions.IgnoreCase|RegexOptions.CultureInvariant|RegexOptions.Singleline;
        string Match(string input,string pattern)
        {
            var m=Regex.Match(input,pattern,flags,limit);
            return m.Success?WebUtility.HtmlDecode(m.Groups[1].Value).Trim():throw Invalid();
        }
        string release=Match(html,@"Release Date:\s*([a-z]+ \d{1,2}, \d{4})");
        if(!DateTime.TryParseExact(release,"MMMM d, yyyy",Inv,DateTimeStyles.None,out var date))throw Invalid();
        var row=Match(html,@"1\)\s*BROAD\s*</th>(.*?)</tr>");
        if(!row.Contains("JAN06=100",StringComparison.OrdinalIgnoreCase))throw Invalid();
        var values=new List<(long,decimal)>();
        for(int k=3;k<=7;k++)
        {
            string field=Match(row,"<td[^>]*headers=[\"']a"+k+@"\s[^>]*>([^<]+)</td>");
            if(field is "ND" or "N.D." or "NA")continue;
            decimal v=decimal.Parse(field,NumberStyles.Float,Inv);
            string label=Match(html,"<th[^>]*id=[\"']a"+k+"[\"'][^>]*>([^<]+)</th>");
            label=Regex.Replace(label.Replace(".","").Replace("Sept ","Sep "),@"\s+"," ",flags,limit);
            if(!DateTime.TryParseExact(label+" "+date.Year,["MMM d yyyy","MMMM d yyyy"],Inv,DateTimeStyles.None,out var refDay))
                throw Invalid();
            if(refDay>date)refDay=refDay.AddYears(-1);
            if((date-refDay).Days>14)throw Invalid();
            values.Add((Unix(refDay),v));
        }
        return Last("BROAD",seen,values,Unix(date));
    }
}

using MarketSync;
using XYResearch;
using System.Text.Json;

internal static class EnvironmentFixtures
{
    const long D=MarketArchive.Day, W=MarketEnvironment.Width, M=Candle.Minute;
    const long At=1798243200000, Last=1798632000000;
    static void Expect(bool ok,string message)
    {
        if(!ok)throw new InvalidDataException("市场环境验收不符 · "+message);
    }

    internal static void Run()
    {
        var temp=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        var archive=new MarketArchive(Path.Combine(temp,"base"),Path.Combine(temp,"extra"));
        var world=MarketEnvironment.Load(archive,true);
        var data=world.Read(At+175*M);
        var b=data.Breadth;
        Expect(data.At==At+175*M && b.Closed==At && b.Available==8 && b.Up==5 && b.Down==3 && b.Direction==1,"八币分母与双币方向");
        Expect(b.Btc==(double)(49907.4m/49208.8m-1) && b.Eth==(double)(1589.08m/1561.1m-1),"现货底本对照");
        Expect(data.Funding.All(x=>x.Rate==null && x.At==null),"缺实际费率不估计");
        Expect(world.Badge(At-M).Closed==At-W && world.Badge(At).Closed==At,"四小时收盘边界");
        Expect(world.Badge(Last+W).Regime==null && world.Badge(Last+W).Available==0,"不能用旧价填下个收盘");
        Expect(world.Read(At-300*D).Interest.All(v=>v.Day==null && v.Coins==null),"持仓历史开始前不显示");
        var up=MarketEnvironment.Describe(At,.03,.02,[1,1,1,1,1,1,-1,-1]);
        var conflict=MarketEnvironment.Describe(At,-.03,-.02,[1,1,1,1,1,1,0,0]);
        var missing=MarketEnvironment.Describe(At,.03,.02,[1,1,1,1,1,1,-1,null]);
        Expect(up.Direction==1 && conflict.Direction==0 && missing.Regime==null && missing.Available==7,"广度分档边界及矛盾");
        var first=new OutsideReading("VIX",At-D,At-2*D,null,At+M,15,16);
        var revised=first with {Seen=At+30*M,Value=17};
        var edits=new EnvironmentTail([new("BTC",Last+W,100)],[],[first,revised]);
        var loaded=new MarketEnvironment(archive,edits);
        Expect(loaded.Read(At).Outside.Length==0 && loaded.Read(At+M).Outside.Single()==first &&
            loaded.Read(At+29*M).Outside.Single()==first && loaded.Read(At+30*M).Outside.Single()==revised,"发布日期、首次记录与修订时钟");
        Expect(loaded.Read(At+6*D).Outside.Length==0 && loaded.Badge(Last+W).Regime==null,"外部过期和局部缺失");
        Expect(loaded.Activity("BTC",At).VixMove==null && loaded.Activity("BTC",At+M).VixMove==-1 &&
            loaded.Activity("BTC",At+30*M).VixMove==1,"光标时钟与外部数据修订");
        var trail=loaded.Timeline(At+175*M);
        Expect(trail.Length==13 && trail[^1].Breadth==b && trail[0].Breadth.Closed==At-2*D &&
            trail[^1].Prices[0]==49907.4m && trail[^7].Prices[0]==49208.8m,"两天滚动广度");
        SourceChecks(archive);
        Expect(JsonSerializer.Serialize(data)==JsonSerializer.Serialize(new MarketEnvironment(archive,
            new EnvironmentTail(edits.Spot,[],[first with{Seen=data.At+M}])).Read(data.At)),"移除未来记录保持环境不变");
        foreach(var invalid in new[]{new EnvironmentTail([new("BTC",Last,100)],[],[]),
            new EnvironmentTail([],[],[first with {Release=At+D}]),
            new EnvironmentTail([],[],[first with {Key="FNG",Value=101}])})
        {
            try{_=new MarketEnvironment(archive,invalid);}
            catch(InvalidDataException){continue;}
            throw new InvalidDataException("市场环境未拒绝重复或未来发布的快照");
        }
        Console.WriteLine("ENVIRONMENT_FIXTURES_OK");
    }

    static void SourceChecks(MarketArchive archive)
    {
        static string K(long t,string status="1")=>JsonSerializer.Serialize(
            new[]{t.ToString(),"100","104","92","99","1200","2","1",status});
        static string Page(params string[] rows)=>"{\"code\":\"0\",\"data\":["+string.Join(',',rows)+"]}";
        string spot=Page(K(Last+2*W),K(Last+W,"0"),K(Last));
        var confirmed=EnvironmentSources.FourHours(spot,"BTC",false,Last+2*W);
        Expect(confirmed.Length==1 && confirmed[0]==new MarketPoint("BTC",Last+W,99),"排除进行中和未确认现货");
        string oi=Page($"[\"{Last+W}\",\"999\",\"1\",\"4\"]",$"[\"{Last}\",\"999\",\"3.5\",\"5\"]");
        Expect(EnvironmentSources.FourHours(oi,"ETH",true,Last+W).Single()==new MarketPoint("ETH",Last+W,3.5m),
            "持仓按币计且延至四小时结束");
        var broken=new MarketEnvironment(archive,new EnvironmentTail(
            [new("BTC",Last+W,33),new("BTC",Last+3*W,44)],[],[]));
        var calls=new List<string>();
        Task<string> Read(string url,CancellationToken ct)
        {
            calls.Add(url);
            return Task.FromResult(Page(K(Last+W),K(Last),K(Last-W)));
        }
        var gap=EnvironmentSync.ReadSeries(broken,"BTC",false,Last+3*W,default,Read).GetAwaiter().GetResult();
        Expect(calls.Single().EndsWith($"after={Last+2*W}") && gap.Single()==new MarketPoint("BTC",Last+2*W,99),
            "保留两端已存价格并回补中间缺档");
        var early=new DateTimeOffset(2027,1,4,22,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();
        var rates=EnvironmentSources.Daily("US10Y","Date,10 Yr\r\n01/04/2027,4.82",early,
            "Date,10 Yr\n12/31/2026,4.81\n12/30/2026,4.79");
        Expect(rates.Value==4.82m && rates.Prior==4.81m && rates.Date-rates.PriorDate==4*D,"利率跨年对照");
    }

    internal static void Test(MarketArchive archive, MarketEnvironment world)
    {
        var data=world.Read(At+M);
        Expect(data.Funding[0].At==At && data.Funding[0].Rate==.0000416300871689m &&
            data.Funding[1].At==At && data.Funding[1].Rate==-.0000060634262157m,"底本实际费率");
        Expect(world.Read(At).Funding.All(a=>a.At==At-8*60*M) && data.Interest.All(x=>x.Coins>0 && x.Closed==At),
            "结算后下一分钟才展示新费率");
        Expect(data.Outside.Length==0 && archive.Venue=="OKX","隔离复核不读取实机外部缓存");
    }
}

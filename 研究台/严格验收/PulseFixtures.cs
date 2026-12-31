using System.Text.Json;
using MarketSync;
using XYResearch;

internal static class PulseFixtures
{
    const long D=MarketArchive.Day,M=Candle.Minute,Q=PulseMarket.Width;
    const string Id="BTC-USDT-SWAP";
    static void Check(bool value,string label)
    {
        if(!value)throw new InvalidDataException("区间校准验收不符 · "+label);
    }
    static void Rejected(Action test,string label)
    {
        try{test();}
        catch(InvalidDataException){return;}
        throw new InvalidDataException("校准异常输入未被拒绝 · "+label);
    }
    static PriceBar[] Example(long end)
    {
        int count=9*1440;
        return Enumerable.Range(0,count).Select(i=>
        {
            decimal p=50000+3*(i%71)+.7m*(i%13);
            return new PriceBar(end-(count-i)*M,p-2,p+3,p-4,p,1+i%29);
        }).ToArray();
    }
    static PulseView View(FrameBook data,MarketEnvironment world,long at,int tf=5,int h=6,bool review=false)
    {
        var f=data.Frame(tf);
        int i=f.LastClosed(at);
        var history=review?new PathStudy(f,i,h).Check():null;
        return PulseForecast.Read(data,f,i,h,world,history,default)!;
    }

    internal static void Run()
    {
        string folder=Path.Combine(Path.GetTempPath(),"XY-Pulse-"+Guid.NewGuid().ToString("N"));
        var archive=new MarketArchive(Path.Combine(folder,"original"),Path.Combine(folder,"isolated"));
        try
        {
            var world=MarketEnvironment.Load(archive,true);
            long last=PulseMarket.SeedEnd;
            var source=Example(FrameBook.Floor(last,240)+240*M);
            var data=new FrameBook(Id,source);
            var early=new FrameBook(Id,Example(PulsePack.Effective+40*M));
            Check(View(early,world,PulsePack.Effective-5*M).Selected==null,"不得向训练期回填");
            var first=View(early,world,PulsePack.Effective,review:true);
            Check(first.TrainedThrough<first.Active && first.Selected?.Mode=="market" && first.Checks?.Length==0,
                "启用首根不可回看训练期成绩");
            Check(View(early,world,PulsePack.Effective+30*M,review:true).Checks is [{Start:PulsePack.Effective}],
                "仅第一段满期后才允许评分");
            var empty=PulseWindow.Run(early,world,5,6,7,PulsePack.Effective,default);
            var partial=PulseWindow.Run(early,world,5,6,7,PulsePack.Effective+35*M,default);
            Check(empty.Planned==336 && empty.BeforeActive==336 && empty.Groups.All(g=>g.Count==0) &&
                partial.Planned==335 && partial.BeforeActive==334 && partial.Groups[0].Count==1 &&
                partial.Groups[0].First==PulsePack.Effective && partial.Groups[0].End==PulsePack.Effective+30*M,
                "未满窗口首尾各自排除，启用前不评分");
            Check(View(data,world,last-M,1).Fast?.Closed==last-Q && View(data,world,last,1).Fast?.Closed==last,
                "十五分钟边界");
            var a=View(data,world,last);
            Check(a.Selected?.Mode=="market" && a.Fast?.Changes.Length==6 && a.Local?.Mode=="local","双频大盘");
            Check(View(data,world,last+Q).Selected?.Mode=="slow","六币不完整退回十币");
            Check(View(data,world,data.End).Selected?.Mode=="local","四小时不完整退回本币");
            Check(View(new FrameBook(Id,source,"Binance"),world,last).Selected==null,"不混用交易所");
            var gap=new FrameBook(Id,source.Where(x=>x.Time!=last-2*D).ToArray());
            Check(View(gap,world,last).Selected==null,"不跨本币缺口预热");
            var rolling=PulseWindow.Run(gap,world,5,6,7,last,default);
            Check(rolling.Gaps>0 && rolling.MissingModel>0 &&
                rolling.Planned==rolling.Gaps+rolling.MissingModel+rolling.MissingLegacy+rolling.MissingWorld+
                    rolling.BeforeActive+rolling.Groups[0].Count,"缺口和预热单列，分母完整");
            var full=PulseWindow.Run(data,world,5,6,7,last,default);
            var set=full.Groups[0];
            Check(set.Count>0 && set.Margins.Sum(m=>m.Count)==set.Count &&
                set.Selected!.Correct-set.Local!.Correct==set.Gained-set.Lost &&
                set.Selected.Matrix.Sum()==set.Count && set.Examples.All(r=>r.Known<=last),"改对、改错、三类首越与已满期样本守恒");
            var shortData=new FrameBook(Id,source[..data.Cut(last)]);
            Check(JsonSerializer.Serialize(full)==JsonSerializer.Serialize(PulseWindow.Run(shortData,world,5,6,7,last,default)),
                "滚动结果与追加未来无关");
            Check(View(new FrameBook(Id,source.Select(b=>b with{Volume=0}).ToArray()),world,last).Selected==null,
                 "整周成交为零不可用");
            var trimmed=new FrameBook(Id,source[..data.Cut(last)]);
            foreach(int tf in FrameBook.Periods)
            {
                var v=View(data,world,last,tf,review:true);
                if(tf>=240){Check(v.Selected==null,"长周期沿用原推演");continue;}
                Check(v.ShowByDefault==(tf!=60) && v.Durations?.Length==4 && v.Selected?.Mode==(tf>=30?"local":"market"),
                    $"周期开关 {tf}");
                string Raw(object? z)=>JsonSerializer.Serialize(z);
                Check(Raw(v)==Raw(View(trimmed,world,last,tf,review:true)),"追加未来不改变研判");
                Check(Raw(v.Selected)==Raw(View(trimmed,world,last,tf).Selected),"主图与复核区间完全相同");
                foreach(var row in v.Durations!)
                {
                    var alt=View(data,world,last,tf,row.Horizon).Selected!;
                    Check(row.End==alt.Bands[^1] && row.Total==2*v.References && row.Upper==alt.Upper &&
                        row.Lower==alt.Lower && row.Inside==alt.Inside,"期限同钟，镜像不重复计作样本");
                }
                Check(v.Checks!.All(c=>c.Known<=v.At && c.Start>=v.Active && c.Known==c.Start+6*tf*M),
                    "逐段评分不穿透时钟");
                if(tf==5)
                {
                    var f=data.Frame(tf);
                    var matched=new PathStudy(f,f.LastClosed(last),6).Check();
                    Check(v.Checks!.Length==matched.Scored.Length,"保留全部有效的共同复核起点");
                    Check(v.Checks.Select(x=>x.Start).SequenceEqual(matched.Scored.Select(x=>x.Start)),
                        "含稀有越界时，未通过原始选样的起点不进入配对组");
                    var allInside=new FrameBook(Id,source.Select(b=>b with{High=50400,Low=49800}).ToArray());
                    Check(View(allInside,world,last,review:true).Checks!.Length==40,
                        "所有起点都有充足同位置候选时保留四十段复核");
                }
            }
            Sources(archive,last);
            Console.WriteLine("PULSE_FIXTURES_OK");
        }
        finally
        {
            string path=PulseMarket.FileOf(archive);
            if(File.Exists(path))File.Delete(path);
            if(Directory.Exists(archive.Workspace))Directory.Delete(archive.Workspace);
            if(Directory.Exists(folder))Directory.Delete(folder);
        }
    }

    static void Sources(MarketArchive archive,long last)
    {
        static string K(long open,string flag="1",string volume="50")=>JsonSerializer.Serialize(
            new[]{open.ToString(),"102","108","91","99","12","30",volume,flag});
        static string Page(params string[] bars)=>"{\"code\":\"0\",\"data\":["+string.Join(',',bars)+"]}";
        var confirmed=EnvironmentSources.Quarters(Page(K(last+2*Q),K(last+Q,"0"),K(last)),last+2*Q);
        Check(confirmed.Length==1 && confirmed[0]==(last+Q,99m,50m),"确认字段、收盘与计价币成交额");
        foreach(string p in new[]{Page(K(last+M)),Page(K(last),K(last)),Page(K(last,"1","-1"))})
            Rejected(()=>EnvironmentSources.Quarters(p,last+2*Q),"时钟、重复或负成交额");
        int calls=0;
        Task<string> Partial(string url,CancellationToken ct)
        {
            calls++;
            return Task.FromResult(url.Contains("ETH-")?Page(K(last+Q,"0"),K(last),K(last-Q)):
                Page(K(last+Q),K(last),K(last-Q)));
        }
        long target=last+2*Q;
        var prior=EnvironmentSync.UpdateQuarters(archive,target,default,Partial).GetAwaiter().GetResult();
        var store=PulseMarket.Load(archive,true);
        Check(calls==6 && prior.Added==1 && prior.Issue!=null && store.At(target)==null &&
            store.At(last+Q) is {Major:100,Other:200},"缺一币整档丢弃，保留上一完整档");
        var known=JsonSerializer.Serialize(store.Read(last+Q,new()));
        Task<string> All(string url,CancellationToken ct)
        {
            calls++;
            return Task.FromResult(Page(K(last+Q),K(last)));
        }
        var next=EnvironmentSync.UpdateQuarters(archive,target,default,All).GetAwaiter().GetResult();
        var repeat=EnvironmentSync.UpdateQuarters(archive,target,default,All).GetAwaiter().GetResult();
        var after=PulseMarket.Load(archive,true);
        Check(calls==12 && next.Issue==null && next.Added==1 && repeat.Added==0 &&
            after.At(target)!=null && known==JsonSerializer.Serialize(after.Read(last+Q,new())),
            "只补缺档，重复同步幂等，早期结果不变");
        Check(new PulseMarket([after.At(target)!]).Read(target,new())==null,"市场输入不得跨内部缺档");
        Rejected(()=>_=new PulseMarket([after.At(target)!,after.At(target)!]),"缓存重叠");
        File.WriteAllText(PulseMarket.FileOf(archive),"[{\"closed\":-1}]");
        Rejected(()=>PulseMarket.Load(archive,true),"损坏缓存不能覆盖");
        Check(PulseMarket.Load(archive,false).Warning!=null,"只读模式降级");
    }
}

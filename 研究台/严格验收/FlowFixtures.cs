using MarketSync;

// 只比较当时的量价。处置和未来价格不在读数中。
internal static class FlowFixtures
{
    const long W=300000, M=60000;
    static void Check(bool ok,string message)
    {
        if(!ok)throw new InvalidDataException("量价核验失败 · "+message);
    }

    internal static void Run()
    {
        const long start=1704067200000L;
        // 2024 年前两个季度各 91 天。等分界、零量和零价差都不应产生优势。
        const int apr=91*288-1,jul=182*288-1;
        long q=start+(jul+1)*W;
        Check(ChanFlowFit.QuarterOf(q-1)==start+(apr+1)*W && ChanFlowFit.QuarterOf(q)==q &&
              ChanFlowFit.Quantile([1,2,4,9],1.0/3)==2,"季度和经验分位数");
        PriceBar Minute(int i)=>new(start+i*M,100m,100m,100m,100m,0);
        var minutes=Enumerable.Range(0,(jul+2)*5).Select(Minute)
            .Concat(Enumerable.Range((jul+3)*5,301*5).Select(Minute)).ToArray();
        var bars=FrameBook.Aggregate(minutes,5);
        var cases=new List<ChanFlow.Point>();
        int Add(int i,int family=2,bool formal=false,int side=1)
        {
            int k=cases.Count;
            cases.Add(new(k,i,side,family,formal));
            return k;
        }
        int cold=Add(299),warm=Add(300),early=Add(apr-1);
        for(int j=0;j<60;j++)Add(apr+j,side:j%2==0?1:-1);
        Add(apr+70,4);Add(apr+71,2,true);
        Add(jul-(int)(ChanFlowFit.Guard/W));
        int equal=Add(jul),follow=Add(jul,4),formal=Add(jul,2,true),empty=Add(jul,3);
        int restart=Add(jul+2),again=Add(jul+302);
        var rows=ChanFlow.Compute(bars,minutes,cases,cases.Count);
        Check(rows[cold] is {Measures:null,Score:null} && rows[warm] is {Measures:{VolumeRatio:null,RecentVolumeRatio:null},Score:null} &&
              rows[early]?.Score==null,"预热、空量、季度更新边界");
        Check(rows[equal] is {Score:0,Limit:0,MarketBand:"中档",PeerBand:"中档",
              Prior:{Count:60,Positive:0,InBand:60,InBandPositive:0,Low:0,High:0}} value &&
              value.At==q && value.Through+ChanFlowFit.Guard==q-W && value.Prior.Last==start+(apr+60)*W,
              "恰好满足 60 条、平价算未顺、等档界归中、隔离边界严格排除");
        Check(rows[follow] is {Prior.Count:1,PeerBand:ChanFlow.Cold} && rows[formal] is {Prior.Count:1,PeerBand:ChanFlow.Cold} &&
              rows[empty] is {Prior.Count:0,PeerBand:ChanFlow.Cold},"跟随、正式和不同点型不得借用二类快验");
        Check(rows[restart] is {Measures:null,Samples:0} && rows[again] is {Measures:not null,Score:null,Samples:0},
              "跨断点必须清空训练与分界");
        Check(ChanFlow.Read(null!,null)==null,"非五分钟不返回量价");
        // 最后一根在尚未收盘的 15、60、240 分钟区间内。改变这根不得改变高周期方向。
        var series=Enumerable.Range(0,337*5).Select(i=>new PriceBar(start+i*M,100+i,101+i,100+i,101+i,2)).ToArray();
        var pts=new ChanFlow.Point[]{new(0,336,1,1,false),new(1,336,-1,1,false)};
        var up=ChanFlow.Compute(FrameBook.Aggregate(series,5),series,pts,2);
        var measure=up[0]!.Measures!;
        Check(measure is {Move15:1,Move60:1,Move240:1,VolumeRatio:1,Efficiency6:1} &&
              up[1]!.Measures is {Move15:-1,Move60:-1,Move240:-1,VolumeRatio:1,Efficiency6:-1},"强度按买卖镜像，量比不变");
        series[^1]=new(series[^1].Time,series[^1].Open,series[^1].High,1,1,12);
        var shock=ChanFlow.Compute(FrameBook.Aggregate(series,5),series,pts,2)[0]!.Measures!;
        Check(shock is {Move15:1,Move60:1,Move240:1,VolumeRatio:2,Efficiency6:<0} &&
            shock.Closed15==start+336*W && shock.Closed60==shock.Closed15 && shock.Closed240==shock.Closed15,
            "未收的高周期不得偷看最新五分钟冲击");
        Console.WriteLine("FLOW_FIXTURES_OK");
    }

    internal static void Replay(FrameBook market)
    {
        var f=market.Frame(5);
        var log=ChanPriceView.Read(f,f.Bars[0].Time,market.End)!;
        var records=ChanFlow.Read(market,log)!.Items;
        var expected=log.Notices.Where(x=>x.Quick || x.Formal).ToArray();
        Check(records.Length==expected.Length && records.Length>0 && market.Flow.Count(x=>x!=null)==records.Length,
            "量价与全部快验、正式一一对应");
        for(int i=0;i<records.Length;i++)
        {
            var a=records[i];var b=expected[i];
            Check(a.Key==b.Key && a.At==b.At && a.Quarter==ChanFlowFit.QuarterOf(a.At) &&
                (a.Through==null || a.Through>=a.Since && a.Through+ChanFlowFit.Guard<a.Quarter) &&
                (a.Prior?.Last==null || a.Prior.Last>=a.Since && a.Prior.Last+ChanFlowFit.Guard<a.Quarter) &&
                (a.PeerBand==ChanFlow.Cold)==(a.Prior==null || a.Prior.Count<60),"索引或季度截断");
            if(a.Measures is {} m)
                Check(m.Closed15==a.At/15/M*(15*M) && m.Closed60==a.At/60/M*(60*M) &&
                    m.Closed240==a.At/240/M*(240*M),"高周期只能来自已收盘的自然桶");
        }
        foreach(bool formal in new[]{false,true})
        {
            var probe=records.Last(a=>a.Prior?.Count>=60 && log.Notices[a.Key].Formal==formal);
            var before=ChanFlow.Read(market,ChanPriceView.Read(f,probe.At-W,probe.At-1));
            Check(before!.Items.All(x=>x.At<probe.At),"前一分钟不许出现");
            var trimmed=new FrameBook(market.Id,market.Minutes[..market.Cut(probe.At)],market.Venue);
            var cut=ChanFlow.Read(trimmed,ChanPriceView.Read(trimmed.Frame(5),probe.At-W,probe.At))!;
            Check(cut.Items.Single(x=>x.Key==probe.Key)==probe,"只读分钟前缀必须得出相同分数、分档和季度历史");
        }
        Console.WriteLine($"FLOW_REPLAY_OK {market.Id} all={records.Length} ranked={records.Count(r=>r.PeerBand!=ChanFlow.Cold)}");
    }
}

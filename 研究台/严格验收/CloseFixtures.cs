using MarketSync;

// 验收试算与原快验的共存、严格守价、量能、物理截断和缺口边界。
internal static class CloseFixtures
{
    const long M=60_000;
    static void Check(bool ok,string what)
    {
        if(!ok)throw new InvalidDataException("临收试算核验失败 · "+what);
    }
    internal static void Run()
    {
        const long start=1_700_000_100_000L;
        const long main=start+100*M;
        var bars=Enumerable.Range(0,105).Select(i=>new PriceBar(start+i*M,105,108,103,106,i>=100?3:2)).ToArray();
        var p=new SignalEvent(1,1,start,main,100,true);
        CloseMeasures? Test(int used=1,decimal atr=4) =>
            ChanCloseTrial.Check(bars,100,used,main,p,104,102,atr);
        var first=Test();
        Check(first is { Used:1,VolumeRatio:1.5m,Distance:1.5m,Margin:1m },"四分钟余时的三条等号边界");
        Check(Test(0)==null && Test(5)==null && Test(1,0)==null && Test(1,4.00001m)==null,"余时与 ATR 边界");
        Check(ChanCloseTrial.Check(bars[..100],100,1,main,p,104,102,4)==null,"一分钟尚未收盘");
        Check(ChanCloseTrial.Check(bars[..101],100,1,main,p,104,102,4)==first,"仅收一分钟时一致");
        var original=bars[100];
        bars[100]=original with{ Volume=3.00000001m };
        Check(Test()==null,"超量");
        bars[100]=original with{ Volume=0 };
        Check(Test()==null,"空量");
        bars[100]=original with{ Low=102 };
        Check(Test()==null,"标准柱相等一端视为包含");
        bars[100]=original with{ Close=105 };
        Check(Test(1,2)==null,"收盘未回到有利半区");
        bars[100]=original;
        bars[101]=bars[101] with{Low=99};
        Check(Test()==first && Test(2)==null,"后续触价不得回写一分钟");
        bars[101]=bars[101] with{Low=103};
        Check(Test(4) is {Used:4} && Test(2,4.5m)!=null,"剩余分钟缩短");
        Check(ChanCloseTrial.Check(bars[1..],99,1,main,p,104,102,4)==null,"未满二十桶");
        var gap=bars.Where((b,i)=>i!=51).ToArray();
        Check(ChanCloseTrial.Check(gap,99,1,main,p,104,102,4)==null,"历史分钟缺口");
        var cut=bars.Where((b,i)=>i!=102).ToArray();
        Check(ChanCloseTrial.Check(cut,100,3,main,p,104,102,4)==null,"当前桶内分钟缺口");
        p=p with{Kind=2,ReferencePrice=103};
        Check(Test()!=null,"二类守价允许相等");
        p=p with{ReferencePrice=103.01m};
        Check(Test()==null,"二类破守价");
        p=p with{Kind=3,Center=new(101,103)};
        Check(Test()==null,"三类触中枢即失效");
        p=p with{Kind=1,ReferencePrice=null,Center=null,Price=103};
        Check(Test(1,1)==null,"触原极值");
        var mirror=bars.Select(b=>new PriceBar(b.Time,220-b.Open,220-b.Low,220-b.High,220-b.Close,b.Volume)).ToArray();
        var opposite=ChanCloseTrial.Check(mirror,100,1,main,p with{Side=-1,Price=120},116,118,4);
        // 标准尾柱高低也要镜像。挪错上下边界容易误入包含关系。
        Check(opposite==null,"无效标准尾柱");
        opposite=ChanCloseTrial.Check(mirror,100,1,main,p with{Side=-1,Price=120},118,116,4);
        Check(opposite is { Used:1,VolumeRatio:1.5m,Distance:1.5m,Margin:1m },"卖点镜像");
        var shortSeries=new FrameBook("BTC-USDT-SWAP",bars[..3]);
        var log=ChanCloseTrial.Read(shortSeries,start,shortSeries.End);
        Check(log.Notices.Length==0 && log.First==null,"第一根主柱前无试算");
        Console.WriteLine("CLOSE_FIXTURES_OK");
    }

    internal static void Replay(FrameBook market)
    {
        var all=ChanCloseTrial.Read(market,market.Begin,market.End);
        var old=ChanPriceView.Read(market.Frame(5),market.Begin,market.End)!;
        var forecast=all.Notices.Where(r=>r.Quick).ToDictionary(r=>(r.Id,r.Follow));
        Check(forecast.Count==old.Notices.Count(r=>r.Quick) &&
            old.Notices.Count(r=>r.Formal)==all.Notices.Count(r=>r.Formal),"原快验和正式数量不变");
        foreach(var row in old.Notices.Where(r=>r.Quick))
        {
            var r=forecast[(row.Id,row.Follow)];
            Check(row.At==r.At && row.Version==r.Version && row.Extreme==r.Extreme &&
                row.Price==r.Price && row.Close==r.Close && row.Ready==r.Ready,"原快验逐号逐版");
        }
        foreach(bool trial in new[]{false,true})
        {
            var compare=all.Notices.Where(r=>trial?r.Trial:r.Last).ToDictionary(r=>(r.Id,r.Follow));
            Check(forecast.All(k=>compare.TryGetValue(k.Key,out var v) && v.At<=k.Value.At),"试算丢失或晚于原快验");
        }
        var extras=all.Notices.Where(r=>r.Measures!=null && r.At+240*M<=market.End).ToArray();
        Check(extras.Length!=0,"缺少真实补报");
        foreach(int used in new[]{1,2,3,4})
        {
            var probe=extras.LastOrDefault(r=>r.Measures!.Used==used);
            if(probe==null)continue;
            var at=probe.At;
            var earlier=ChanCloseTrial.Read(market,at-5*M,at-M);
            Check(earlier.Notices.All(r=>r.At<at),"临收发报前不可见");
            var prefix=new FrameBook(market.Id,market.Minutes[..market.Cut(at)],market.Venue);
            var now=ChanCloseTrial.Read(prefix,at-5*M,at);
            Check(now.Notices.Single(x=>x.Key==probe.Key)==probe && !now.Outcomes.Any(x=>x.Key==probe.Key) &&
                !now.Paths.Any(x=>x.Key==probe.Key),"临收截断不能偷看下一主钟");
            Check(!ChanCloseTrial.Read(market,at,at+29*M).Paths.Any(x=>x.Key==probe.Key) &&
                ChanCloseTrial.Read(market,at,at+30*M).Paths.Single(x=>x.Key==probe.Key).At==at+30*M,"只在满三十分钟后揭示价格");
        }
        Console.WriteLine($"CLOSE_REPLAY_OK {market.Id} all={all.Notices.Length} extra={extras.Length}");
    }
}

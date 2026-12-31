using MarketSync;

internal static class CloseFlowFixtures
{
    const long M=Candle.Minute,W=5*M;
    static void Require(bool ok,string message)
    {
        if(!ok)throw new InvalidDataException("量价同向补报验收失败 · "+message);
    }

    internal static void Run()
    {
        // 判定不依赖试报后的原快验或正式是否出现。原快验是另一条独立记录。
        const long q=1711929600000L;
        var p=new SignalEvent(2,1,q-3*W,q-W,100,true,LegStart:q-5*W,FollowLevel:1);
        var source=new SignalRevision(p,q-W,q-W,1,SignalPhase.Candidate,RevisionCause.Geometry);
        var opportunity=new CloseEvent(source,2,15,q+M,false,true,false,false,false,null);
        var later=opportunity with {At=q+4*M,Trial=false,Last=true};
        var quick=opportunity with {At=q+W,Trial=false,Quick=true};
        var other=quick with {Source=source with {Signal=p with {FollowLevel=2}},Trial=true};
        var official=quick with {At=q+2*W,Quick=false,Formal=true};
        CloseEvent[] sequence=[opportunity,later,quick,other,official];
        foreach(double? score in new double?[]{null,-.1,0,1e-10})
        {
            var picks=new CloseFlowPoint[sequence.Length];
            picks[0]=new(false,new(1,q,0,null,null,score,null));
            ChanCloseFlow.Select(sequence,picks);
            Require(picks[0].Include==(score>0) && !picks[1].Include &&
                picks[2].Include==!picks[0].Include && picks[3].Include && !picks[4].Include,
                "正数严格入选、第四分钟不重试、原快验兜底、跟随层隔离");
        }

        const int warm=ChanFlowFeatures.Warm,min=ChanFlowFit.MinRows;
        long start=q-ChanFlowFit.Guard-(warm+min+1)*W;
        var minutes=Enumerable.Range(0,(int)((q-start)/M)+10)
            .Select(i=>new PriceBar(start+i*M,100,100,100,100,0)).ToArray();
        CloseDirection Inspect(PriceBar[] tape,long at,int side=1)=>
            ChanCloseFlow.Compute(tape,[new(0,at,side)],1)[0].Reading!;
        var atQ=Inspect(minutes,q);
        Require(atQ is {Score:0,Samples:min,Shift:0} && atQ.First==start+(warm+1)*W &&
            atQ.Last==q-ChanFlowFit.Guard-W && atQ.Measures?.Closed240==q,"最低样本数、零分与严格隔离");
        Require(Inspect(minutes[5..],q) is {Score:null,Samples:min-1} && Inspect(minutes,q-W).Score==null,
            "差一条和季初之前不能提前训练");
        Require(Inspect(minutes[..^10],q)==atQ,"原价截断");
        Require(Inspect(minutes[..^11],q).Measures==null,"一分钟未收完");
        var gap=minutes.Where((_,i)=>i!=minutes.Length-19).ToArray();
        Require(Inspect(gap,q) is {Score:null,Samples:0,Measures:null},"断点清空");
        var aligned=minutes.Select(b=>b with{Time=b.Time+3*M}).ToArray();
        var shift=Inspect(aligned,q+3*M,-1);
        Require(shift is {Score:0,Shift:3} && shift.Measures!.Closed240==q+3*M,"错开起点仍用已收四小时");
        Console.WriteLine("CLOSE_FLOW_FIXTURES_OK");
    }

    internal static void Replay(FrameBook market)
    {
        var records=market.CloseEvents;
        var plans=market.CloseFlow;
        var keys=new HashSet<(string Id,int Follow)>();
        int early=0,selected=0,unavailable=0;
        for(int i=0;i<plans.Length;i++)
        {
            var r=records[i];var d=plans[i].Reading;var p=r.Source.Signal;
            Require((d!=null)==(r.Trial && !r.Quick),"只给第一次临收机会分配读数");
            if(d!=null)
            {
                early++;
                if(d.Score>0)selected++;
                if(!d.Score.HasValue)unavailable++;
                Require(d.Shift==r.At/M%5 && d.Quarter==ChanFlowFit.QuarterOf(r.At) &&
                    (d.Score!=null)==(d.Samples>=ChanFlowFit.MinRows) &&
                    (d.Last==null || d.First>=market.Begin && d.Last+ChanFlowFit.Guard<d.Quarter &&
                     d.Last-d.First==(d.Samples-1)*W),"读数时间与训练窗口");
                if(d.Measures is {} m)
                {
                    long Last(int n)=>r.At-(r.At/M-d.Shift)%n*M;
                    Require(m.Closed15==Last(15) && m.Closed60==Last(60) && m.Closed240==Last(240),
                        "未收完整的高周期不得进入");
                }
            }
            var id=(p.Id,p.FollowLevel);
            bool send=(r.Quick || d?.Score>0) && keys.Add(id);
            Require(send==plans[i].Include && (!r.Quick || keys.Contains(id)),"重复发报或丢掉原快验编号");
        }
        Require(early>0 && selected>0,"无本地量价同向案例");
        var point=Array.FindLastIndex(plans,x=>x.Reading?.Score>0);
        long at=records[point].At;
        var prefix=new FrameBook(market.Id,market.Minutes[..market.Cut(at)],market.Venue);
        var cut=ChanCloseFlow.Read(prefix,1,at);
        var full=ChanCloseFlow.Read(market,1,at);
        Require(cut.Items.SequenceEqual(full.Items) && cut.Items.Any(x=>x.Key==point && x.Include)
            && cut.Trial.Notices.SequenceEqual(full.Trial.Notices) &&
            cut.Trial.Paths.SequenceEqual(full.Trial.Paths) && cut.Trial.Outcomes.SequenceEqual(full.Trial.Outcomes),
            "只保留真实前缀时量价选择与截点可见处置相同");
        var before=ChanCloseFlow.Read(market,1,at-M);
        Require(before.Items.All(x=>x.Key!=point) && cut.Trial.Paths.All(x=>x.Key!=point) &&
            cut.Trial.Outcomes.All(x=>x.Key!=point),"前一分钟不可见，发报时不得回填结果");
        var end=market.Frame(5).Bars[^1].Time+W;
        Require(ChanCloseFlow.Read(market,5,end).Items.SequenceEqual(ChanCloseFlow.Read(market,1,end).Items),
            "两个周期同刻量价选择一致");
        Console.WriteLine($"CLOSE_FLOW_REPLAY_OK {market.Id} opportunities={early} positive={selected} unavailable={unavailable}");
    }
}

using MarketSync;

internal static class ChanFixtures
{
    static void Require(bool test,string message)
    {
        if(!test)throw new InvalidDataException("缠论提示核验失败 · "+message);
    }

    internal static void Run()
    {
        PriceFixtures.Run();
        FlowFixtures.Run();
        CloseFixtures.Run();
        CloseFlowFixtures.Run();
        var point=new SignalEvent(2,1,60000,240000,100,true,LegStart:0);
        var candidate=new SignalRevision(point,240000,240000,1,SignalPhase.Candidate,RevisionCause.Geometry);
        var turn=new TurnProgress(5,60000,1,4,true,false);
        var a=new ChanSnapshot(candidate,turn,360000,2.5,2,4);
        Require(a.Selected && a.Quick && a.Impulse,"延伸边界");
        Require(!(a with{Move=Math.BitDecrement(2.5)}).Quick && !(a with{Move=double.NaN}).Quick,"未达幅度或未预热");
        Require(!(a with{Turn=turn with{Span=3}}).Selected && !(a with{Turn=turn with{Side=-1}}).Quick,"跨距和方向");
        var right=a with{Turn=turn with{Span=5,Extending=false,Opposite=true},Move=1.25};
        Require(!right.Selected && right.Quick && !(right with{Move=1.24999}).Quick,"反向分型分离门槛");
        var cross=a with{Turn=turn with{Crosses=true}};
        var follow=cross with{Source=candidate with{Signal=point with{FollowLevel=1}}};
        Require(cross.Quick && !follow.Eligible && !follow.Selected && !follow.Quick,"跨段仅否决类二");
        var ledger=new SignalLedger();
        ledger.Reconcile([point],240000);
        var first=ledger.PendingAtForTest(240000);
        ledger.ObserveBar(new PriceBar(240000,101,102,99,101,1),300000);
        ledger.Reconcile([point with{ConfirmedAt=360000}],360000);
        var again=ledger.PendingAtForTest(360000);
        ledger.Final(point with{ConfirmedAt=420000});
        Require(ledger.Outcome(first,299999).At==null && ledger.Outcome(first,420000).Status=="撤销" &&
            ledger.Outcome(again,419999).At==null && ledger.Outcome(again,420000).Status=="原极值确认","同价重现不能补记");
        Console.WriteLine("CHAN_FIXTURES_OK");
    }

    static SignalRevision PendingAtForTest(this SignalLedger ledger,long at)=>ledger.CandidatesBetween(at,at).Single();

    internal static void Validate(TimeFrame f)
    {
        var sent=new Dictionary<(string,int),ChanStage>();
        var s=f.Structure;
        long clock=0;
        foreach(var item in f.Alerts)
        {
            var x=item.Reading;
            var p=x.Signal;
            var key=(p.Id,p.FollowLevel);
            var known=sent.GetValueOrDefault(key);
            Require(item.At>=clock && (known&item.Stage)==0 && (item.First==(known==ChanStage.None)),"首报唯一与顺序");
            sent[key]=known|item.Stage;
            clock=item.At;
            Require(x.Source.ObservedAt<=item.At && s.Pending(item.At).Contains(x.Source) &&
                f.Bars[x.Index].Time+f.Width==item.At && p.ExtremeTime+f.Width<=item.At,"实际在途版本及可见时间");
            if(item.Selected || item.Quick)
            {
                Require(x.Eligible && (!item.Selected || x.Selected) && (!item.Quick || x.Quick),"提示门槛");
                var before=s.Outcome(x.Source,item.At);
                Require(before.At==null,"同根已失效或已正式确认的预判禁止再发");
            }
        }
        Require(sent.Count==s.Changes(0,long.MaxValue,true).Select(r=>(r.Signal.Id,r.Signal.FollowLevel)).Distinct().Count(),
            "所有原始编号必须逐一保留");
    }

    internal static void Replay(FrameBook data)
    {
        PriceFixtures.Replay(data);
        FlowFixtures.Replay(data);
        CloseFixtures.Replay(data);
        CloseFlowFixtures.Replay(data);
        var f=data.Frame(5);
        var s=f.Structure;
        var cut=1788220800000L;
        var late=f.Alerts.Where(a=>a.Quick && a.At>=cut).ToArray();
        var miss=late.First(x=>s.Outcome(x.Reading.Source,data.End).Status=="撤销");
        var hit=late.First(x=>s.Outcome(x.Reading.Source,data.End).Status=="原极值确认" && x.Reading.Source.Version>1);
        var second=late.First(x=>x.Reading.Signal.FollowLevel>0);
        var bars=0;
        foreach(var entry in new[]{miss,hit,second})
        {
            var source=entry.Reading.Source;
            long close=s.Outcome(source,data.End).At!.Value;
            foreach(long at in new[]{entry.At-f.Width,entry.At,close-f.Width,close}.Distinct())
            {
                // 在完整输入与物理截断的独立聚合前缀上重建全部提示，不只对比末柱。
                var truncated=new TimeFrame(data.Id,5,f.Bars[..f.Visible(at)]);
                int through=HistoryIndex.After(f.Alerts,at,x=>x.At);
                Require(truncated.Alerts.SequenceEqual(f.Alerts.Take(through)),"提示之前、当刻、处置前后截断重建");
                var log=ChanView.Read(f,at-80*f.Width,at);
                var same=log.Notices.Where(x=>x.Id==source.Signal.Id && x.Version==source.Version && x.Quick).ToArray();
                Require(same.Length==(at<entry.At?0:1) && log.Notices.All(r=>r.At<=at) &&
                    log.Resolutions.All(r=>r.At<=at) && log.Directions.All(r=>r.At<=at && r.At==r.NoticeAt+6*f.Width),
                    "窗内提示和方向结果不越过回放时间");
                Require(log.Resolutions.Any(x=>x.Id==source.Signal.Id && x.Version==source.Version)==(at==close),
                    "处置在该收盘才可见");
                bars++;
            }
        }
        // 删除快验后的首根，候选必须被断点撤销，不得穿越缺口。
        int idx=hit.Reading.Index;
        var gap=new TimeFrame(data.Id,5,[..f.Bars[..(idx+1)],..f.Bars[(idx+2)..(idx+7)]]);
        var prior=gap.Alerts.First(a=>a.Quick && a.At==hit.At && a.Reading.Signal.Id==hit.Reading.Signal.Id);
        var resolution=gap.Structure.Outcome(prior.Reading.Source,data.End);
        Require(resolution.Status=="撤销" && resolution.Note=="行情断点" && resolution.At==hit.At+2*f.Width,"缺口处置");
        Console.WriteLine($"{data.Id} 缠论 {bars} 次逐时刻截断、撤销重现及缺口核验通过");
    }
}

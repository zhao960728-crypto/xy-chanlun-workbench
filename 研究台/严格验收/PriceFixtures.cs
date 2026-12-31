using MarketSync;

internal static class PriceFixtures
{
    const long W=300_000, Week=7*86_400_000L;
    static void Check(bool test,string message)
    {
        if(!test)throw new InvalidDataException("方向观察核验失败 · "+message);
    }

    internal static void Run()
    {
        Check(ChanMinuteTiming.Reversed(11m,9m,12m,10m,6m) &&
            !ChanMinuteTiming.Reversed(12m,9m,12m,10m,6m) &&
            !ChanMinuteTiming.Reversed(11m,9m,12m,9m,6m) &&
            !ChanMinuteTiming.Reversed(11m,9.01m,12m,10m,6m) &&
            ChanMinuteTiming.Reversed(-11m,-13m,-10m,-12m,6m),
            "分钟反转要求严格破前一分钟边界、严格低于跟踪峰值，半倍 ATR 包含等值");
        Check(ChanPriceAlerts.Accept(.25,.01) && !ChanPriceAlerts.Accept(Math.BitDecrement(.25),1) &&
            !ChanPriceAlerts.Accept(.5,null) && !ChanPriceAlerts.Accept(.5,-1) &&
            !ChanPriceAlerts.Accept(1,0) && ChanPriceAlerts.Accept(1,0,true) &&
            !ChanPriceAlerts.Accept(double.PositiveInfinity,1) && !ChanPriceAlerts.Accept(1,double.NaN),
            "净空、零分、空值和冻结版本边界");

        // 周一 00:00 UTC 从第一根收盘开始。无量、有波幅、六根标签全平。
        const long start=1704067200000;
        int boundary=10*7*288;
        var bars=Enumerable.Range(0,boundary+20)
            .Select(i=>new PriceBar(start+(i-1)*W,100,101,99,100,0)).ToArray();
        var f=new TimeFrame("BTC-USDT-SWAP",5,bars);
        var model=new ChanPriceModel(f);
        Check(model.Read(boundary-1)==null,"未达十个已结束周组");
        var z=model.Read(boundary);
        Check(ChanPrior.Monday(start)==start && ChanPrior.Monday(start-1)==start-Week &&
            ChanPrior.Monday(start+Week-W)==start,"周度对照更新边界");
        Check(z is {Value:0} && z.Value.Samples==boundary-300-6 && z.Value.Through==start+10*Week-W &&
            model.Read(boundary)==z && model.Read(boundary+5)==z,"周界不偷看当根、零量平价保持中性");
        var gap=new TimeFrame(f.Market,5,[..bars[..(boundary+2)],..bars[(boundary+3)..]]);
        var reset=new ChanPriceModel(gap);
        Check(reset.Read(boundary)==z && reset.Read(gap.Bars.Length-1)==null,
            "断点后不得沿用既有周组或系数");
        var other=new TimeFrame(f.Market,15,[]);
        Check(other.PriceSources.Length==0 && ChanPriceView.Read(other,0,start)==null,"非五分钟不输出方向层");
        Check(ChanRegimes.Read(other,null)==null && ChanRegimes.Before(f,72,0) is {Regime:"未预热",Through:null,Z:null}
            && ChanRegimes.Before(f,73,0) is {Regime:"震荡",Z:0} && ChanRegimes.Before(gap,boundary+2,0).Z==null,
            "行情需要前 73 根连续收盘，平价震荡，断点后重置");
        foreach(var side in new[]{1,-1})
        {
            // 先只动一次，恰好触发 ±1 临界。本柱价格反向跳动，不得影响背景值。
            var path=bars[..74];
            for(int i=1;i<74;i++)
            {
                int level=100+(i==73?-30:1)*side;
                path[i]=new(path[i].Time,level,level,level,level,0);
            }
            var bg=ChanRegimes.Before(new TimeFrame(f.Market,5,path),73,19);
            Check(bg.Z==side && bg.Regime==(side>0?"上行":"下行") && bg.Through==path[73].Time &&
                bg.At==bg.Through+W && bg.Key==19,"行情阈值、时点或方向错误");
        }
        // 第一周包含 300 根预热及六根跟踪，不足整周。在第 53 个完整周界才能使用双段。
        int ready=53*7*288;
        var longBars=Enumerable.Range(0,ready+3)
            .Select(i=>new PriceBar(start+(i-1)*W,100,101,99,100,0)).ToArray();
        var halves=new ChanPriceModel(new TimeFrame(f.Market,5,longBars),withSplit:true);
        Check(halves.Read(ready-1) is {Split:null} &&
            halves.Read(ready) is {Split:{Earlier:0,Later:0,Annual:0,Both:false}},"双段必须满 52 个标签周，平价不得标同向");
        var lost=new ChanPriceModel(new TimeFrame(f.Market,5,[..longBars[..ready],longBars[^1]]),withSplit:true);
        Check(lost.Read(ready-1) is {Split:null} && lost.Read(ready)==null,"断点后不能跨段拟合");
        Check(new ChanPriceModel.SplitScore(-1,-.01,.1).Signed(-1).Both &&
              !new ChanPriceModel.SplitScore(.1,0,1).Both && !new ChanPriceModel.SplitScore(-.1,.3,1).Both,
              "买卖方向、分歧和零值");
        Console.WriteLine("PRICE_FIXTURES_OK");
    }

    internal static void Replay(FrameBook data)
    {
        var f=data.Frame(5);
        var sources=f.PriceSources;
        var watches=sources.Where(r=>r.Check?.Released==true).ToArray();
        Check(watches.Length==(data.Id.StartsWith("BTC-")?330:327),"锁定底本首报数");
        var check=ChanPriceAlerts.Trace(f).Where(x=>x.Released).ToDictionary(x=>
            (x.Reading.Signal.Id,x.Reading.Signal.FollowLevel));
        Check(check.Count==watches.Length && watches.All(w=>check[(w.Version.Signal.Id,w.Version.Signal.FollowLevel)]==w.Check),
            "单独回放和混合时钟的预判分数、首报完全一致");
        var book=ChanPriceView.Read(f,f.Bars[0].Time,data.End)!;
        var distinct=f.Structure.Marks(f.Bars[0].Time,data.End,false).Select(x=>x.ConfirmedAt).Distinct().ToArray();
        Check(distinct.Length>20 && distinct.SequenceEqual(f.Structure.PenCloses(f.Bars[0].Time,data.End)),
            "笔计时必须按可见的确认时间去重");
        foreach(long t in distinct.Skip(2).TakeLast(90))
        {
            long left=t-6*W;
            var expected=distinct.Where(x=>x<=left).TakeLast(1).Concat(distinct.Where(x=>x>left && x<t));
            Check(expected.SequenceEqual(f.Structure.PenCloses(left,t-1)) &&
                f.Structure.PenCloses(left,t).Last()==t,"左边界和当根确认前的笔计时");
        }
        var byEvent=ChanRegimes.Read(f,book)!.Rows;
        var weekly=ChanRegimes.Read(f,book)!.Prior;
        Check(weekly.Length==book.Notices.Count(n=>n.Quick) &&
            weekly.Any(x=>x.Later==null) && weekly.Any(x=>x.Earlier!=null) &&
            weekly.All(x=>x.WeekStart<=x.At && x.At<x.WeekStart+Week && x.At==book.Notices[x.Key].At &&
                book.Notices[x.Key].Quick && (x.Earlier==null || x.Later!=null)),
            "仅原快验有历史对照，满期前后和发报时钟");
        var point=weekly.Last(x=>x.Earlier!=null && x.Later!.Point.Total>0);
        var partFrame=new TimeFrame(f.Market,5,f.Bars[..(sources[point.Key].Index+1)]);
        var partLog=ChanPriceView.Read(partFrame,point.At-W,point.At);
        Check(ChanRegimes.Read(partFrame,partLog)!.Prior.Single(x=>x.Key==point.Key)==point &&
              ChanRegimes.Read(f,ChanPriceView.Read(f,point.At-W,point.At-1))!.Prior.All(x=>x.Key!=point.Key),
              "单次快验历史对照应在当时截断可复现，不能提前展示");
        var cutFrame=new TimeFrame(f.Market,5,[..f.Bars[..(sources[point.Key].Index-1000)],
            ..f.Bars[(sources[point.Key].Index-999)..]]);
        long interrupted=f.Bars[sources[point.Key].Index-999].Time;
        var postBreak=cutFrame.PriorExamples.OfType<PriorExample>().Where(v=>
            v.At>interrupted && v.At<interrupted+ChanPrior.Period).ToArray();
        Check(postBreak.Length>0 && postBreak.All(v=>v.Later==null && v.Earlier==null),
            "行情断点必须重建分段历史");
        Console.WriteLine($"{data.Id} 两段完整历史快验 {weekly.Count(x=>x.Earlier!=null)} 条，历史周界、截断、断点复核通过");
        Check(byEvent.Length==book.Notices.Length && byEvent.Zip(book.Notices).All(x=>
            x.First.At==x.Second.At && x.First.Key==x.Second.Key &&
            (x.First.Through==x.First.At-W || x.First.Z==null)),"背景与发报必须逐条配对");
        var delayed=byEvent.Where(x=>x.PriorTurn!=null).ToArray();
        var turns=ChanAlerts.Trace(f).Select(x=>x.Reading)
            .Where(r=>r.Eligible && r.Turn.Opposite)
            .GroupBy(r=>(r.Signal.Id,r.Signal.FollowLevel,r.Source.Version))
            .ToDictionary(g=>g.Key,g=>g.Min(r=>r.At));
        Check(delayed.Length>0 && book.Notices.Where(x=>x.Quick && x.Extension==false).All(x=>
            (byEvent[x.Key].PriorTurn??x.At)==turns[(x.Id,x.Follow,x.Version)]),
            "早于分型快验的形态须同版且当时存在");
        var turn=delayed[0];
        var turnFrame=new TimeFrame(f.Market,5,f.Bars[..(sources[turn.Key].Index+1)]);
        var truncated=ChanPriceView.Read(turnFrame,turn.At-W,turn.At);
        Check(ChanRegimes.Read(turnFrame,truncated)!.Rows.Single(x=>x.Key==turn.Key)==turn &&
            ChanRegimes.Read(f,ChanPriceView.Read(f,turn.At-W,turn.At-1))!.Rows.All(x=>x.Key!=turn.Key),
            "截断后重新递推应复现快验当刻的行情和形态，收盘前不得提前出现");
        Console.WriteLine($"{data.Id} 行情 {byEvent.Length} 条，形态早于快验 {delayed.Length} 条");
        var dual=book.Notices.Where(x=>x.Split is not null).ToArray();
        bool btc=data.Id.StartsWith("BTC-");
        Check(dual.Length==(btc?270:260) && dual.Count(n=>n.Split!.Value.Both)==(btc?63:55) &&
            dual.All(n=>n.Formal && n.Ready && n.At==n.Seen && n.Trained<n.At && n.Origin==null &&
                n.Split==sources[n.Key].FormalScore!.Value.Split!.Value.Signed(n.Side)) &&
            dual.Any(n=>n.Split!.Value.Both && !n.Aligned) && dual.Any(n=>!n.Split!.Value.Both && n.Aligned),
            "双段仅在正式收盘独立判断，不由原分数代替");
        var sample=dual.First(n=>n.Split!.Value.Both);
        var partial=new TimeFrame(f.Market,5,f.Bars[..(sources[sample.Key].Index+1)]);
        var just=ChanPriceView.Read(partial,sample.At-W,sample.At)!;
        Check(just.Notices.Single(x=>x.Key==sample.Key)==sample &&
            just.Paths.All(x=>x.Key!=sample.Key) &&
            ChanPriceView.Read(f,sample.At-W,sample.At-1)!.Notices.All(x=>x.Key!=sample.Key),
            "正式双段截断后同柱同分，六根价格尚未出现");
        Console.WriteLine($"{data.Id} 双段正式可比 {dual.Length} 条，双段同向 {dual.Count(n=>n.Split!.Value.Both)} 条");
        var aligned=sources.First(r=>r.Formal && r.FormalScore?.Value*r.Version.Signal.Side>0);
        long confirmed=aligned.Version.ObservedAt;
        var known=ChanPriceView.Read(f,confirmed-W,confirmed)!;
        var a=known.Notices.Single(n=>n.Key==Array.IndexOf(sources,aligned));
        Check(a.Formal && a.Aligned && a.Seen==confirmed && a.At==confirmed && a.Score>0 &&
            a.Trained<confirmed && !a.Quick && !a.Watch && a.Origin==null &&
            !known.Paths.Any(p=>p.Key==a.Key) && !known.Outcomes.Any(o=>o.Key==a.Key) &&
            !ChanPriceView.Read(f,confirmed-W,confirmed-1)!.Notices.Any(n=>n.Key==a.Key),
            "正式同向仅在确认当柱独立打分，不能回填给预判或提前给出价格结果");
        var first=sources.Where(r=>r.Quick).ToDictionary(
            r=>(r.Version.Signal.Id,r.Version.Signal.FollowLevel));
        var notified=new HashSet<(string,int)>();
        foreach(var r in watches)
        {
            var c=r.Check!.Value;
            var b=c.Reading;
            var key=(b.Signal.Id,b.Signal.FollowLevel);
            var q=first[key];
            long weekStart=(b.At+3*86_400_000L)/Week*Week-3*86_400_000L;
            Check(notified.Add(key) && b.Quick && c.Score>0 && c.Clearance>=.25 && c.Samples>0 &&
                c.TrainedThrough==weekStart-W && c.At==f.Bars[r.Index].Time+W &&
                c.QuickAt==f.Bars[q.Index].Time+W && c.QuickVersion==q.Version.Version &&
                c.QuickAt<=c.At && r.Quick==c.Immediate && b.Source==r.Version &&
                f.Structure.Pending(c.At).Contains(r.Version) && f.Structure.Outcome(r.Version,c.At).At==null,
                "实际在途、周界、首报唯一或快验溯源");
        }
        var late=watches.First(r=>!r.Quick && r.Version.Version>1);
        var failed=watches.First(r=>f.Structure.Outcome(r.Version,data.End).Status=="撤销");
        var hit=watches.First(r=>r.Quick && f.Structure.Outcome(r.Version,data.End).Status=="原极值确认");
        foreach(var src in new[]{late,failed,hit})
        {
            var c=src.Check!.Value;
            var z=f.Structure.Outcome(src.Version,c.At+48*W);
            int key=Array.IndexOf(sources,src);
            long[] steps=[-1,0,1,5,6,47,48];
            foreach(long through in steps.Select(n=>c.At+n*W).Concat(z.At is long t?[t-W,t]:Array.Empty<long>()).Distinct())
            {
                var v=ChanPriceView.Read(f,c.At-12*W,through)!;
                Check(v.Notices.All(x=>x.At<=through && x.Seen<=x.At) &&
                    v.Outcomes.All(x=>x.At<=through) && v.Paths.All(x=>x.At<=through),"回放不能提前显示结果");
                Check(v.Notices.Any(x=>x.Key==key && x.Watch && x.Ready && x.Version==src.Version.Version &&
                    x.Origin==c.QuickAt && x.OriginVersion==c.QuickVersion && x.Trained==c.TrainedThrough)==(through>=c.At),
                    "发报在本根收盘生效，不回填前版");
                Check(v.Outcomes.Any(x=>x.Key==key && x.At==z.At && x.Status==z.Status)==(through>=z.At),
                    "仅在处置时揭晓原极值结果");
                decimal entry=f.Bars[src.Index+1].Open,end=f.Bars[src.Index+6].Close;
                Check(v.Paths.Any(x=>x.Key==key && x.Entry==entry && x.Finish==end && x.At==c.At+6*W &&
                    x.Move==(end/entry-1)*src.Version.Signal.Side)==(through>=c.At+6*W),"第六根准时揭晓次开方向");
            }
        }
        // 独立物理截断。选择一次修订后的延后观察，避免每个时刻都全量重估。
        var prefix=new TimeFrame(f.Market,5,f.Bars[..(late.Index+1)]);
        Check(prefix.PriceSources.SequenceEqual(sources.TakeWhile(x=>x.Index<=late.Index)),
            "截断后整段时钟与分数不变");
        var gap=new TimeFrame(f.Market,5,[..f.Bars[..(hit.Index+1)],..f.Bars[(hit.Index+2)..(hit.Index+52)]]);
        long at=hit.Check!.Value.At;
        var g=ChanPriceView.Read(gap,at-W,at+50*W)!;
        int index=Array.IndexOf(sources,hit);
        Check(!g.Paths.Any(x=>x.Key==index) && g.Outcomes.Any(x=>x.Key==index &&
            x.At==at+2*W && x.Reason=="行情断点"),"首根缺失不得跨缺口计价");
        MinuteReplay(data);
        EdgeReplay(data);
        Console.WriteLine($"{data.Id} 方向观察 {watches.Length} 条首报、修订截断、六根时钟及缺口核验通过");
    }

    static void EdgeReplay(FrameBook market)
    {
        const long M=60_000;
        var all=market.EdgeClocks;
        var bars=market.Minutes;
        var frame=market.Frame(5);
        var unique=new HashSet<(string,int)>();
        var checks=0;
        foreach(var x in all)
        {
            var r=x.Main;
            var s=r.Signal;
            Check(unique.Add((s.Id,s.FollowLevel)) && x.First.At<=r.At && r.At<=x.At && x.At<r.At+W &&
                x.At==bars[x.MinuteIndex].Time+M && r.Source.ObservedAt<=r.At &&
                frame.Structure.Outcome(r.Source,x.At).At==null,
                "收盘越界每个编号仅一次且必须在当时可见");
            Check(x.First.Selected || x.Action=="原生分型" && x.First.At==x.At,"原分型不能因分钟条件改变");
            if(x.Action!="分钟收破")
            {
                Check(x.At==r.At && x.Action is "原生分型" or "延伸后分型" or "重新达标","未收破必须走主钟");
                continue;
            }
            var buy=s.Side>0;
            var from=market.Cut(r.At);
            Check(x.At>r.At && r.Selected && r.Turn.Clearance>0 &&
                r.Source.Version==x.First.Source.Version && r.Signal.Price==x.First.Signal.Price &&
                r.Signal.ExtremeTime==x.First.Signal.ExtremeTime,"收破只能用有效的同版精选延伸");
            for(int j=from;j<=x.MinuteIndex;j++)
            {
                var b=bars[j];
                Check(b.Time==r.At+(j-from)*M &&
                    (buy ? b.High<r.Turn.StandardHigh && b.Low>s.Price :
                            b.Low>r.Turn.StandardLow && b.High<s.Price) &&
                    (buy ? b.Close<r.Turn.StandardLow : b.Close>r.Turn.StandardHigh)==(j==x.MinuteIndex),
                    "只在首个严格收破且未触及守位的分钟发报");
            }
            checks++;
        }
        Check(checks>0,"无可核验的分钟收破");
        var sample=all.First(c=>c.At%W!=0 && c.At>market.Begin+14*86_400_000 && c.At+240*M<market.End);
        long at=sample.At,left=at-6*W;
        int cut=sample.MinuteIndex;
        var shortBook=new FrameBook(market.Id,bars[..(cut+1)]);
        var tape=ChanMinuteTiming.Tape(market,left,at);
        var early=ChanMinuteTiming.Tape(shortBook,left,at).Edge;
        var current=tape.Edge;
        Check(early.Version=="chan-edge-1.0" && early.Notices.SequenceEqual(current.Notices) &&
              early.Paths.SequenceEqual(current.Paths) && early.Delayed.SequenceEqual(current.Delayed) &&
              early.Outcomes.SequenceEqual(current.Outcomes),"收破时点截断后一分钟结果一致");
        Check(!current.Notices.Select(n=>n.Key).Intersect(tape.Clock.Notices.Select(n=>n.Key)).Any(),
            "分钟反转和收盘越界的结果不能串号");
        var record=early.Notices.Single(r=>r.At==at && r.Id==sample.Main.Signal.Id &&
            r.Follow==sample.Main.Signal.FollowLevel);
        Check(record.Plan=="edge" && record.StandardHigh==sample.Main.Turn.StandardHigh &&
            record.StandardLow==sample.Main.Turn.StandardLow,"越界只用上个完整主钟的尾柱");
        foreach(int offset in new[]{-1,0,1,29,30,31,32,33})
        {
            var end=at+offset*M;
            var log=ChanMinuteTiming.ReadEdge(market,left,end);
            var k=record.Key;
            Check(log.Notices.Any(r=>r.Key==k)==(offset>=0) && log.Outcomes.All(r=>r.At<=end) &&
                  log.Paths.Any(r=>r.Key==k && r.At==at+30*M && r.Entry==bars[cut+1].Open &&
                      r.Finish==bars[cut+30].Close)==(offset>=30) &&
                  log.Delayed.Any(r=>r.Key==k && r.At==at+32*M && r.Entry==bars[cut+3].Open &&
                      r.Finish==bars[cut+32].Close)==(offset>=32),"越界主钟、发报和取价不能提前显示");
        }
        var gap=new FrameBook(market.Id,[..bars[..(cut+1)],..bars[(cut+2)..(cut+70)]]);
        var after=ChanMinuteTiming.ReadEdge(gap,left,at+60*M);
        Check(after.Notices.Contains(record) && !after.Paths.Any(x=>x.Key==record.Key) &&
             !after.Delayed.Any(x=>x.Key==record.Key),"越界后缺一分仍保留首报且不跨缺口计价");
        Console.WriteLine($"{market.Id} 收盘越界 {all.Length} 条，柱内 {checks} 条，截断、时钟及缺口核验通过");
    }

    static void MinuteReplay(FrameBook market)
    {
        const long M=60000;
        var clocks=market.MinuteClocks;
        var minutes=market.Minutes;
        var slots=new HashSet<(string,int)>();
        long last=0;
        foreach(var c in clocks)
        {
            var first=c.First;
            var x=c.Main;
            var s=x.Signal;
            Check(c.At>=last && slots.Add((s.Id,s.FollowLevel)) && c.At>=first.At &&
                c.At==minutes[c.MinuteIndex].Time+M && x.At<=c.At && c.At<x.At+W &&
                first.Signal.Id==s.Id && first.Signal.FollowLevel==s.FollowLevel &&
                market.Frame(5).Structure.Outcome(x.Source,c.At).At==null,"分钟首报须在原版可见期间且每号一次");
            Check(first.Selected || c.At==first.At && c.Action=="原生分型","原生分型不能推迟");
            if(c.Action=="分钟反转")
            {
                var h=minutes[c.MinuteIndex];
                var p=minutes[c.MinuteIndex-1];
                var seq=minutes[(market.Cut(c.First.At)-1)..c.MinuteIndex];
                decimal peak=s.Side>0?seq.Max(b=>b.High):seq.Min(b=>b.Low);
                decimal edge=s.Side>0?p.Low:p.High;
                Check(c.Peak==peak && c.Edge==edge &&
                    (s.Side>0?h.High<peak && h.Close<edge:h.Low>peak && h.Close>edge) &&
                    (double)((peak-h.Close)*s.Side*2)>=market.Frame(5).Indicators[first.Index].ATR,
                    "分钟反转的峰值、前沿和幅度只能来自已收分钟");
            }
            last=c.At;
        }
        var z=clocks.First(c=>c.At%W!=0 && c.At>market.Begin+14*86_400_000 && c.At+W*8<market.End);
        var cut=z.MinuteIndex;
        long t=z.At;
        var clipped=new FrameBook(market.Id,minutes[..(cut+1)]);
        static object Key(MinuteClock c)=>new { c.At,c.Action,c.Main.Signal.Id,c.Main.Signal.FollowLevel,
            c.Main.Source.Version,c.Main.Signal.Price,c.Main.Signal.ExtremeTime,c.Peak,c.Edge,c.MinuteIndex };
        Check(clipped.MinuteClocks.Select(Key).SequenceEqual(clocks.Where(c=>c.At<=t).Select(Key)),
            "截在一分钟，尚未结束的五分柱不能改变早报");
        var interrupted=new FrameBook(market.Id,[..minutes[..(cut+1)],..minutes[(cut+2)..(cut+77)]]);
        MinuteLog Read(FrameBook data,long end)
        {
            var frame=data.Frame(5);
            long start=t-5*W;
            return ChanMinuteTiming.Read(data,start,end,ChanPriceView.Read(frame,start,end),ChanTiming.Read(frame,start,end))!;
        }
        var trueAt=Read(market,t);
        int key=trueAt.Notices.Single(r=>r.At==t && r.Id==z.Main.Signal.Id && r.Follow==z.Main.Signal.FollowLevel).Key;
        var firstMinute=new FrameBook(market.Id,minutes[..1]);
        var emptyTape=ChanMinuteTiming.Tape(firstMinute,firstMinute.Begin,firstMinute.End);
        Check(emptyTape.Early.Length==0 && emptyTape.Clock.Notices.Length==0,"首个主柱前一分钟图不能有五分钟记录");
        var before=ChanMinuteTiming.Tape(market,t-5*W,t-M);
        var early=before.Early.Single(r=>r.Id==z.First.Signal.Id && r.Follow==z.First.Signal.FollowLevel);
        Check(early.At==z.First.At && early.Close==market.Frame(5).Bars[z.First.Index].Close &&
            !before.Clock.Notices.Any(r=>r.Key==key),"一分钟图在反转前独立显示原快验");
        var fullTape=ChanMinuteTiming.Tape(market,t-5*W,t);
        var shortTape=ChanMinuteTiming.Tape(clipped,t-5*W,t);
        Check(fullTape.Clock.Notices.Single(r=>r.Key==key).EarlyRegime==early.Regime,
            "左侧跨窗仍保留原快验当时可见的行情，不能按分钟发报重新分组");
        Check(fullTape.Early.SequenceEqual(shortTape.Early) &&
            fullTape.Clock.Notices.SequenceEqual(shortTape.Clock.Notices) &&
            fullTape.Clock.Paths.SequenceEqual(shortTape.Clock.Paths) &&
            fullTape.Clock.Delayed.SequenceEqual(shortTape.Clock.Delayed) &&
            fullTape.Clock.Outcomes.SequenceEqual(shortTape.Clock.Outcomes),"一分钟图途中物理截断不能改变试算");
        foreach(int n in new[]{-1,0,1,29,30,31,32,33})
        {
            var log=Read(market,t+n*M);
            var tape=ChanMinuteTiming.Tape(market,t-5*W,t+n*M);
            var left=t-5*W-7*86_400_000L;
            var keys=tape.Clock.Notices.Select(r=>r.Key).ToHashSet();
            Check(tape.Early.All(r=>r.At>left && r.At<=t+n*M) &&
                tape.Clock.Notices.SequenceEqual(log.Notices.Where(r=>r.At>left)) &&
                tape.Clock.Outcomes.SequenceEqual(log.Outcomes.Where(r=>keys.Contains(r.Key))) &&
                tape.Clock.Paths.SequenceEqual(log.Paths.Where(r=>keys.Contains(r.Key))) &&
                tape.Clock.Delayed.SequenceEqual(log.Delayed.Where(r=>keys.Contains(r.Key))),
                "一分钟图只显示截至当前分钟的同一记录和结局");
            Check(log.Notices.Any(r=>r.Key==key)==(n>=0) &&
                log.Paths.Any(r=>r.Key==key && r.At==t+30*M && r.Entry==minutes[cut+1].Open &&
                    r.Finish==minutes[cut+30].Close)==(n>=30) &&
                log.Delayed.Any(r=>r.Key==key && r.At==t+32*M && r.Entry==minutes[cut+3].Open &&
                    r.Same==minutes[cut+30].Close && r.Finish==minutes[cut+32].Close)==(n>=32) &&
                log.Outcomes.All(r=>r.At<=t+n*M),"分钟顺向与延迟取价须严格按各自收盘揭晓");
        }
        var gap=Read(interrupted,t+60*M);
        Check(gap.Notices.Any(r=>r.Key==key && r.At==t) && !gap.Paths.Any(r=>r.Key==key) &&
            !gap.Delayed.Any(r=>r.Key==key),"次分缺失不能跨缺口计价或撤掉先前已发记录");
        Console.WriteLine($"{market.Id} 分钟时钟 {clocks.Length} 条，途中截断、触发、定价、缺口核验通过");
    }
}

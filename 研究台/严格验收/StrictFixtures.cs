using MarketSync;

internal static class StrictFixtures
{
    const long M=Candle.Minute;
    const long Start=1577836800000;
    const int Length=2940;
    static void Check(bool ok,string name)
    {
        if(!ok)throw new InvalidDataException("严格成交边界不符 "+name);
    }
    static PriceBar Bar(int i,decimal price=10000m,decimal volume=100m)=>
        new(Start+(i-60L)*M,price,price,price,price,volume);

    static (Run Run,MatchStats Stats) Case(StrictStrategy plan,Action<PriceBar[]> mutate,
        int hold=5,bool passive=false,string code="same",int first=12)
    {
        var b=Enumerable.Range(0,Length).Select(i=>Bar(i)).ToArray();
        var e=Enumerable.Range(0,Length).Select(i=>Bar(i,1000,500)).ToArray();
        mutate(b);
        var btc=new FrameBook("BTC-USDT-SWAP",[Bar(-1),..b]);
        var eth=new FrameBook("ETH-USDT-SWAP",[Bar(-1,1000,500),..e]);
        var s=new TwoClockStudy(btc,eth,new(Start+2*MarketArchive.Day,2,"all",code),default,null);
        var scenarios=new StrictInputs(btc,eth,s,plan,default);
        for(int k=0;k<2;k++){Array.Clear(scenarios.Long[k]);Array.Clear(scenarios.Quick[k]);}
        if(passive)
            scenarios.Quick[0][first]=new(5,0,9950,10050,.01m,.02m,hold,0,false,0,"双向报价");
        else scenarios.Long[0][first]=new(1,0,100,200,hold,"测试持仓",false);
        var sim=new StrictReplay(s,scenarios,plan,TwoClockStudy.Costs(code));
        var run=sim.Evaluate("test","离线测试","测试持仓",default);
        return (run,sim.Stats);
    }
    internal static void Run(StrictStrategy spec)
    {
        var bars=Enumerable.Range(0,90).Select(i=>Bar(i)).ToArray();
        var initial=new FrameBook("BTC-USDT-SWAP",bars);
        var more=new FrameBook(initial.Id,[Bar(-1),..bars]);
        var gap=new FrameBook(initial.Id,[Bar(-2),..bars]);
        string hash=more.Fingerprint(bars[70].Time,initial.Begin);
        Check(StrictInputs.HistoryHash(initial,initial.Begin,bars[70].Time)==hash,"缓存首分钟");
        Check(StrictInputs.HistoryHash(gap,initial.Begin,bars[70].Time)==hash,"缺口后首分钟");
        var plan=spec with {BudgetBp=945,SwingParts=6,FastParts=112};
        var plain=Case(plan,_=>{});
        var start=plain.Run.Trades.Single();
        Check(start.Entry==10002 && start.Exit==9998 && start.Net==-13*start.Quantity,"双边费用");
        Check(start.Quantity==.0133m && start.ExitAt==Start+5*M,"风险份数");
        Check(Case(plan,x=>x[60]=Bar(60,10000,0)).Run.Entries==0,"无量开单");
        Check(Case(plan,x=>x[60]=Bar(60,10000,.009m)).Stats.Unfilled==1,"不足一手");
        var small=Case(plan,x=>x[60]=Bar(60,10000,.13m));
        Check(small.Stats.Trimmed==1 && small.Run.Trades.Single().Quantity==.0013m &&
            small.Run.Trades[0].Execution!.ReservedLoss==start.Execution!.ReservedLoss,"先定数量再成交");
        var prior=Case(plan,x=>{for(int i=55;i<60;i++)x[i]=Bar(i,10000,.1m);});
        Check(prior.Run.Trades.Single().Quantity==.001m,"前五分钟量限制");
        var immediate=Case(plan,x=>x[60]=Bar(60) with {High=10500});
        Check(immediate.Run.Trades.Single().ExitAt==Start+5*M,"入场当分钟不止盈");
        var ambiguous=Case(plan,x=>x[61]=Bar(61) with {High=10500,Low=9700});
        Check(ambiguous.Run.Trades.Single().ExitReason=="止损","同分钟止损优先");
        var both=Case(plan,x=>x[60]=Bar(60) with {High=10100,Low=9900},passive:true);
        Check(both.Run.Trades.Single().ExitReason=="同分钟双向穿价","双向穿价");
        var delay=Case(plan,x=>x[60]=Bar(60) with {High=10100,Low=9900},passive:true,code:"delay");
        Check(delay.Run.Entries==0,"首分钟失效");
        var skip=Case(plan,x=>x[61]=Bar(61,9930) with {High=10100,Low=9900},passive:true,code:"stress-delay");
        Check(skip.Run.Entries==0,"延迟后跳过挂价");
        var partial=Case(plan,x=>
        {
            x[60]=Bar(60,10000,.13m) with {Low=9800};
            x[61]=Bar(61,10000,0);
            x[62]=Bar(62,10200,.04m);
            x[63]=Bar(63,9500,.09m);
        });
        var order=partial.Run.Trades.Single();var pieces=partial.Stats.Divided.Single().Pieces;
        Check(partial.Stats.Trimmed==1 && partial.Stats.Deferred==1 && partial.Stats.Pieces==2,"入场及余单");
        Check(pieces[0].Quantity==.0004m && pieces[1].Quantity==.0009m && pieces[0].Raw==order.Stop &&
            pieces[1].Raw==9500 && partial.Stats.MaxDelay==3 && order.ExitAt==Start+4*M,"分批退出不享受有利跳价");
        var timed=Case(plan,x=>{x[64]=Bar(64,10000,.04m);x[65]=Bar(65);});
        Check(timed.Run.Entries==1 && timed.Stats.Pieces==2 && timed.Stats.DeferredMinutes==1,"退出不重复计数");
        var final=Case(plan,_=>{},hold:5000);
        Check(final.Run.Trades.Single().ExitAt==Start+(Length-60-64)*M,"最后一小时退出缓冲");
        Check(Case(plan,_=>{},first:Length/5-12).Run.Entries==0,"期末不下新单");
        bool blocked=false;
        try{Case(plan,x=>{for(int i=Length-65;i<Length;i++)x[i]=Bar(i,10000,.00001m);},hold:5000);}
        catch(InvalidDataException ex)when(ex.Message.Contains("余量")){blocked=true;}
        Check(blocked,"期末余仓不得计赚");
        // Fill on the minute just before a proxy settlement; ensure the
        // quantity on the payment side of a deferred close is still charged.
        var during=Case(plan,x=>
        {
            x[539]=Bar(539,10000,.04m);
            x[540]=Bar(540,10000,.04m);
            x[541]=Bar(541);
        },hold:5,first:107);
        Check(during.Run.Trades.Single().Quantity==start.Quantity && during.Stats.Deferred==1,"延迟资金费基数");
        Console.WriteLine("STRICT_FIXTURES_OK");
    }
}

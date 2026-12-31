using static MarketSync.MarginPlan;

namespace MarketSync;

// The account starts flat. Indicator history extends across the requested
// start. Each j uses only bars whose end is no later than its own timestamp.
internal sealed class StrictInputs
{
    internal const int HistoryDays=105;
    internal readonly StrictQuote[][] Quick;
    internal readonly HorizonOrder[][] Long;
    internal readonly long From;
    internal readonly string BtcSha,EthSha;
    internal readonly RangeState.Change[] Regimes;
    const long M=Candle.Minute;

    static long Since(FrameBook btc,FrameBook eth,long warmup)
    {
        long first=Math.Max(btc.Begin,eth.Begin);
        long origin=(btc.Venue=="Binance"?1580515200000L:1577836800000L)-60*M;
        if(warmup>=origin)first=Math.Max(first,origin);
        foreach(var book in new[]{btc,eth})
            foreach(var hole in book.Gaps)
                if(hole.End<=warmup)first=Math.Max(first,hole.End);
        first=Math.Max(first,warmup-HistoryDays*MarketArchive.Day);
        return ((first+5*M-1)/(5*M))*(5*M);
    }

    // "from" is the first included minute, not necessarily the end of another
    // observed minute. A short local cache may begin here or resume after a gap.
    internal static string HistoryHash(FrameBook market,long from,long end)
    {
        if(from==market.Begin)return market.Fingerprint(end);
        if(market.Gaps.Any(g=>g.End==from))
            return new FrameBook(market.Id,market.MinuteRange(from,end),market.Venue).Fingerprint(end);
        return market.Fingerprint(end,from);
    }

    internal StrictInputs(FrameBook btc,FrameBook eth,TwoClockStudy local,StrictStrategy spec,CancellationToken cancel)
    {
        From=Since(btc,eth,local.Warmup);
        if(From>local.Warmup)throw new InvalidDataException("缺少完整预热行情");
        int skip=checked((int)((local.Warmup-From)/(5*M)));
        int size=local.Short[0].Bars.Length/5;
        string btcSha = null!, ethSha = null!;
        FiveMinuteStudy.Market[] full;
        RangeState state;
        SwingModel.Order[][] original;
        if(skip==0)
        {
            ParallelRun.Invoke(cancel,
                () => btcSha = HistoryHash(btc, From, local.End),
                () => ethSha = HistoryHash(eth, From, local.End));
            full=local.Short;state=local.State;original=local.Swing;
        }
        else
        {
            FiveMinuteStudy.Market btcPair = null!, ethPair = null!;
            ParallelRun.Invoke(cancel,
                () => btcSha = HistoryHash(btc, From, local.End),
                () => ethSha = HistoryHash(eth, From, local.End),
                () => btcPair = FiveMinuteStudy.Prepare("BTC", btc.MinuteRange(From, local.End), From + 60 * M, local.End),
                () => ethPair = FiveMinuteStudy.Prepare("ETH", eth.MinuteRange(From, local.End), From + 60 * M, local.End));
            var pair = new[] { btcPair, ethPair };
            cancel.ThrowIfCancellationRequested();
            full=CrossYearModel.Apply(pair,out state);original=SwingModel.Build(pair);
        }
        BtcSha=btcSha;EthSha=ethSha;
        var regimes=state.Changes.Where(x=>x.At>local.Start && x.At<local.End).ToList();
        regimes.Insert(0,new(local.Start,state[skip+12]));
        Regimes=[..regimes];
        if(full[0].Bars.Length!=(size+skip)*5)throw new InvalidDataException("预热和回放时钟不一致");
        Quick=[new StrictQuote[size],new StrictQuote[size]];
        Long=[new HorizonOrder[size],new HorizonOrder[size]];
        var sources=spec.Id=="priority"?PriorityFrames.Resolve(full):null;
        if(spec.WithSwingBase)
            for(int k=0;k<2;k++)
            for(int j=12;j<size;j++)
            {
                var s=original[k][j+skip];
                if(s.Side!=0)Long[k][j]=new(s.Side,s.Votes,SwingModel.StopBp,SwingModel.TargetBp,
                    SwingModel.HoldMinutes,"长线趋势",false);
                if(s.Side!=0 && sources!=null)Long[k][j]=PriorityCatalog.Original(k,sources[k][j+skip],Long[k][j]);
            }
        // Preserve declared priority across timeframes. Aggregate only aligned,
        // complete bars. Decide gets the historical window ending at this close.
        foreach(var rule in spec.Rules)
        {
            cancel.ThrowIfCancellationRequested();
            int k=rule.Coin,tf=rule.Frame,n=rule.Lookback;
            if(tf<=0 || tf%5!=0 || n<3 || k is not (0 or 1) || (n+2)*tf>HistoryDays*1440)
                throw new InvalidDataException("长线所需历史超出预热范围");
        }
        var tfs = spec.Rules.Select(r => r.Frame).Append(5).Distinct().ToArray();
        var aggResults = new PriceBar[tfs.Length * 2][];
        ParallelRun.For(0, tfs.Length * 2, cancel, idx =>
            aggResults[idx] = FrameBook.Aggregate(full[idx & 1].Bars, tfs[idx >> 1]));
        var blocks = new Dictionary<int, PriceBar[][]>(tfs.Length);
        for (int idx = 0; idx < tfs.Length; idx++)
            blocks[tfs[idx]] = [aggResults[idx * 2], aggResults[idx * 2 + 1]];
        var ruleHits = new List<(int Index, int Side)>?[spec.Rules.Length];
        ParallelRun.For(0, spec.Rules.Length, cancel, rIdx =>
        {
            var rule = spec.Rules[rIdx];
            int k = rule.Coin, tf = rule.Frame, n = rule.Lookback;
            var block = blocks[tf];
            List<(int Index, int Side)>? hits = null;
            for (int i = n; i < block[k].Length; i++)
            {
                if ((i & 2047) == 0) cancel.ThrowIfCancellationRequested();
                long at = block[k][i].Time + tf * M;
                int j = checked((int)((at - local.Warmup) / (5 * M)));
                if (j >= size) break;
                if (j < 12 || Long[k][j].Side != 0) continue;
                if (at != local.Short[k].Bars[5 * j].Time || block[k][i].Time != block[1 - k][i].Time)
                    throw new InvalidDataException("双币长线信号时钟不一致");
                int side = HorizonSignals.Decide(block[k].AsSpan(i - n, n + 1), block[1 - k].AsSpan(i - n, n + 1), rule);
                if (side != 0)
                {
                    hits ??= new();
                    hits.Add((j, side));
                }
            }
            if (hits != null) ruleHits[rIdx] = hits;
        });
        for (int rIdx = 0; rIdx < spec.Rules.Length; rIdx++)
        {
            var hits = ruleHits[rIdx];
            if (hits == null) continue;
            var rule = spec.Rules[rIdx];
            int k = rule.Coin, tf = rule.Frame;
            string label = $"{tf} 分钟{rule.Label}";
            foreach (var (j, side) in hits)
                if (Long[k][j].Side == 0)
                    Long[k][j] = new(side, 0, rule.StopBp, rule.TargetBp, rule.MaxMinutes, label, rule.Alternate);
        }
        var five=blocks[5];
        var flow=spec.Flow==null?null:new QuoteWindow(spec.Flow);
        if(spec.Flow!=null && spec.Flow.Length+RangeState.Count+12>HistoryDays*288)
            throw new InvalidDataException("报价所需历史超出预热范围");
        for(int u=12;u<size+skip;u++)
        {
            if(u%1024==0)cancel.ThrowIfCancellationRequested();
            int j=u-skip,t=u*5;
            if(j<12 && flow==null)continue;
            var ether=Base(full[1],1,u,state.At(u),spec,five);
            if(flow!=null)ether=flow.Next(ether,full[1].Bars.AsSpan(t-5,5),u);
            if(j<12)continue;
            Quick[1][j]=ether;
            Quick[0][j]=Opportunity(five[0].AsSpan(u-12,12),full[0].Bars,full[1].Bars,t,spec.Arms)
                ??Base(full[0],0,u,state.At(u),spec,five);
            if(spec.Id=="priority")
                for(int k=0;k<2;k++)
                    Quick[k][j]=PriorityCatalog.Widen(Quick[k][j],full[k].Bars[t-1].Close,Tick(k));
        }
    }

    // The old signal supplies the route, side and exit plan. Re-evaluate the
    // final distance with a single, explicit whole-bp rounding step. Decimal
    // divisions such as 12/19 must not change a half-bp tie.
    static decimal QuoteDistance(PriceBar[][] bars,int k,int j,int route,RangeState.Snapshot state)
    {
        decimal width=0,volume=0,shortWidth=0,otherWidth=0,otherVol=0;
        var x=bars[k];var peer=bars[1-k];var last=x[j-1];
        for(int i=j-12;i<j;i++)
        {
            decimal w=x[i].High-x[i].Low;
            width+=w;volume+=x[i].Volume;
            if(i>=j-3)shortWidth+=w;
            otherWidth+=peer[i].High-peer[i].Low;otherVol+=peer[i].Volume;
        }
        decimal activity=volume==0?0:12*last.Volume/volume;
        decimal move=width*10000/(12*last.Close);
        decimal refActivity=otherVol==0?0:12*peer[j-1].Volume/otherVol;
        decimal refWidth=otherWidth==0?1:12*(peer[j-1].High-peer[j-1].Low)/otherWidth;
        decimal scale=Math.Min(1,(12+move)/24);
        bool high=state.Elevated;
        decimal factor=route switch
        {
            1=>high?1:(1+activity)*Math.Min(1,(16+move)/32)*(move<14?.8m:1m)/2,
            2=>high?(1+move/25)/2:(1+refActivity+Math.Max(0,(width==0?0:4*shortWidth/width)-1))/2,
            3=>high?(3+activity)/4:(3*(3+activity)+4*move/25)*Math.Max(1,(45+move)/90)/16,
            4=>high?(1+refWidth)*(3+move/25)/8:(1+refWidth)*scale*scale/2,
            5=>high?1:(1+activity)/2,
            _=>throw new InvalidDataException("未识别的报价类型")
        };
        decimal slow=state.EthRange;
        decimal adjust=high?1:route==3?(slow<20?.85m:slow>28?1.2m:1m):route<3 && slow<20?.8m:1m;
        var rule=(high?CrossYearModel.ElevatedRules:CrossYearModel.Rules)[Math.Max(0,route-2)];
        decimal raw=rule.DistanceBp*Math.Clamp(factor,.75m,2m)*adjust;
        return decimal.Floor(raw+.50000000001m)/10000m;
    }

    static StrictQuote Base(FiveMinuteStudy.Market market,int k,int j,RangeState.Snapshot state,StrictStrategy spec,PriceBar[][] bars)
    {
        var raw=market.Signals[j];
        if(raw.Setup==null)return default;
        bool elevated=state.Elevated;
        int route=market.Routes?[j]??(k==0?5:1);
        decimal mid=market.Bars[j*5-1].Close,tick=Tick(k);
        decimal distance=QuoteDistance(bars,k,j,route,state);
        decimal bid=Round(mid*(1-distance),1,tick);
        decimal ask=Round(mid*(1+distance),-1,tick);
        if(route==3 && spec.Id=="strict")
        {
            decimal closer=decimal.Floor(mid*.0002m/tick)*tick;
            bid+=closer;ask-=closer;
            if(bid>=mid || ask<=mid)return default;
        }
        int tier=k==0?1:route==3 && elevated?4:route==2?3:2;
        int scale=k==0?spec.BtcDistance:tier==4?100:spec.EthDistance;
        if(scale>0)
        {
            bid=Round(mid+(bid-mid)*scale/100,1,tick);
            ask=Round(mid+(ask-mid)*scale/100,-1,tick);
        }
        int hold=Math.Min(raw.MaxMinutes,k==0?spec.BtcHold:spec.EthHold);
        if(route==3 && spec.Id=="strict")hold=Math.Min(hold,90);
        return new(route,raw.Direction,bid,ask,raw.Risk,raw.Target,hold,k==0?.004m:raw.ProtectAt,
            elevated,tier,raw.Setup);
    }

    static StrictQuote? Opportunity(ReadOnlySpan<PriceBar> x,PriceBar[] btc,PriceBar[] eth,int t,int arms)
    {
        if(arms==0)return null;
        decimal length=0,width=0,volume=0;
        for(int i=0;i<x.Length;i++)
        {
            width+=x[i].High-x[i].Low;
            volume+=x[i].Volume;
            if(i>0)length+=Math.Abs(x[i].Close-x[i-1].Close);
        }
        decimal mid=x[^1].Close;
        int prior=Math.Sign(x[^4].Close-x[0].Close);
        if(prior!=0 && Math.Abs(mid-x[0].Close)*2<length && 12*(x[^1].High-x[^1].Low)<width)
            return new(5,prior,Round(mid*.9915m,1,.1m),Round(mid*1.0085m,-1,.1m),.0175m,.028m,180,0,false,5,"区间回摆");
        if(arms<2)return null;
        int activity=Math.Sign(mid-btc[t-2].Close);
        int Relative(int i)=>Math.Sign(mid*eth[i].Close-eth[t-1].Close*btc[i].Close);
        if(activity!=0 && btc[t-1].Volume*40>volume && Relative(t-6)!=Relative(t-56))
            return new(5,activity,Round(mid*.994m,1,.1m),Round(mid*1.006m,-1,.1m),.024m,.032m,360,.0095m,false,5,"放量回摆");
        return null;
    }
}

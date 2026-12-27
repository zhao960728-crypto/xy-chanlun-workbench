namespace MarketSync;

// Signal parameters are compiled from the locked experiment. There is no
// calendar-year selector, order-book access or strategy fitting at runtime.
internal sealed record HorizonRule(int Coin,int Frame,int Lookback,int Signal,int Filter,
    int StopBp,int TargetBp,int MaxMinutes,bool Alternate=false)
{
    public string Label=>Signal switch
    {
        0=>"通道突破",1=>"收回通道",2=>"顺势穿均线",3=>"均线再启动",4=>"外包线",
        5=>"连续同向",6=>"收窄后突破",7=>"放大振幅",8=>"跟随另一币突破",9=>"同向回调",
        10=>"回调后恢复",11=>"冲高回落",12=>"区间延伸",13=>"末端反转",14=>"逆向突破",15=>"区间强势",
        _=>throw new InvalidDataException("长线信号未登记")
    };
}
internal sealed record FastAdjustment(int Route,int CloserBp,int MaxMinutes,int ProtectBp);
internal sealed record GrowthSpec(string Id,string Name,MarginPlan Plan,HorizonRule[] Rules,FastAdjustment[] Adjustments,
    MarginPlan? Alternate=null,bool AlternateBase=false)
{
    internal FastAdjustment? Adjustment(int route)=>Array.Find(Adjustments,x=>x.Route==route);
}
internal readonly record struct HorizonOrder(int Side,int Votes,int StopBp,int TargetBp,int MaxMinutes,string Label,bool Alternate);

internal static class HorizonSignals
{
    internal static HorizonOrder[][] Build(TwoClockStudy study,GrowthSpec model,CancellationToken cancel)
    {
        var pair=study.Short;
        int count=pair[0].Bars.Length/5;
        var orders=new[]{new HorizonOrder[count],new HorizonOrder[count]};
        for(int k=0;k<2;k++)
        for(int j=12;j<count;j++)
        {
            var old=study.Swing[k][j];
            if(old.Side!=0)
                orders[k][j]=new(old.Side,old.Votes,SwingModel.StopBp,SwingModel.TargetBp,
                    SwingModel.HoldMinutes,"长线趋势",model.AlternateBase);
        }
        // Priority is by declared order. Do not reorder by timescale or realized outcome.
        var cache=new Dictionary<int,PriceBar[][]>();
        long origin=pair[0].Bars[0].Time;
        foreach(var rule in model.Rules)
        {
            cancel.ThrowIfCancellationRequested();
            int k=rule.Coin,tf=rule.Frame,n=rule.Lookback;
            if(tf%5!=0 || tf<=0 || n<3 || k is not (0 or 1))
                throw new InvalidDataException("长线周期或样本数量无效");
            if(!cache.TryGetValue(tf,out var block))
                cache[tf]=block=pair.Select(x=>FrameBook.Aggregate(x.Bars,tf)).ToArray();
            if(block[k].Length!=block[1-k].Length)throw new InvalidDataException("双币整周期不同步");
            var asset=block[k];var peer=block[1-k];
            for(int i=n;i<asset.Length;i++)
            {
                if(i%1024==0)cancel.ThrowIfCancellationRequested();
                long at=asset[i].Time+tf*Candle.Minute;
                int j=checked((int)((at-origin)/(5*Candle.Minute)));
                if(j>=count)break;
                if(j<12 || orders[k][j].Side!=0)continue;
                if(peer[i].Time!=asset[i].Time || at!=pair[k].Bars[5*j].Time)
                    throw new InvalidDataException("信号必须在本轮完整收盘后决策");
                int d=Decide(asset.AsSpan(i-n,n+1),peer.AsSpan(i-n,n+1),rule);
                if(d!=0)orders[k][j]=new(d,0,rule.StopBp,rule.TargetBp,rule.MaxMinutes,
                    $"{tf} 分钟{rule.Label}",rule.Alternate);
            }
        }
        return orders;
    }

    // Each slice ends in a completed bar, immediately before the order window.
    // The preceding channel never includes that bar. Use decimal products for
    // all strict boundaries so a price resting on a line is not a breakout.
    internal static int Decide(ReadOnlySpan<PriceBar> x,ReadOnlySpan<PriceBar> y,HorizonRule rule)
    {
        int n=rule.Lookback,small=Math.Max(2,n/4);
        if(x.Length!=n+1 || y.Length!=n+1 || n<3)throw new ArgumentException("观察窗口长度无效");
        ref readonly var bar=ref x[n];
        decimal high=x[0].High,low=x[0].Low,otherHigh=y[0].High,otherLow=y[0].Low;
        decimal shortHigh=x[n-small].High,shortLow=x[n-small].Low;
        decimal sum=0,subset=0,width=0,volume=0;
        for(int i=0;i<n;i++)
        {
            ref readonly var a=ref x[i];
            high=Math.Max(high,a.High);low=Math.Min(low,a.Low);
            otherHigh=Math.Max(otherHigh,y[i].High);otherLow=Math.Min(otherLow,y[i].Low);
            sum+=a.Close;width+=a.High-a.Low;volume+=a.Volume;
            if(i<n-small)continue;
            shortHigh=Math.Max(shortHigh,a.High);shortLow=Math.Min(shortLow,a.Low);
            subset+=a.Close;
        }
        decimal size=bar.High-bar.Low,range=high-low;
        if(range<=0 || size<=0 || otherHigh<=otherLow)return 0;
        decimal c=bar.Close,prior=x[n-1].Close,peer=y[n].Close,pp=y[n-1].Close;
        int rel=Math.Sign(c*y[0].Close-peer*x[0].Close),impulse=Math.Sign(c*pp-peer*prior);
        int side=Math.Sign(c-prior),path=Math.Sign(c-x[0].Close),other=Math.Sign(peer-y[0].Close);
        int ps=Math.Sign(peer-pp),recent=Math.Sign(prior-x[n-small].Close),body=Math.Sign(c-bar.Open);
        int outside=c>high?1:c<low?-1:0;
        int partner=peer>otherHigh?1:peer<otherLow?-1:0;
        int strong=4*(c-bar.Low)>3*size?1:4*(c-bar.Low)<size?-1:0;
        int extreme=5*(c-low)>4*range?1:5*(c-low)<range?-1:0;
        int cross=c*n>sum && prior*n<sum?1:c*n<sum && prior*n>sum?-1:0;
        bool middle=4*(c-low)>range && 4*(c-low)<3*range;
        bool reversal=prior*small<subset && subset<c*small || prior*small>subset && subset>c*small;
        bool large=4*size*n>7*Math.Max(.0000001m*n,width);
        int signal=rule.Signal switch
        {
            0=>outside,
            1=>bar.Low<low && c>low && c>bar.Open?1:bar.High>high && c<high && c<bar.Open?-1:0,
            2=>cross==path?cross:0,
            3=>reversal && side==path && path==Math.Sign(subset*n-sum*small)?side:0,
            4=>bar.High>x[n-1].High && bar.Low<x[n-1].Low && body==strong?strong:0,
            5=>side==body && side==extreme && side==Math.Sign(prior-x[n-2].Close)?side:0,
            6=>20*(shortHigh-shortLow)<11*range?outside:0,
            7=>large && body==side?side:0,
            8=>partner!=outside?partner:0,
            9=>path==other && side==-path && middle && recent==path?path:0,
            10=>path*recent<0 && side==path && strong==path && middle?path:0,
            11=>large && body==side?-side:0,
            12=>body!=strong?0:bar.High>high && x[n-1].High==high && c>prior?1:
                bar.Low<low && x[n-1].Low==low && c<prior?-1:0,
            13=>extreme==path && side==-path && body==strong?strong:0,
            14=>-outside,
            15=>extreme==side && side==body?side:0,
            _=>throw new InvalidDataException("长线信号无效")
        };
        if(signal==0)return 0;
        decimal v=n*bar.Volume;
        volume=Math.Max(.0000001m*n,volume);
        width=Math.Max(.0000001m*n,width);
        bool accept=rule.Filter switch
        {
            0=>true,1=>other==signal,2=>rel==signal,3=>other==signal && rel==signal,
            4=>2*v>=3*volume,5=>v<volume,6=>rel!=signal,7=>impulse==signal,
            8=>ps==signal && rel!=signal,9=>side==signal && strong==signal,
            10=>size*n>width && v>volume && ps==signal,11=>size*n<=width && v<=volume,
            _=>throw new InvalidDataException("长线条件无效")
        };
        return accept?signal:0;
    }
}

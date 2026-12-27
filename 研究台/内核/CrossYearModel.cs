namespace MarketSync;

// The short-term model knows only closed market observations. Allocation lives in MarginPlan.
internal static class CrossYearModel
{
    internal const string Version="XY-R2.2.0-50x";
    internal const string Name="BTC + ETH 长短线";
    internal const string Short="五分钟三路限价与长周期趋势共用 100 U。按入场前止损风险确定手数，模拟 50 倍全仓。";
    internal sealed record Rule(string Symbol,string Setup,int DistanceBp,int StopBp,int TargetBp,
        int MaxMinutes,int ProtectBp,string Filter);
    internal static IReadOnlyList<Rule> Rules {get;}=Array.AsReadOnly(new Rule[]
    {
        new("ETH",FiveMinuteSignals.Reversal,52,275,215,180,50,"双币均幅比超过 1.5 时用反向动量，其余用区间反转。ETH 慢均幅低于 20 bp 时距离乘 0.8"),
        new("ETH",FiveMinuteSignals.Pullback,19,180,315,240,60,"跟随原趋势。ETH 慢均幅低于 20 bp 时距离乘 0.85，超过 28 bp 时乘 1.2，超过 25 bp 时止损缩至 75%"),
        new("ETH",FiveMinuteSignals.Breakout,38,205,300,300,0,"55 分钟涨跌幅绝对值超过 150 bp 或双币均幅比超过 1.45"),
        new("BTC",FiveMinuteSignals.Reversal,24,155,350,480,0,"ETH 慢均幅低于 20 bp、双币均幅比低于 1 或 BTC 前一日每分钟均量超过 200 枚")
    });
    internal static IReadOnlyList<Rule> ElevatedRules {get;}=Array.AsReadOnly(new Rule[]
    {
        new("ETH",FiveMinuteSignals.Reversal,45,205,290,330,100,"均幅超过 25 bp 时用反向动量，其余跟随 55 分钟方向"),
        new("ETH",FiveMinuteSignals.Pullback,55,150,315,240,85,"均幅超过 20 bp"),
        new("ETH",FiveMinuteSignals.Breakout,30,230,265,300,0,"BTC 最近 15 分钟涨跌幅绝对值超过 75 bp"),
        new("BTC",FiveMinuteSignals.Reversal,32,120,330,720,0,"BTC 前一日每分钟均量超过 50 枚")
    });
    static string Describe(IReadOnlyList<Rule> rules)=>string.Join("",rules.Select(r=>
        $"{r.Symbol} {r.Setup}。{r.Filter}。基准距离 {r.DistanceBp} bp，止损 {r.StopBp} bp，止盈 {r.TargetBp} bp，最多 {r.MaxMinutes} 分钟。"+
        (r.ProtectBp==0?"":$"分钟收盘浮盈达到 {r.ProtectBp} bp 后，从下一分钟起将止损移到盈利 15 bp。")));

    internal static string Description=>
        "短线按震荡反转、趋势回调、放量突破依次判断。使用此前 12 根已收五分钟线和最后一根已收分钟线。"+
        $"从首次决策起记录每根五分钟线高低差与其收盘价之比。最近 {RangeState.Days} 天的均值称为慢均幅，BTC 慢均幅超过 {RangeState.ThresholdBp} bp 即进入高波动状态。"+
        "观察不足时用已有记录。仅改变之后的报价。均幅为最近 12 根高低差的均值除以末根收盘价，双币均幅比为 ETH 均幅除以 BTC 均幅。"+
        "量比和幅比为末根成交量和高低差相对过去 12 根均值的倍数。涨跌幅以本根收盘价作分母。1 bp 为 0.01%。"+
        "ETH 反转依量比、相对振幅和 15 分钟动量报价。回调检查双币同步性或收盘位置。突破限制 15 分钟幅比，常态双向报价。"+
        "BTC 的 15 和 55 分钟相对 ETH 的涨跌方向须相反，随后按 BTC 自身 15 分钟涨跌的方向报价。"+
        "基准距离的系数先限制到 0.75 至 2，再乘市场状态调整系数，按整 bp 四舍五入。双边互斥。"+
        "常态条件。"+Describe(Rules)+"高波动条件。"+Describe(ElevatedRules);

    internal static FiveMinuteStudy.Market[] Apply(FiveMinuteStudy.Market[] markets)=>Apply(markets,out _);

    internal static FiveMinuteStudy.Market[] Apply(FiveMinuteStudy.Market[] markets,out RangeState state)
    {
        if(markets.Length!=2 || markets[0].Symbol!="BTC" || markets[1].Symbol!="ETH")
            throw new ArgumentException("需要按 BTC、ETH 顺序提供双币分钟线");
        int count=markets[0].Bars.Length;
        if(count<65 || count%5!=0 || markets[1].Bars.Length!=count)
            throw new InvalidDataException("双币分钟线长度不一致或预热不足");
        long start=markets[0].Bars[0].Time;
        for(int i=0;i<count;i++)
            if(markets[0].Bars[i].Time!=start+i*Candle.Minute || markets[1].Bars[i].Time!=markets[0].Bars[i].Time)
                throw new InvalidDataException("双币分钟线未同步或不连续");
        var bars=markets.Select(m=>FrameBook.Aggregate(m.Bars,5)).ToArray();
        state=new(bars[0],bars[1]);
        var result=new FiveMinuteStudy.Market[2];
        for(int k=0;k<2;k++)
        {
            var m=markets[k];
            if(m.Signals.Length!=count/5 || bars[k].Length!=count/5)
                throw new InvalidDataException("信号和分钟线未对齐");
            var signals=new FiveMinuteSignals.Signal[m.Signals.Length];
            var routes=new byte[signals.Length];
            for(int i=12;i<signals.Length;i++)
            {
                var original=m.Signals[i];
                if(original.Setup!=null)
                    signals[i]=Quote(m.Symbol,original,bars[k].AsSpan(i-12,12),
                        bars[1-k].AsSpan(i-12,12),m.Bars[5*i-1],state.At(i),out routes[i]);
            }
            result[k]=m with {Signals=signals,Routes=routes};
        }
        return result;
    }

    static decimal Width(PriceBar b)=>b.High-b.Low;
    static decimal Sum(ReadOnlySpan<PriceBar> bars,bool volume)
    {
        decimal value=0;
        foreach(ref readonly var bar in bars)value+=volume?bar.Volume:Width(bar);
        return value;
    }
    static (decimal High,decimal Low) Bounds(ReadOnlySpan<PriceBar> bars)
    {
        decimal high=bars[0].High,low=bars[0].Low;
        foreach(ref readonly var b in bars){high=Math.Max(high,b.High);low=Math.Min(low,b.Low);}
        return (high,low);
    }
    static bool Filter(ref int side,bool bid,bool ask)
    {
        if(side>0)return bid;
        if(side<0)return ask;
        if(bid!=ask)side=bid?1:-1;
        return bid||ask;
    }

    internal static FiveMinuteSignals.Signal Quote(string symbol,FiveMinuteSignals.Signal original,
        ReadOnlySpan<PriceBar> bars,ReadOnlySpan<PriceBar> other,PriceBar minute,
        RangeState.Snapshot state,out byte route)
    {
        route=0;
        bool elevated=state.Elevated;
        var rules=elevated?ElevatedRules:Rules;
        var last=bars[^1];
        decimal close=last.Close,move=close-bars[^4].Close,peer=other[^1].Close;
        int side=original.Direction;
        decimal vol=Sum(bars,true),width=Sum(bars,false),refWidth=Sum(other,false);
        decimal avg=width*10000/(12*close),peerAvg=refWidth*10000/(12*peer);
        decimal ratio=symbol=="BTC"?peerAvg/Math.Max(.00000001m,avg):avg/Math.Max(.00000001m,peerAvg);
        decimal lastVol=vol==0?0:12*last.Volume/vol;
        decimal minuteTilt=2*close-minute.High-minute.Low;
        decimal slow=state.EthRange;
        decimal factor=1,adjust=1,stopFactor=1;
        Rule rule;
        byte code;
        if(symbol=="BTC")
        {
            if(original.Setup!=FiveMinuteSignals.Reversal)return default;
            int longMove=Math.Sign(close*other[0].Close-bars[0].Close*peer);
            int shortMove=Math.Sign(close*other[^4].Close-bars[^4].Close*peer);
            if(longMove*shortMove>=0)return default;
            side=Math.Sign(move);
            rule=rules[3];code=5;
            if(elevated)
            {
                if(state.BtcMinuteVolume<=50)return default;
                if(avg>30 && !Filter(ref side,minuteTilt>0,minuteTilt<0))return default;
            }
            else
            {
                if(slow>=20 && ratio>=1 && state.BtcMinuteVolume<=200)return default;
                if(avg>45 && Width(minute)>0 && !Filter(ref side,4*minuteTilt>-Width(minute),4*minuteTilt<Width(minute)))return default;
                factor=(1+lastVol)/2;
            }
        }
        else if(original.Setup==FiveMinuteSignals.Reversal)
        {
            rule=rules[0];
            bool reverse=elevated?avg>25:ratio>1.5m;
            code=reverse?(byte)2:(byte)1;
            if(!elevated && slow<20)adjust=.8m;
            if(reverse)
            {
                side=-Math.Sign(move);
                if(elevated)
                {
                    if(Width(minute)>0 && !Filter(ref side,4*minuteTilt>-3*Width(minute),4*minuteTilt<3*Width(minute)))return default;
                    factor=(1+avg/25)/2;
                }
                else
                {
                    if(avg>10 && !Filter(ref side,minuteTilt>0,minuteTilt<0))return default;
                    decimal refVol=Sum(other,true);
                    decimal otherRatio=refVol==0?0:12*other[^1].Volume/refVol;
                    factor=(1+otherRatio+Math.Max(0,(width>0?4*Sum(bars[^3..],false)/width:0)-1))/2;
                }
            }
            else if(elevated)
            {
                side=Math.Sign(close-bars[0].Close);
                if(!Filter(ref side,10000*move>-45*close,10000*move<45*close))return default;
                if(avg>40 && lastVol>1 && 4*Sum(bars[^3..],true)>vol)return default;
            }
            else
            {
                if(10000*Math.Abs(move)>60*close)return default;
                var (high,low)=Bounds(bars[..^1]);
                side=12*last.Volume>vol?Math.Sign(high+low-2*close):0;
                if(avg>20 && !Filter(ref side,10000*move>-45*close,10000*move<45*close))return default;
                factor=(1+lastVol)*Math.Min(1,(16+avg)/32)*(avg<14?.8m:1m)/2;
            }
        }
        else if(original.Setup==FiveMinuteSignals.Pullback)
        {
            rule=rules[1];code=3;
            if(elevated)
            {
                if(avg<=20 || side*minuteTilt<=0)return default;
                var (high,low)=Bounds(bars);
                if(4*side*(2*close-high-low)>high-low)return default;
                factor=(3+lastVol)/4;
            }
            else
            {
                if((close-bars[^2].Close)*(peer-other[^2].Close)<0)return default;
                if(avg>15 && (close-last.Open)*(bars[^2].Close-bars[^4].Close)<0)return default;
                factor=(3*(3+lastVol)+4*avg/25)*Math.Max(1,(45+avg)/90)/16;
                adjust=slow<20?.85m:slow>28?1.2m:1m;
                if(slow>25)stopFactor=.75m;
            }
        }
        else if(original.Setup==FiveMinuteSignals.Breakout)
        {
            rule=rules[2];code=4;
            decimal width3=4*Sum(bars[^3..],false);
            if(4*width3>5*width)return default;
            decimal refRatio=refWidth==0?1:12*Width(other[^1])/refWidth;
            if(elevated)
            {
                if(Math.Abs(peer-other[^4].Close)*10000<=75*peer)return default;
                if((close-bars[^2].Close)*(peer-other[^2].Close)<0)return default;
                var (high,low)=Bounds(bars);
                side=Math.Sign(2*close-high-low);
                factor=(1+refRatio)*(3+avg/25)/8;
            }
            else
            {
                if(Math.Abs(close-bars[0].Close)*10000<=150*close && ratio<=1.45m)return default;
                if(avg>40 && 12*Width(last)<=width && width3<=width)return default;
                side=0;
                decimal scale=Math.Min(1,(12+avg)/24);
                factor=(1+refRatio)*scale*scale/2;
            }
        }
        else return default;
        route=code;
        decimal distance=decimal.Round(rule.DistanceBp*Math.Clamp(factor,.75m,2m)*adjust,0,MidpointRounding.AwayFromZero);
        decimal stop=decimal.Floor(rule.StopBp*stopFactor);
        return new(rule.Setup,side,distance/10000,stop/10000,rule.TargetBp/10000m,rule.ProtectBp/10000m,rule.MaxMinutes);
    }
}

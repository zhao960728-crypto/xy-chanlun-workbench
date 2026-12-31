namespace MarketSync;

internal sealed record PulseEstimate(string Mode,PriceBand[] Bands,int Upper,int Lower,int Total)
{
    public int Inside=>Total-Upper-Lower;
    public int First=>Inside>=Math.Max(Upper,Lower)?0:Upper>=Lower?1:-1;
}

internal sealed record PulseScore(double Interval,double Brier,bool Covered,bool Correct);
internal sealed record PulseDuration(int Horizon,PriceBand End,int Upper,int Inside,int Lower,int Total);
internal sealed record PulseCheck(long Start,long Known,string Mode,PulseScore Selected,
    PulseScore Local,PulseScore Legacy);
internal sealed record PulseView(string Version,long At,int Horizon,long Active,bool ShowByDefault,
    string? Notice,long? TrainedThrough=null,int References=0,long? FourHour=null,PulseBreadth? Fast=null,
    PulseEstimate? Selected=null,PulseEstimate? Local=null,PulseEstimate? Slow=null,PulseCheck[]? Checks=null,
    PulseDuration[]? Durations=null);

// 独立读图层。原始近邻、缠论信号、交易和持仓模块均不读这里的输出。
internal sealed class PulseForecast
{
    readonly FrameBook data;
    readonly TimeFrame frame;
    readonly MarketEnvironment environment;
    readonly PulseFeatures features;
    readonly PulsePack model;
    readonly int horizon;
    readonly Dictionary<long,Dictionary<string,double>?> slowCache=new();
    readonly Dictionary<long,(PulseBreadth? value,Dictionary<string,double> fields)> fastCache=new();

    internal PulseForecast(FrameBook data,TimeFrame frame,int first,int last,int h,
        MarketEnvironment environment,PulsePack model)
    {
        if(h is not (3 or 6 or 12 or 24))throw new ArgumentOutOfRangeException(nameof(h));
        this.data=data;
        this.frame=frame;
        this.environment=environment;
        this.model=model;
        horizon=h;
        features=new(data,frame,first,last);
    }
    internal static PulseView Empty(long at,int h,string message)=>
        new(PulsePack.Edition,at,h,PulsePack.Effective,false,message);

    internal PulseView One(int i,bool includeIntermediate=true,bool durations=false)
    {
        var t=frame.Indicators[i];
        long at=t.ClosedAt;
        PulseView Stop(string why)=>Empty(at,horizon,why);
        if(at<model.Active)return Stop("该收盘早于校准启用日，沿用当时的相似窗口。");
        var gates=MarketLens.Gates(frame,i);
        if(gates==null)return Stop("关口尚未形成，校准暂停。");
        var x=features.Local(i,gates);
        if(x==null)return Stop("需要连续七天和此前一根完整收盘、有效波幅与成交量。");
        double p=(double)frame.Bars[i].Close;
        PulseEstimate? Estimate(int k)=>model.Variants[k].Estimate(x,horizon,model.Gains,p,t.ATR,gates);
        var local=Estimate(0);
        if(local==null)return Stop("区间超出有效价格范围，校准暂停。");
        PulseEstimate? slow=null;
        var selected=local;
        long? clock=null;
        PulseBreadth? breadth=null;
        string? notice=null;
        if(frame.Period<=15)
        {
            long slowAt=MarketEnvironment.CloseAt(at);
            if(!slowCache.TryGetValue(slowAt,out var slowX))
            {
                slowX=new();
                if(!environment.FourHourInputs(at,(int)x["l_eth"],slowX))slowX=null;
                slowCache[slowAt]=slowX;
            }
            if(slowX==null)notice="四小时十币历史不全，仅用本币量价与时段。";
            else
            {
                clock=slowAt;
                foreach(var pair in slowX)x[pair.Key]=pair.Value;
                long quick=at/PulseMarket.Width*PulseMarket.Width;
                if(!fastCache.TryGetValue(quick,out var fast))
                {
                    var fields=new Dictionary<string,double>();
                    fast=(environment.Quarters.Read(at,fields),fields);
                    fastCache[quick]=fast;
                }
                breadth=fast.value;
                if(includeIntermediate || breadth==null)slow=Estimate(1);
                if(breadth==null)
                {
                    notice=environment.Quarters.Warning??"十五分钟六币历史不全，使用四小时十币校准。";
                    if(slow==null)return Stop("四小时校准超出有效价格范围。");
                    selected=slow;
                }
                else
                {
                    foreach(var pair in fast.fields)x[pair.Key]=pair.Value;
                    var full=Estimate(2);
                    if(full==null)return Stop("大盘校准超出有效价格范围。");
                    selected=full;
                }
            }
        }
        else notice=frame.Period==60?"一小时仅作手动对照，使用本币量价与时段。":"三十分钟按本币量价与时段校准。";
        List<PulseDuration>? spans=null;
        if(durations)
        {
            spans=new(4);
            var chosen=model.Variants.Single(v=>v.Tag==selected.Mode);
            foreach(int h in new[]{3,6,12,24})
            {
                var q=h==horizon?selected:chosen.Estimate(x,h,model.Gains,p,t.ATR,gates);
                if(q!=null)spans.Add(new(h,q.Bands[^1],q.Upper,q.Inside,q.Lower,q.Total));
            }
        }
        return new(model.Version,at,horizon,model.Active,frame.Period!=60,notice,
            model.TrainedThrough,model.Reference.Length,clock,breadth,selected,
            selected==local?null:local,selected==slow?null:slow,Durations:spans?.ToArray());
    }

    // 只比较在查看时钟已经到期的同一批起点。各时点单独检查模型启用和快慢两档市场时钟。
    PulseCheck[] Review(long decision,PathAudit audit,CancellationToken token)
    {
        var result=new List<PulseCheck>();
        foreach(var prior in audit.Scored)
        {
            token.ThrowIfCancellationRequested();
            if(prior.Start<model.Active || prior.Known>decision || prior.Known!=prior.Start+horizon*frame.Width)continue;
            int i=frame.LastClosed(prior.Start);
            if(i<0 || frame.Indicators[i].ClosedAt!=prior.Start)continue;
            var view=One(i,false);
            if(view.Selected is not {} active)continue;
            double atr=frame.Indicators[i].ATR;
            PulseScore Score(PulseEstimate estimate)
            {
                var b=estimate.Bands[^1];
                double interval=(b.P90-b.P10+10*Math.Max(0,Math.Max(b.P10-prior.Actual,prior.Actual-b.P90)))/atr;
                double Err(int side,int count)
                {
                    double e=(double)count/estimate.Total-(prior.First==side?1:0);
                    return e*e;
                }
                return new(interval,Err(1,estimate.Upper)+Err(0,estimate.Inside)+Err(-1,estimate.Lower),
                    b.P10<=prior.Actual && prior.Actual<=b.P90,estimate.First==prior.First);
            }
            var old=prior.Similar;
            int route=prior.Samples-old.Upper-old.Lower>=Math.Max(old.Upper,old.Lower)?0:old.Upper>=old.Lower?1:-1;
            var score=Score(active);
            result.Add(new(prior.Start,prior.Known,active.Mode,score,view.Local==null?score:Score(view.Local),
                new(old.IntervalScore,old.RouteScore,old.Covered,route==prior.First)));
        }
        return result.ToArray();
    }

    internal static PulseView? Read(FrameBook data,TimeFrame frame,int i,int h,
        MarketEnvironment? environment,PathAudit? audit,CancellationToken cancellation)
    {
        if(environment==null)return null;
        long at=frame.Indicators[i].ClosedAt;
        if(data.Venue!="OKX")return Empty(at,h,"校准仅适用于 OKX 双币永续。");
        if(frame.Period>60)return Empty(at,h,"四小时与日线保留原始相似窗口。");
        if(at<PulsePack.Effective)return Empty(at,h,"校准从 2026-09-01 08:00 北京时间启用，更早仅显示原始推演。");
        try
        {
            cancellation.ThrowIfCancellationRequested();
            var model=PulsePack.For(frame.Period);
            if(model==null)return Empty(at,h,"该周期没有校准参数。");
            int first=audit==null?i:Math.Max(0,i-h*PathStudy.TestCount);
            var engine=new PulseForecast(data,frame,first,i,h,environment,model);
            var view=engine.One(i,audit!=null,audit!=null);
            if(audit==null || view.Selected==null)return view;
            return view with { Checks=engine.Review(at,audit,cancellation) };
        }
        catch(Exception ex) when(MarketEnvironment.IsDataError(ex))
        {
            return Empty(at,h,"校准资料异常，保留相似窗口。请检查数据或同步大盘。");
        }
    }
}

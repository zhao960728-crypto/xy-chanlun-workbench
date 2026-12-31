namespace MarketSync;

// 按 UTC 自然整段对齐，以免拖动一天内的光标就把整组起点换掉。只复核已到期的收盘路径。
internal sealed record PulseSummary(int Correct,int Inside,int? Right,double Brier,double Interval,
    double Width,double Absolute,int[] Matrix);
internal sealed record PulseExample(long At,long Known,int Actual,int Legacy,int Local,int Selected);
internal sealed record PulseMargin(int Minimum,int Count,int Correct,int NoBreak,int? Right);
internal sealed record PulseCohort(string Key,int Count,int Clocks,int Days,int Flat,long? First,long? End,
    PulseSummary? Legacy,PulseSummary? Local,PulseSummary? Slow,PulseSummary? Selected,
    int Gained,int Lost,int Changed,PulseExample[] Examples,PulseMargin[] Margins);
internal sealed record PulseStudy(string Version,string Market,int Tf,int Horizon,int Days,long At,long From,long Until,
    int Planned,int BeforeActive,int Gaps,int MissingModel,int MissingWorld,int MissingLegacy,
    bool MarketInputs,bool Direction,string? Regime,PulseCohort[] Groups);

internal sealed partial class PathStudy
{
    // 与主图共享同一组候选、特征与筛选顺序，在同批独立起点间复用特征缓存。
    internal (int N,DistributionScore Score)? WindowBaseline(int i,int actual,double end)
    {
        var matches=Find(i,out _,out _);
        if(matches.Length<Minimum)return null;
        var result=Distribution(i,matches.Select(v=>v.Index).ToArray(),actual,end);
        return result==null?null:(matches.Length,result);
    }
}

internal static class PulseWindow
{
    enum State { MissingBars, Before, Model, Environment, Legacy, Valid }
    readonly record struct Score(int Side,int Direction,bool Covered,double Brier,double Interval,double Width,double Absolute);
    readonly record struct Row(long At,long Known,int? Regime,int Alignment,bool Broken,bool? Active,
        int First,int Move,int Margin,Score Old,Score Local,Score? Slow,Score New);

    internal static PulseStudy Run(FrameBook data,MarketEnvironment env,int tf,int h,int days,long at,CancellationToken ct)
    {
        if(data.Venue!="OKX" || tf is not (1 or 5 or 15 or 30 or 60) || h is not (3 or 6 or 12 or 24) ||
            days is not (7 or 30 or 90) || at%FrameBook.Width(tf)!=0)
            throw new ArgumentException("请选择可校准的完整收盘、期限和 7、30 或 90 天");
        ct.ThrowIfCancellationRequested();
        data.Cut(at);
        var frame=data.Frame(tf);
        if(frame.LastClosed(at)<0)throw new InvalidDataException("所选时点没有完整周期");
        if(at<PulsePack.Effective)throw new ArgumentException("该时点尚未启用校准");
        var pack=PulsePack.For(tf)!;
        long step=h*frame.Width;
        long from=(at-days*MarketArchive.Day+step-1)/step*step,until=at/step*step;
        int n=(int)((until-from)/step);
        var causes=new State[n];
        var records=new Row[n];
        var current=env.Badge(at);
        bool direction=tf<=15 && tf*h<=120;

        void Batch(int start,int length)
        {
            ct.ThrowIfCancellationRequested();
            long first=from+start*step,end=first+length*step;
            while(length>0 && first<pack.Active)
            {
                causes[start++]=State.Before;
                length--;
                first+=step;
            }
            if(length==0 || end<=data.Begin)return;
            int a=frame.LastClosed(first),b=frame.LastClosed(end);
            if(a<0 || b<0 || b-a!=length*h || frame.Indicators[b].Count<=length*h)
            {
                if(length==1)return;
                // 有断点就拆到各个独立窗口，不能因一个缺口丢掉同批其他完整起点。
                int half=length/2;
                Batch(start,half);
                Batch(start+half,length-half);
                return;
            }
            var engine=new PulseForecast(data,frame,a,b-h,h,env,pack);
            PathStudy? baseline=null;
            for(int offset=0;offset<length;offset++)
            {
                ct.ThrowIfCancellationRequested();
                int index=start+offset,i=a+offset*h;
                var v=engine.One(i);
                if(v.Selected==null){causes[index]=State.Model;continue;}
                if(tf<=15 && (v.Selected.Mode!="market" || v.Local==null || v.Slow==null))
                {causes[index]=State.Environment;continue;}
                var gates=MarketLens.Gates(frame,i)!;
                var bar=frame.Bars[i];
                int actual=0;
                for(int j=i+1;j<=i+h;j++)
                {
                    decimal value=frame.Bars[j].Close;
                    if(value>gates.High){actual=1;break;}
                    if(value<gates.Low){actual=-1;break;}
                }
                double atr=frame.Indicators[i].ATR;
                double y=(double)(frame.Bars[i+h].Close-bar.Close)/atr;
                baseline??=new PathStudy(frame,b,h,ct);
                if(baseline.WindowBaseline(i,actual,y) is not {} original)
                {causes[index]=State.Legacy;continue;}
                var z=original.Score;
                int oldSide=original.N-z.Upper-z.Lower>=Math.Max(z.Upper,z.Lower)?0:z.Upper>=z.Lower?1:-1;
                var old=new Score(oldSide,Math.Sign(z.Middle),z.Covered,z.RouteScore,z.IntervalScore,z.High-z.Low,Math.Abs(z.Middle-y));
                Score Measure(PulseEstimate q)
                {
                    var band=q.Bands[^1];
                    double Normalize(double price)=>(price-(double)bar.Close)/atr;
                    double low=Normalize(band.P10),mid=Normalize(band.Median),high=Normalize(band.P90);
                    double interval=high-low+10*Math.Max(0,Math.Max(low-y,y-high));
                    double Error(int side,int count)
                    {
                        double diff=(double)count/q.Total-(actual==side?1:0);
                        return diff*diff;
                    }
                    return new(q.First,Math.Sign(mid),low<=y && y<=high,
                        Error(1,q.Upper)+Error(-1,q.Lower)+Error(0,q.Inside),interval,high-low,Math.Abs(mid-y));
                }
                var final=Measure(v.Selected);
                int[] sorted=[v.Selected.Upper,v.Selected.Inside,v.Selected.Lower];
                Array.Sort(sorted);
                int margin=100*(sorted[2]-sorted[1])/v.Selected.Total;
                var badge=env.Badge(v.At);
                int alignment=Views.Classify(frame,i).Side*badge.Direction;
                records[index]=new(v.At,v.At+step,badge.Regime,alignment,gates.Break!=0,
                    v.Fast==null?null:v.Fast.Movement>1,actual,Math.Sign(y),margin,old,
                    v.Local==null?final:Measure(v.Local),v.Slow==null?null:Measure(v.Slow),final);
                causes[index]=State.Valid;
            }
        }

        int chunk=PathStudy.TestCount;
        var options=new ParallelOptions{CancellationToken=ct,MaxDegreeOfParallelism=Math.Min(6,Environment.ProcessorCount)};
        Parallel.For(0,(n+chunk-1)/chunk,options,k=>Batch(k*chunk,Math.Min(chunk,n-k*chunk)));
        ct.ThrowIfCancellationRequested();
        int Count(State state)=>causes.Count(s=>s==state);
        var valid=records.Where((row,i)=>causes[i]==State.Valid).ToArray();
        var groups=new List<PulseCohort>();
        void Add(string key,Func<Row,bool> keep)
        {
            ct.ThrowIfCancellationRequested();
            var rows=valid.Where(keep).ToArray();
            PulseSummary? Sum(Func<Row,Score> select)
            {
                if(rows.Length==0)return null;
                int hits=0,cover=0,wins=0;
                double brier=0,interval=0,width=0,error=0;
                var matrix=new int[9];
                foreach(var r in rows)
                {
                    var s=select(r);
                    if(s.Side==r.First)hits++;
                    if(s.Covered)cover++;
                    if(s.Direction==r.Move && r.Move!=0)wins++;
                    brier+=s.Brier;
                    interval+=s.Interval;
                    error+=s.Absolute;
                    width+=s.Width;
                    matrix[3*(1-r.First)+(1-s.Side)]++;
                }
                return new(hits,cover,direction?wins:null,brier/rows.Length,interval/rows.Length,
                    width/rows.Length,error/rows.Length,matrix);
            }
            Score Prior(Row r)=>tf<=15?r.Local:r.Old;
            bool Changed(Row r)=>Prior(r).Side!=r.New.Side;
            var differing=rows.Where(Changed).ToArray();
            int gain=differing.Count(r=>r.New.Side==r.First);
            int lost=differing.Count(r=>Prior(r).Side==r.First);
            var examples=differing.TakeLast(8).Reverse().Select(r=>new PulseExample(
                r.At,r.Known,r.First,r.Old.Side,r.Local.Side,r.New.Side)).ToArray();
            int[] limits=[0,10,20,40,60,101];
            var margins=Enumerable.Range(0,limits.Length-1).Select(i=>
            {
                var part=rows.Where(r=>r.Margin>=limits[i] && r.Margin<limits[i+1]).ToArray();
                return new PulseMargin(limits[i],part.Length,part.Count(r=>r.New.Side==r.First),
                    part.Count(r=>r.New.Side==0),direction?part.Count(r=>r.New.Direction==r.Move && r.Move!=0):null);
            }).ToArray();
            groups.Add(new(key,rows.Length,rows.Where(r=>r.Regime!=null).Select(r=>MarketEnvironment.CloseAt(r.At)).Distinct().Count(),
                rows.Select(r=>r.At/MarketArchive.Day).Distinct().Count(),rows.Count(r=>r.Move==0),
                rows.Length==0?null:rows[0].At,rows.Length==0?null:rows[^1].Known,
                Sum(r=>r.Old),tf<=15?Sum(r=>r.Local):null,tf<=15?Sum(r=>r.Slow!.Value):null,
                Sum(r=>r.New),gain,lost,differing.Length,examples,margins));
        }
        Add("all",_=>true);
        if(current.Regime!=null)Add("same",r=>r.Regime==current.Regime);
        Add("up",r=>r.Regime==8);
        Add("down",r=>r.Regime==0);
        Add("mixed",r=>r.Regime!=null && r.Regime is not (0 or 8));
        Add("align",r=>r.Alignment>0);
        Add("oppose",r=>r.Alignment<0);
        Add("unclear",r=>r.Regime!=null && r.Alignment==0);
        if(tf<=15)
        {
            Add("active",r=>r.Active==true);
            Add("quiet",r=>r.Active==false);
        }
        Add("broken",r=>r.Broken);
        Add("inside",r=>!r.Broken);
        return new(pack.Version,data.Id,tf,h,days,at,from,until,n,Count(State.Before),Count(State.MissingBars),
            Count(State.Model),Count(State.Environment),Count(State.Legacy),tf<=15,direction,
            current.Regime==null?null:current.Label,groups.ToArray());
    }
}

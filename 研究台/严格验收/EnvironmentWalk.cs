using System.Text.Json;
using MarketSync;

// 固定取 2026 年 10、11 月。每组至多每个四小时收盘一次，且所有到期结果在组内不重叠。
// 对照一为原相似窗口，对照二为保留相同数量的最近邻。三者只在共同可比的时钟上计分。
internal static class EnvironmentWalk
{
    sealed record Score(int Size,double Range,double First,bool Covered);
    sealed record Row(long At,int? Key,int Count,int Same,int Clocks,Score? Full,Score? Matched,Score? Nearest);
    static Score Check(SimilarWindow[] rows,double price,double atr,double actual,int first)
    {
        var ends=rows.Select(x=>price+x.Steps[^1]*atr).Order().ToArray();
        double lo=PathStudy.Quantile(ends,.1),hi=PathStudy.Quantile(ends,.9);
        double range=(hi-lo+10*(Math.Max(0,lo-actual)+Math.Max(0,actual-hi)))/atr;
        double brier=new[]{1,0,-1}.Sum(side=>
            Math.Pow(rows.Count(x=>x.First==side)/(double)rows.Length-(first==side?1:0),2));
        return new(rows.Length,range,brier,lo<=actual && actual<=hi);
    }
    static object Summary(IEnumerable<Score> values)
    {
        var a=values.ToArray();
        return new { sumN=a.Sum(x=>x.Size),sumRange=a.Sum(x=>x.Range),
            sumFirst=a.Sum(x=>x.First),covered=a.Count(x=>x.Covered) };
    }
    internal static void Run()
    {
        long from=new DateTimeOffset(2026,10,1,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();
        long until=new DateTimeOffset(2026,12,1,0,0,0,TimeSpan.Zero).ToUnixTimeMilliseconds();
        var archive=new MarketArchive(MarketArchive.DataRoot(),Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
        var world=MarketEnvironment.Load(archive,true);
        foreach(var market in MarketArchive.Markets)
        {
            var data=archive.Load(market,until,default);
            if(data.End!=until || data.Gaps.Length!=0)throw new InvalidDataException("环境对照行情不完整");
            string sha=data.Fingerprint(until);
            foreach(int tf in FrameBook.Periods)
            {
                var f=data.Frame(tf);
                int begin=f.LastClosed(from),end=f.LastClosed(until);
                foreach(int h in new[]{3,6,12,24})
                {
                    int step=Math.Max(h,(int)Math.Ceiling(240d/tf));
                    var rows=new Row[1+(end-h-begin)/step];
                    Parallel.For(0,rows.Length,new ParallelOptions{MaxDegreeOfParallelism=3},index=>
                    {
                        int i=begin+index*step;
                        var t=f.Indicators[i];
                        long at=t.ClosedAt;
                        decimal price=f.Bars[i].Close;
                        var study=new PathStudy(f,i,h);
                        var p=study.Read(false);
                        var env=world.Read(at,p,price,t.ATR);
                        var a=env.Comparable??throw new InvalidDataException("市场环境底本不全");
                        if(a.Known!=a.Total || env.Breadth.Closed>at || p.Samples.Any(s=>s.Known>=at) ||
                           a.Matched!=a.Upper+a.Inside+a.Lower || at+h*f.Width>until)
                            throw new InvalidDataException("环境对照时钟不符");
                        Score? full=null,matched=null,nearest=null;
                        if(a.P10>0)
                        {
                            var selected=a.Indices.Select(k=>p.Samples[k]).ToArray();
                            if(selected.Any(x=>world.Badge(x.Start).Regime!=env.Breadth.Regime))throw new InvalidDataException("环境错配");
                            var follow=study.Follow(at+h*f.Width);
                            double actual=(double)f.Bars[i+h].Close;
                            full=Check(p.Samples,(double)price,t.ATR,actual,follow.First);
                            matched=Check(selected,(double)price,t.ATR,actual,follow.First);
                            nearest=Check(p.Samples[..a.Matched],(double)price,t.ATR,actual,follow.First);
                            if(matched.Covered!=(actual>=a.P10 && actual<=a.P90) || follow.Prices.Length!=h)
                                throw new InvalidDataException("同环境核验不符");
                        }
                        rows[index]=new(at,env.Breadth.Regime,p.Warning==null?a.Total:0,a.Matched,a.Clocks,full,matched,nearest);
                    });
                    if(rows.Zip(rows.Skip(1)).Any(pair=>pair.First.At+h*f.Width>pair.Second.At))
                        throw new InvalidDataException("环境对照窗口重叠");
                    var valid=rows.Where(x=>x.Matched!=null).ToArray();
                    Console.WriteLine(JsonSerializer.Serialize(new {version=MarketEnvironment.Version,
                        path=PathStudy.Version,from,until,market,tf,horizon=h,strideMinutes=step*tf,sha,
                        total=rows.Length,baseCount=rows.Count(x=>x.Count>0),paired=valid.Length,
                        small=rows.Count(x=>x.Count>0 && x.Same<20),clocks=valid.Sum(x=>x.Clocks),
                        first=valid.FirstOrDefault()?.At,last=valid.LastOrDefault()?.At,
                        full=Summary(valid.Select(x=>x.Full!)),matched=Summary(valid.Select(x=>x.Matched!)),
                        nearest=Summary(valid.Select(x=>x.Nearest!))}));
                }
            }
        }
    }
}

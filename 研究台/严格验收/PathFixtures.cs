using MarketSync;
using System.Text.Json;

internal static class PathFixtures
{
    const long M = Candle.Minute, Start = 1704067200000;
    const string Btc = "BTC-USDT-SWAP";
    static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    static string Json(object value) => JsonSerializer.Serialize(value,Web);
    static JsonElement Analyze(FrameBook book,int tf,long at,int horizon=6,long? origin=null) =>
        JsonSerializer.SerializeToElement(Views.Analysis(book,tf,at,horizon,origin),Web);
    static void Check(bool ok,string reason)
    {
        if (!ok) throw new InvalidDataException("走势推演验收不符 · "+reason);
    }
    static void Reject(Action action,string reason)
    {
        try { action(); }
        catch (ArgumentException) { return; }
        catch (InvalidDataException) { return; }
        throw new InvalidDataException("未拒绝无效输入 · "+reason);
    }

    static PriceBar Flat(int i) => new(Start+i*M,100,101,99,100,10);
    static PriceBar[] Build(int n)
    {
        var r = new Random(7719);
        var bars = new PriceBar[n];
        decimal price = 30000m;
        for (int i = 0; i < bars.Length; i++)
        {
            decimal open = price;
            price += r.Next(-90,91)*.1m;
            bars[i] = new(Start+i*M,open,Math.Max(open,price)+r.Next(5),Math.Min(open,price)-r.Next(5),price,r.Next(100));
        }
        return bars;
    }

    static void Verify(TimeFrame f, int i, int h, Projection study)
    {
        long at = f.Indicators[i].ClosedAt;
        long start = at-(f.Indicators[i].Count-1)*f.Width;
        var rows = study.Samples;
        Check(study.Horizon==h && study.Version==PathStudy.Version && rows.Length<=80 &&
              rows.Length<=study.Eligible && study.Eligible<=study.Searched,"版本与分母");
        Check(study.Routes.Sum(x=>x.Count)==rows.Length && study.Routes.All(x=>x.Reversed<=x.Count),"三条路径互斥");
        Check(rows.Zip(rows.Skip(1)).All(p=>p.First.Distance<=p.Second.Distance),"样本距离升序");
        var sorted = rows.OrderBy(s=>s.Start).ToArray();
        Check(sorted.Zip(sorted.Skip(1)).All(pair=>pair.First.Known<=pair.Second.Start),"样本结果不重叠");
        var gate = MarketLens.Gates(f,i);
        foreach (var row in sorted)
        {
            Check(row.Known<at && row.Known-row.Start==h*f.Width && row.Start>=Math.Max(at-12000*f.Width,start),"样本时间");
            int j = f.LastClosed(row.Start);
            Check(f.Indicators[j].Count>=50 && row.Atr>0 && row.Steps.Length==h && row.Close==f.Bars[j].Close &&
                MarketLens.Gates(f,j)?.Break==gate!.Break,"同位置与预热");
            int first = 0;
            int? hit = null, reset = null;
            for (int k = 1; k <= h; k++)
            {
                double z = (double)(f.Bars[j+k].Close-row.Close)/row.Atr;
                Check(Math.Abs(z-row.Steps[k-1])<1e-10,"原始价格还原");
                double relative = z*f.Indicators[i].ATR;
                double high = (double)(gate!.High-f.Bars[i].Close), low = (double)(gate.Low-f.Bars[i].Close);
                if (first==0 && (relative>high || relative<low))
                {
                    first = relative>high ? 1 : -1;
                    hit = k;
                }
                else if (first>0 && relative<=high || first<0 && relative>=low) reset ??= k;
            }
            Check(first==row.First && hit==row.Hit && reset==row.Reset,"首越与收回");
        }
        Check(study.Warning!=null ? study.Bands.Length==0 : study.Bands.Length==h && rows.Length>=20,"不足样本隐藏分布");
        var recent = new PathStudy(f,i,h).Reference(study);
        if (study.Warning!=null) Check(recent==null,"样本不足时不显示近期分布");
        else
        {
            Check(recent!=null && recent.Starts.Length==rows.Length &&
                recent.Up+recent.Inside+recent.Down==rows.Length && recent.Bands.Length==h &&
                recent.Bands.All(b=>b.P10>0 && b.P10<=b.P90) && recent.Bands[^1].P10==recent.P10 &&
                recent.Bands[^1].P90==recent.P90,"近期窗口按相同分母比较");
            long boundary=at-f.Width;
            var ends = new List<double>();
            var counts = new int[3];
            foreach (long stamp in recent!.Starts)
            {
                Check(stamp+h*f.Width<=boundary && stamp>=Math.Max(at-12000*f.Width,start),"近期不重叠且严格早于本次起点");
                boundary=stamp;
                int j=f.LastClosed(stamp);
                int first=0;
                for (int k=1;k<=h;k++)
                {
                    double d=(double)(f.Bars[j+k].Close-f.Bars[j].Close)/f.Indicators[j].ATR*f.Indicators[i].ATR;
                    if (first==0) first=d>(double)(gate!.High-f.Bars[i].Close)?1:d<(double)(gate.Low-f.Bars[i].Close)?-1:0;
                    if (k==h) ends.Add((double)f.Bars[i].Close+d);
                }
                counts[first+1]++;
            }
            ends.Sort();
            double Interpolate(double q)
            {
                double rank=(ends.Count-1)*q;
                int left=(int)rank;
                return ends[left]*(1+left-rank)+ends[left+1]*(rank-left);
            }
            Check(recent.Up==counts[2] && recent.Inside==counts[1] && recent.Down==counts[0] &&
                  Math.Abs(Interpolate(.1)-recent.P10)<1e-7 && Math.Abs(Interpolate(.9)-recent.P90)<1e-7,"近期组逐根复算");
        }
        foreach (var b in study.Bands)
        {
            Check(0<b.P10 && b.P10<=b.P25 && b.P25<=b.Median && b.Median<=b.P75 && b.P75<=b.P90,"分位有序");
            var endings = rows.Select(x=>x.Steps[b.Step-1]).Order().ToArray();
            double midpoint = (endings[endings.Length/2]+endings[(endings.Length-1)/2])/2;
            Check(Math.Abs((b.Median-(double)f.Bars[i].Close)/f.Indicators[i].ATR-midpoint)<1e-7,"中位数复算");
        }
        Check(study.Audit.Scored.Length<=study.Audit.Tested && study.Audit.Tested<=40,"历史复核分母");
        foreach (var test in study.Audit.Scored)
        {
            Check(test.Known<=at && test.Known-test.Start==h*f.Width && test.Samples>=20 &&
                test.Actual==(double)f.Bars[f.LastClosed(test.Known)].Close,"历史复核时钟");
            Check(test.Similar.RouteScore is >=0 and <=2 && test.Similar.IntervalScore>=0 &&
                  test.Similar.Upper+test.Similar.Lower<=test.Samples,"首越与区间分数范围");
            if (test.Recent is {} benchmark)
                Check(benchmark.Upper+benchmark.Lower<=test.Samples && benchmark.RouteScore is >=0 and <=2 &&
                      benchmark.IntervalScore>=0,"近期基准分数范围");
        }
    }

    // 首步 P10 已经非正，末根仍为正。后来复核也必须排除此时无法展示的预测。
    static void CheckExtremeScale()
    {
        var bars = new List<PriceBar>();
        void Add(decimal p,decimal? high=null,decimal? low=null) =>
            bars.Add(new(Start+bars.Count*M,p,high??p,low??p,p,1));
        for(int i=0;i<50;i++)Add(100,100,99);
        for(int k=101;k<=125;k++){Add(k);Add(1);Add(k);}
        int origin=bars.Count;
        Add(126,10000);
        Add(126);Add(126);Add(126);
        var f=new FrameBook(Btc,bars.ToArray()).Frame(1);
        var p=new PathStudy(f,origin,3).Read(false);
        double Low(int step)=>126+f.Indicators[origin].ATR*PathStudy.Quantile(
            p.Samples.Select(s=>s.Steps[step]).Order().ToArray(),.1);
        Check(p.Samples.Length==24 && p.Warning!=null && Low(0)<=0 && Low(2)>0,"极端波幅时逐步核对有效价格");
        var later=new PathStudy(f,origin+3,3).Check();
        Check(later.Tested>0 && later.Scored.All(x=>x.Start!=f.Indicators[origin].ClosedAt),
            "中途映射越界的窗口不应在到期后进入复核");
    }

    internal static void Run()
    {
        CheckExtremeScale();
        var bars = Enumerable.Range(0,125).Select(Flat).ToArray();
        bars[120] = bars[120] with {High=104, Close=103};
        bars[121] = bars[121] with {Open=103, High=105, Close=104};
        bars[122] = bars[122] with {Open=104, High=106, Close=105};
        bars[123] = bars[123] with {Open=105, High=105, Close=101};
        bars[124] = bars[124] with {Low=94, Close=95};
        var book = new FrameBook(Btc,bars);
        var f = book.Frame(1);
        Check(MarketLens.Gates(f,19)==null && MarketLens.Gates(f,20)==new PriceGates(99,101,0,"区间内"),"前20不含本根");
        Check(MarketLens.Gates(f,120)==new PriceGates(101,104,1,"收盘上破") &&
            MarketLens.Gates(f,124)==new PriceGates(94,99,-1,"收盘下破"),"突破后观察新极值和旧关口");
        Check(MarketLens.Read(book,f,119).WidthRank==.5 && MarketLens.Read(book,f,118).WidthRank==null,"带宽分位预热与同值");
        var model = new PathStudy(f,120,3);
        Check(model.Follow(Start+121*M).Prices.Length==0 && model.Follow(Start+122*M).First==0,"不得提前看到越界，触及不算");
        var seen = model.Follow(book.End);
        Check(seen.First==1 && seen.Hit==2 && seen.Reset==3 && seen.Prices.Length==3 && !seen.Broken,"首越和失效条件固定到期");
        Check(PathStudy.FirstPass([0d,-1,1,-2,3],-1,1)==(-1,4,5) &&
            PathStudy.FirstPass([.5,-.2,1],-1,1)==(0,null,null),"路径按收盘严格比较");
        double distance = 2/(double)f.Indicators[120].ATR;
        SimilarWindow Sample(double[] steps, int? reset) => new(Start,Start+3*M,0,100,1,0,steps,1,1,reset);
        var refs = MarketLens.References(f,120,MarketLens.Gates(f,120),new(102,105,Start+117*M,"初成",3,true),[],
            [Sample([distance,0,0],2), Sample([distance*.75,0,distance*2],2),Sample([distance*.75,distance*1.2,0],3)]);
        Check(refs.Length==2 && refs[0].Price==105 && refs[0].Reached==2 && refs[0].Total==3 &&
            refs[1].Price==99,"只统计首次穿越至失守之前的下一档");
        var gap = new FrameBook(Btc,[..bars[..122],..bars[123..]]);
        var stopped = new PathStudy(gap.Frame(1),120,6).Follow(book.End);
        Check(stopped.Broken && stopped.Prices.Length==1 && stopped.First==0,"缺口停止跟踪");
        Check(new PathStudy(gap.Frame(1),123,3).Read().Samples.Length==0,"断点重启");
        var constant = new FrameBook(Btc,bars.Select(x=>new PriceBar(x.Time,10,10,10,10,0)).ToArray());
        Check(new PathStudy(constant.Frame(1),124,6).Read().Warning!=null,"平价零量");
        Reject(()=>Views.Analysis(book,1,book.End,4),"非指定长度");
        Reject(()=>Views.Analysis(book,5,book.End,6,book.End-M),"未对齐起点");
        Reject(()=>Views.Analysis(book,1,book.End-M,6,book.End),"未来起点");
        Reject(()=>Views.Analysis(gap,5,book.End),"周期缺口");
        var early=Analyze(book,1,Start+14*M);
        Check(early.GetProperty("ema50").ValueKind==JsonValueKind.Null &&
              early.GetProperty("current").GetProperty("average").ValueKind==JsonValueKind.Null &&
              early.GetProperty("current").GetProperty("momentum").ValueKind==JsonValueKind.Null,"预热遮罩");

        var data = Build(18540);
        var full = new FrameBook(Btc,data);
        var prefix = new FrameBook(Btc,data[..18182]);
        var peer = new FrameBook("ETH-USDT-SWAP",data);
        var main = full.Frame(5);
        int last = main.LastClosed(prefix.End);
        var pair = MarketContext.Compare(main,last,peer.Frame(5));
        Check(pair.Intervals==48 && pair.Correlation==1 && pair.Current.SequenceEqual(pair.Peer) &&
            pair.CurrentMove==pair.PeerMove && pair.At<=prefix.End,"双币按同一时钟对齐");
        var peerPrefix = new FrameBook(peer.Id,data[..18182]);
        Check(Json(pair)==Json(MarketContext.Compare(main,last,peerPrefix.Frame(5))),"对照币截断可复现");
        var stale = new FrameBook(peer.Id,data[..18167]);
        Check(MarketContext.Compare(main,last,stale.Frame(5)).Problem!=null,"对照币缺失不能用旧价");
        var interrupted = new FrameBook(peer.Id,[..data[..18165],..data[18166..]]);
        Check(MarketContext.Compare(main,last,interrupted.Frame(5)).Problem!=null,"双币不能跨口拼接");
        var flatPeer = new FrameBook(peer.Id,Enumerable.Range(0,200).Select(Flat).ToArray());
        Check(MarketContext.Compare(f,119,flatPeer.Frame(1)).Correlation==null,"零方差无相关系数");
        long origin = FrameBook.Floor(prefix.End,5);
        string? comparison = null;
        foreach (int h in new[] {3,6,12,24})
        {
            var tf = full.Frame(5);
            int i = tf.LastClosed(origin);
            var projection = new PathStudy(tf,i,h).Read();
            Verify(tf,i,h,projection);
            var guide = new PathStudy(tf,i,h).Preview();
            Check(guide.Bands.SequenceEqual(projection.Bands) && guide.Count==projection.Samples.Length &&
                guide.Warning==projection.Warning,"主图推演带与详细推演一致");
            var at = Analyze(full,5,prefix.End,h);
            var durations = at.GetProperty("durations");
            comparison ??= durations.GetRawText();
            Check(comparison==durations.GetRawText() && durations.GetArrayLength()==4,"推演长度切换不改变同起点对照");
            var picked = durations.Deserialize<HorizonReading[]>(Web)!.Single(x=>x.Horizon==h);
            Check(picked.Count==projection.Samples.Length && picked.End==projection.Bands.LastOrDefault() &&
                picked.Up==projection.Routes[0].Count && picked.Inside==projection.Routes[1].Count &&
                picked.Down==projection.Routes[2].Count && picked.Warning==projection.Warning,"各期限按自身结果选样");
            Check(at.GetRawText()==Analyze(prefix,5,prefix.End,h).GetRawText(),"截断后缀相同");
            var pinned = Analyze(full,5,full.End,h,origin);
            foreach (var prop in at.EnumerateObject().Where(x=>x.Name is not "at" and not "follow"))
                Check(prop.Value.GetRawText()==pinned.GetProperty(prop.Name).GetRawText(),"固定后不改写 "+prop.Name);
            Check(pinned.GetProperty("follow").GetProperty("prices").GetArrayLength()==h,"到期后停止");
            foreach (var row in at.GetProperty("rows").EnumerateArray())
                if (row.GetProperty("closed").ValueKind!=JsonValueKind.Null)
                    Check(row.GetProperty("closed").GetInt64()<=origin,"小周期不能穿透到未收的本级");
            if (projection.Audit.Scored.Length>0)
            {
                var test = projection.Audit.Scored[0];
                var earlier = new PathStudy(tf,tf.LastClosed(test.Start),h).Read();
                Check(Math.Abs(earlier.Bands[^1].Median-test.Median)<1e-7 &&
                    earlier.Samples.Length==test.Samples,"历史检验由旧时钟独立重建");
                Check(earlier.Routes[0].Count==test.Similar.Upper && earlier.Routes[2].Count==test.Similar.Lower,
                    "首越三类与实际选样数一致");
                double brier = earlier.Routes.Sum(x=>Math.Pow((double)x.Count/test.Samples-(x.Side==test.First?1:0),2));
                double interval = (test.High-test.Low+10*Math.Max(0,Math.Max(test.Low-test.Actual,test.Actual-test.High)))/
                    tf.Indicators[tf.LastClosed(test.Start)].ATR;
                Check(Math.Abs(brier-test.Similar.RouteScore)<1e-10 &&
                    Math.Abs(interval-test.Similar.IntervalScore)<1e-8,"首越和区间评分复算");
            }
        }
        var one = full.Frame(1);
        var trail = new PathStudy(one,data.Length-1,6).Read();
        Verify(one,data.Length-1,6,trail);
        Check(trail.Samples.Length>0 && trail.Audit.Scored.Length>0,"长序列复核不可为空");
        var jumped = new FrameBook(Btc,[..data[..13500],..data[13503..]]);
        var jf = jumped.Frame(1);
        Verify(jf,jf.Bars.Length-1,12,new PathStudy(jf,jf.Bars.Length-1,12).Read());
        Console.WriteLine("PATH_FIXTURES_OK");
    }

    internal static void Archive(FrameBook full,FrameBook prefix,int tf,long at,MarketEnvironment env)
    {
        var f = full.Frame(tf);
        int i = f.LastClosed(at);
        if (i<0) throw new InvalidDataException("底本缺少周期");
        var a = JsonSerializer.SerializeToElement(Views.Analysis(full,tf,at,environment:env),Web);
        var b = JsonSerializer.SerializeToElement(Views.Analysis(prefix,tf,at,environment:env),Web);
        Check(a.GetRawText()==b.GetRawText(),$"{full.Id} {tf}m {at} 分析全量/截断逐字段");
        Verify(f,i,6,a.GetProperty("projection").Deserialize<Projection>(Web)!);
        Check(Json(MarketLens.Read(full,f,i))==a.GetProperty("pulse").GetRawText(),"盘面与推演一致");
        long decision = f.Indicators[i].ClosedAt;
        var context=a.GetProperty("environment").Deserialize<EnvironmentReading>(Web)!;
        Check(context.At==decision && context.Breadth.Closed<=decision && context.Funding.All(r=>r.At==null||r.At<decision)
              && context.Interest.All(r=>r.Closed<=decision),"环境及衍生品截止时钟");
        var samples=a.GetProperty("projection").GetProperty("samples").Deserialize<SimilarWindow[]>(Web)!;
        if(context.Comparable is {} group)
        {
            var indices=Enumerable.Range(0,samples.Length).Where(k=>env.Badge(samples[k].Start).Regime==context.Breadth.Regime).ToArray();
            Check(group.Indices.SequenceEqual(indices) && group.Matched==indices.Length && group.Total==samples.Length &&
                group.Matched==group.Upper+group.Lower+group.Inside && (group.Matched>=20 || group.P10==null),"同环境样本和分母");
        }
        Check(a.GetProperty("formal").EnumerateArray().All(x=>x.GetProperty("phase").GetString()=="确认" &&
            x.GetProperty("at").GetInt64()<=decision),"正式点分离");
        Check(a.GetProperty("pending").EnumerateArray().All(x=>x.GetProperty("preview").GetBoolean() &&
            x.GetProperty("at").GetInt64()<=decision),"有效预判分离");
        Check(a.GetProperty("turns").EnumerateArray().All(x=>x.GetProperty("at").GetInt64()<=decision) &&
            a.GetProperty("references").EnumerateArray().All(x=>x.GetProperty("known").GetInt64()<=decision &&
            x.GetProperty("reached").GetInt32()<=x.GetProperty("total").GetInt32()),"状态切换和价位不得来自未来");
    }
}

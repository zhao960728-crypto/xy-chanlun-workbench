using System.Text.Json;
using MarketSync;

// 独立从 OHLC 重做包含处理，按六个槽位对账，重建锁定笔以检查类二投影。
internal static class ChanAudit
{
    const long END=Replay.End, W=300000;
    static readonly long LOCK=Replay.Lock;
    static void Check(bool ok,string message){if(!ok)throw new InvalidDataException(message);}
    internal static void Run(MarketArchive store,string folder)
    {
        using var log=new StreamWriter(Path.Combine(folder,"逐根核对.log"));
        log.WriteLine("市场 周期 逐根数 版本数 同刻重复写入 类二数 跨段数 撤销或改价数 留段快验数 未中数 处置原因");
        foreach(string market in MarketArchive.Markets)
        {
            var data=store.Load(market,END,default);
            Check(data.Minutes.Length==712975 && data.Gaps.Length==0,"archive");
            log.WriteLine($"{market} {data.Fingerprint(END)}");
            foreach(int period in new[]{5,15,30,60,240,1440,1})
            {
                var f=data.Frame(period); var s=f.Structure; var all=s.Changes(0,END).ToArray();
                var standard=new IndependentBars();
                var pens=s.Marks(0,END,false);int penCount=0;
                using var obs=ChanAlerts.Trace(f).GetEnumerator();bool next=obs.MoveNext();
                var live=new Dictionary<(int,int),SignalRevision>();
                var emitted=new HashSet<(string,int,ChanStage)>();
                var repeated=new Dictionary<(int,int),long>();
                int k=0,updates=0,multiple=0,rows=0,would=0,wouldCancel=0,follow=0,failures=0,fast=0;
                var outcomes=new Dictionary<string,int>();
                var activeCases=new List<ChanAlert>();
                for(int i=0;i<f.Bars.Length;i++)
                {
                    long at=f.Bars[i].Time+f.Width; standard.Push(f.Bars[i]);
                    while(penCount<pens.Length && pens[penCount].ConfirmedAt<=at)penCount++;
                    while(k<all.Length && all[k].ObservedAt<=at)
                    {
                        var r=all[k++];var key=(r.Signal.Kind,r.Signal.Side);
                        Check(r.ObservedAt==at, "event gap");
                        if(!repeated.TryAdd(key,at)){if(repeated[key]==at)multiple++;repeated[key]=at;}
                        if(r.Pending && r.Signal.Valid)live[key]=r;else live.Remove(key);
                    }
                    if(live.Count==0){Check(!next||obs.Current.At>at,"orphan alert");continue;}
                    var observed=new HashSet<(int,int)>();
                    while(next && obs.Current.At==at)
                    {
                        var record=obs.Current;var b=record.Reading;var p=b.Signal;var slot=(p.Kind,p.Side);
                        Check(observed.Add(slot) && live[slot]==b.Source,"not final state on bar");
                        rows++;standard.Verify(b);
                        Check(b.Source.ObservedAt<=at && p.ExtremeTime+f.Width<=b.Source.ObservedAt &&
                            b.Turn.Extreme==p.ExtremeTime && b.Turn.Side==p.Side,"clock or draft");
                        double atr=f.Indicators[i].ATR, move=atr>0?(double)(f.Bars[i].Close-p.Price)*p.Side/atr:double.NaN;
                        Check(move.Equals(b.Move),"ATR or side");
                        bool isFirst=emitted.Add((p.Id,p.FollowLevel,ChanStage.First));
                        bool isSelected=b.Selected&&emitted.Add((p.Id,p.FollowLevel,ChanStage.Selected));
                        bool isQuick=b.Quick&&emitted.Add((p.Id,p.FollowLevel,ChanStage.Quick));
                        Check(isFirst==record.First && isSelected==record.Selected && isQuick==record.Quick,"duplicate or missing alert");
                        if(b.Wait==0)
                        {
                            updates++;
                            if(p.FollowLevel>0)
                            {
                                follow++;
                                int second=penCount-2*p.FollowLevel;
                                Check(second>=0 && pens[penCount-1].Time==p.LegStart,"follow origin");
                                // 重算全部已锁定笔，真实追加一笔，而非使用投影副本。
                                var copy=new SegmentBuilder();
                                var segs=new List<StrokeMark>();
                                var prefix=new List<StrokeMark>(penCount+1);
                                for(int pi=0;pi<penCount;pi++){prefix.Add(pens[pi]);copy.Add(prefix,pi,segs);}
                                Check(!segs.Any(x=>x.Time>pens[second].Time&&x.Time<p.ExtremeTime),"existing crossed follow");
                                prefix.Add(new StrokeMark(p.ExtremeTime,p.Price,-p.Side,at,pens[penCount-1].Chain));
                                copy.Add(prefix,penCount,segs);
                                bool crosses=segs.Any(x=>x.Time>pens[second].Time&&x.Time<p.ExtremeTime);
                                Check(crosses==b.Turn.Crosses,"shadow disagreement");
                                if(crosses)
                                {
                                    would++;
                                    var x=s.Outcome(b.Source,END);
                                    if(x.Status=="撤销" || x.Status=="极值变更")wouldCancel++;
                                    Check(x.Status!="原极值确认","hypothetical cross discarded eventual strict");
                                }
                            }
                        }
                        if(record.Quick && at>=LOCK && at+48*f.Width<=END)
                        {
                            fast++;
                            var outcome=s.Outcome(b.Source,at+48*f.Width);
                            if(outcome.Status!="原极值确认")
                            {
                                failures++;
                                string cause=outcome.Note;
                                outcomes[cause]=outcomes.GetValueOrDefault(cause)+1;
                                // 直接在原始高低价核验守位于哪一根首次失效。
                                if(cause.Contains("守位")||cause.Contains("中枢"))
                                {
                                    var breach=0L;
                                    for(int q=i+1;q<f.Bars.Length && q<=i+48;q++)
                                    {
                                        var candle=f.Bars[q];var price=p.Side>0?candle.Low:candle.High;
                                        bool violated=p.Side>0?price<p.Price:price>p.Price;
                                        if(p.Kind==3 && p.Center is {} z)violated|=p.Side>0?price<=z.High:price>=z.Low;
                                        if(p.Kind==2 && p.ReferencePrice is decimal stop)violated|=p.Side>0?price<stop:price>stop;
                                        if(violated){breach=candle.Time+f.Width;break;}
                                    }
                                    Check(breach==outcome.At,"misattributed breach instant");
                                }
                                if(period==5)activeCases.Add(record);
                            }
                        }
                        next=obs.MoveNext();
                    }
                    Check(observed.Count==live.Count,"missing row");
                }
                Check(!next && k==all.Length, "trace excess");
                log.WriteLine($"ROW {market[..3]} {period} {rows} {updates} {multiple} {follow} {would} {wouldCancel} {fast} {failures} {JsonSerializer.Serialize(outcomes)}");
                if(period==5)
                {
                    int cuts=0;
                    foreach(var a in activeCases)
                    {
                        var src=a.Reading.Source;
                        var outcome=s.Outcome(src,END);
                        var stop=outcome.At!.Value;
                        int index=a.Reading.Index;
                        Check(outcome.Note=="端点守位被突破","5m error attribution");
                        foreach(long cutoff in new[]{a.At-W,a.At,stop-W,stop,a.At+5*W,a.At+6*W}.Distinct())
                        {
                            var shortened=new TimeFrame(market,5,f.Bars[..f.Visible(cutoff)]);
                            var left=ChanView.Read(f,cutoff-180*W,cutoff);
                            var right=ChanView.Read(shortened,cutoff-180*W,cutoff);
                            Check(left.Notices.SequenceEqual(right.Notices) && left.Directions.SequenceEqual(right.Directions) &&
                               left.Resolutions.SequenceEqual(right.Resolutions),"prefix outcome leak");
                            Check(left.Directions.All(r=>r.At<=cutoff && r.At==r.NoticeAt+6*W),"6-bar leak");
                            Check(left.Resolutions.All(r=>r.At<=cutoff),"resolution leak");
                            cuts++;
                        }
                        // 在临界位置插入缺口，核对发现时刻和六根标注不能跨越缺口。
                        var broken=new TimeFrame(market,5,[..f.Bars[..(index+1)],..f.Bars[(index+2)..(index+20)]]);
                        var after=ChanView.Read(broken,a.At-W,a.At+15*W);
                        Check(after.Resolutions.Any(r=>r.Id==src.Signal.Id&&r.Version==src.Version&&r.At==a.At+2*W&&r.Reason=="行情断点"),"gap miss");
                        Check(!after.Directions.Any(r=>r.NoticeAt==a.At),"gap direction leak");
                    }
                    log.WriteLine($"CUT {market[..3]} {activeCases.Count} {cuts}");
                }
            }
        }
        log.WriteLine("AUDIT_OK");
        Console.WriteLine("CHAN_AUDIT_OK");
    }
}

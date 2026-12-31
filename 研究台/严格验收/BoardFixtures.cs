using MarketSync;
using System.Text.Json;

internal static class BoardFixtures
{
    const long M = Candle.Minute, Start = 1577836800000;
    const string Btc = "BTC-USDT-SWAP";
    static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);

    static void Check(bool value, string title)
    {
        if (!value) throw new InvalidDataException("盘面指标验收不符 · " + title);
    }

    static JsonElement Chart(FrameBook data, int tf, long at, int count = 125, MarketEnvironment? env=null) =>
        JsonSerializer.SerializeToElement(Views.Chart(data,tf,at,count,environment:env),Web);

    static PriceBar Ramp(int i) => new(Start+i*M,100+i,100+i,100+i,100+i,1+i);
    static bool Near(double value, double reference) => Math.Abs(value-reference) < 1e-8;

    internal static void Run()
    {
        var ramp = Enumerable.Range(0,260).Select(Ramp).ToArray();
        var book = new FrameBook(Btc,ramp);
        var f = book.Frame(1);
        var t = f.Indicators;
        Check(double.IsNaN(f.Kdj[7].J) && Near(f.Kdj[8].K,200d/3) && Near(f.Kdj[8].D,500d/9)
            && Near(f.Kdj[8].J,800d/9), "KDJ 9,3,3 初值");
        Check(double.IsNaN(t[13].ATR) && t[14].ATR==1 && t[14].Rsi14==100 && t[14].PlusDI==100
            && t[14].MinusDI==0 && double.IsNaN(t[26].ADX) && t[27].ADX==100, "Wilder 预热与单边序列");
        Check(double.IsNaN(t[18].BollMid) && Near(t[19].BollMid,109.5)
            && Near(t[19].BollUpper,109.5+2*Math.Sqrt(33.25)), "布林总体标准差");
        Check(double.IsNaN(t[19].High20) && t[20].High20==119 && t[20].Low20==100
            && BoardIndicators.PriorVolume(f,20)==10.5 && t[20].RelativeVolume==2, "量比和前高低不含本根");
        Check(Views.Classify(f,48).Name=="预热中" && Views.Classify(f,49).Side==1, "趋势门槛");
        var constant = new FrameBook(Btc,ramp.Select(b=>new PriceBar(b.Time,50,50,50,50,0)).ToArray()).Frame(1);
        Check(constant.Kdj[^1].J==50 && constant.Indicators[^1].Rsi14==50 &&
            double.IsNaN(constant.Indicators[^1].RelativeVolume) && BoardIndicators.PriorVolume(constant,20)==0,
            "平价与零量");
        var equal = ramp[..35].Select(b=>new PriceBar(b.Time,75980,75990.1m,75965.8m,75980,1)).ToArray();
        equal[^1]=equal[^1] with { High=76032.5m, Low=75923.4m };
        var outside = new FrameBook(Btc,equal).Frame(1).Indicators[^1];
        Check(outside.PlusDI==0 && outside.MinusDI==0 && outside.ADX==0, "上下各扩展 42.4 应保持中性");
        equal[^1]=equal[^1] with { High=76032.6m };
        outside = new FrameBook(Btc,equal).Frame(1).Indicators[^1];
        Check(outside.PlusDI>0 && outside.MinusDI==0, "高点多一跳应计正方向");
        var updates = new List<BoardChange>();
        BoardIndicators.CollectChanges(f,19,updates);
        Check(updates.Count==0,"预热不产生交叉");
        BoardIndicators.CollectChanges(f,20,updates);
        Check(updates.Count==1 && updates[0].Value==120 && updates[0].Level==119 &&
            updates[0].At==Start+21*M,"突破收盘与前高");
        var gap = new FrameBook(Btc,[.. ramp[..107],.. ramp[108..]]);
        var after = gap.Frame(1);
        var reset = new FrameBook(Btc,ramp[108..]).Frame(1);
        updates.Clear();
        BoardIndicators.CollectChanges(after,107,updates);
        Check(updates.Count==0,"不跨缺口比较指标");
        Check(after.Indicators[107..].SequenceEqual(reset.Indicators) && after.Kdj[107..].SequenceEqual(reset.Kdj)
            && after.Macd[107..].SequenceEqual(reset.Macd), "缺口后全部递推重置");
        var partial = Chart(gap,5,Start+111*M);
        Check(partial.GetProperty("closed").GetInt64()==Start+105*M && !partial.GetProperty("timely").GetBoolean()
            && partial.GetProperty("trend").GetProperty("name").GetString()=="收盘缺失", "缺分钟不能组成整柱");
        var resumed = Chart(gap,5,Start+118*M);
        Check(resumed.GetProperty("consecutive").GetInt32()==1 && resumed.GetProperty("closed").GetInt64()==Start+115*M
            && resumed.GetProperty("quote").GetProperty("last").GetInt64()==Start+118*M, "周期收盘与分钟报价分开");
        Check(Chart(book,1,book.End,30).GetProperty("readings")[29].GetRawText()==
            Chart(book,1,book.End,260).GetProperty("readings")[259].GetRawText(), "窗口大小不改变末柱读数");
        var ledger = new SignalLedger();
        var p = new SignalEvent(1,1,Start,Start+M,100,true,LegStart:Start-M);
        ledger.Reconcile([p],Start+M);
        ledger.Reconcile([p with { Price=99, ExtremeTime=Start+M, ConfirmedAt=Start+2*M }],Start+2*M);
        ledger.ObserveBar(new(Start+2*M,99,100,98,99,1), Start+3*M);
        ledger.Reconcile([p with { ConfirmedAt=Start+3*M }],Start+3*M);
        ledger.Final(p with { ConfirmedAt=Start+3*M });
        Check(ledger.CandidatesBetween(Start+M,Start+M).Single().Signal.Price==100
            && ledger.CandidatesBetween(Start+2*M,Start+2*M).Single().Signal.Price==99
            && !ledger.CandidatesBetween(Start+3*M,Start+3*M).Any()
            && ledger.EntryCandidates(Start,Start+3*M).Count()==2, "修订、撤销与同刻替换");
        Console.WriteLine("BOARD_FIXTURES_OK");
    }

    // 实际删除后缀的内存副本和保留完整后缀的回放必须逐字段相同，含结构和事件。
    internal static void Archive()
    {
        var root = MarketArchive.DataRoot();
        var archive = new MarketArchive(root,Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
        const long end = 1798253700000; // 2026-12-26 02:55 UTC
        foreach (var market in MarketArchive.Markets)
        {
            var env=MarketEnvironment.Load(archive,true);
            EnvironmentFixtures.Test(archive,env);
            var data = archive.Load(market,end,default);
            Check(data.End==end && data.Minutes.Length==712975 && data.Gaps.Length==0,market+" 行情底本");
            var frame = data.Frame(5);
            foreach (int period in FrameBook.Periods) ChanFixtures.Validate(data.Frame(period));
            ChanFixtures.Replay(data);
            var events = frame.Structure.Recent(end,80);
            var preview = events.Last(r=>frame.Structure.VisiblePreview(r));
            var final = events.Last(r=>r.Phase==SignalPhase.Confirmed);
            var cancel = events.Last(r=>r.Phase==SignalPhase.Withdrawn && !r.Screened);
            long[] cuts = [data.Begin+90*MarketArchive.Day+137*M, cancel.ObservedAt, preview.ObservedAt,
                final.ObservedAt-M, final.ObservedAt];
            int pairs = 0;
            foreach (long at in cuts.Distinct())
            {
                var prefix = new FrameBook(market,data.Minutes[..data.Cut(at)]);
                foreach (int tf in FrameBook.Periods)
                {
                    var full = Chart(data,tf,at,800,env);
                    var shortRun = Chart(prefix,tf,at,800,env);
                    Check(full.GetRawText()==shortRun.GetRawText(),$"{market} {tf}m {at} 截断复算");
                    PathFixtures.Archive(data,prefix,tf,at,env);
                    var f = data.Frame(tf);
                    var window = full.GetProperty("bars");
                    Check(full.GetProperty("pulses")[window.GetArrayLength()-1].GetRawText()==
                        JsonSerializer.Serialize(MarketLens.Read(data,f,f.LastClosed(at)),Web),"主图末柱研判");
                    long first = window[0][0].GetInt64();
                    long closed = full.GetProperty("closed").GetInt64();
                    Check(full.GetProperty("backdrop")[window.GetArrayLength()-1].GetRawText()==
                        JsonSerializer.Serialize(env.Badge(closed),Web),"盘面按收盘展示大盘");
                    var overlay = Views.Geometry(f,first,closed);
                    Check(overlay.Events.All(r=>r.At<=closed && r.Extreme+f.Width<=r.At &&
                        r.Close==f.Bars[f.LastClosed(r.At)].Close) && overlay.Pins.All(r=>r.At>first && r.Phase=="确认"),
                        "事件价格与首次可见时刻");
                    Check(overlay.Zones.All(z=>z.ConfirmedAt<=closed && !(z.EndKnown>closed))
                        && overlay.Pens.Concat(overlay.Segments).All(p=>p.ConfirmedAt<=closed),"结构确认时点");
                    var active = overlay.InitialPending.ToDictionary(r=>r.Kind*r.Side);
                    foreach (var group in overlay.Events.Reverse().Where(r=>r.At>first).GroupBy(r=>r.At))
                    {
                        foreach (var r in group)
                        {
                            if (r.Preview) active[r.Kind*r.Side]=r;
                            else active.Remove(r.Kind*r.Side);
                        }
                        var expected = f.Structure.Pending(group.Key).ToArray();
                        Check(active.Count==expected.Length && expected.All(r=>
                            active.TryGetValue(r.Signal.Kind*r.Signal.Side,out var version) &&
                            version.At==r.ObservedAt && version.Version==r.Version && version.Id==r.Signal.Id),
                            $"{market} {tf}m {group.Key} 在途版本");
                    }
                    pairs++;
                }
            }
            Console.WriteLine($"{market} {pairs} 组完整/截断比对通过，预判 {preview.ObservedAt}，确认 {final.ObservedAt}，撤销 {cancel.ObservedAt}");
        }
    }
}

using System.Text;
using MarketSync;

// 冻结后的补充压力测试。改变分桶相位或预热起点，不改参数，不参与配置选择。
internal static class Sensitivity
{
    const int Period=5;
    const long Width=Period*Candle.Minute;
    internal static void Run(MarketArchive archive,string folder)
    {
        using var output=new StreamWriter(Path.Combine(folder,"稳定性.csv"),false,new UTF8Encoding(true));
        output.WriteLine("币种,分桶偏移分钟,预热天数,方案,提示,命中,原极值确认率%,命中提前P50,严格点,提前覆盖,覆盖率%,全体平均提前,六根顺向%,与原分桶同刻同端点数");
        foreach (var market in MarketArchive.Markets)
        {
            var data=archive.Load(market,Replay.End,default);
            if(data.Begin!=Replay.Start || data.End!=Replay.End || data.Gaps.Length!=0)
                throw new InvalidDataException("固定行情区间不完整");
            var reference=data.Frame(Period);
            var referenceKeys=reference.Alerts.Select(Key).ToHashSet();
            Report(reference,0,Replay.Start);
            for(int offset=1;offset<Period;offset++)
            {
                var shifted=new List<PriceBar>();
                for(int i=offset;i+Period<=data.Minutes.Length;i+=Period)
                {
                    var bar=data.Minutes[i];
                    for(int j=1;j<Period;j++)bar=bar.Extend(data.Minutes[i+j]);
                    shifted.Add(bar);
                }
                Report(new TimeFrame(market,Period,shifted.ToArray()),offset,Replay.Start);
            }
            foreach(int days in new[]{30,60,105,180})
            {
                long from=Replay.Lock-days*MarketArchive.Day;
                Report(new TimeFrame(market,Period,reference.Bars[reference.Visible(from)..]),0,from);
            }
            Console.WriteLine($"{market} {data.Fingerprint(Replay.End)} 9 组分桶/预热完成");

            void Report(TimeFrame f,int shift,long from)
            {
                int warm=(int)((Replay.Lock-from)/MarketArchive.Day);
                var strict=f.Structure.Changes(Replay.Lock,Replay.End).Count(r=>r.Phase==SignalPhase.Confirmed && r.Signal.Valid);
                foreach(var stage in new[]{ChanStage.First,ChanStage.Selected,ChanStage.Quick})
                {
                    string name=stage switch{ChanStage.First=>"原始首报",ChanStage.Selected=>"精选预判",_=>"快验"};
                    int n=0,up=0,common=0,saved=0,covered=0;
                    List<int> ahead=[];
                    foreach(var a in f.Alerts)
                    {
                        if(a.At<Replay.Lock || (a.Stage&stage)==0)continue;
                        var b=a.Reading;
                        var expiry=a.At+Width*Replay.Horizon;
                        var result=f.Structure.Outcome(b.Source,Math.Min(Replay.End,expiry));
                        bool hit=result.Status=="原极值确认";
                        int lead=hit?(int)((result.At!.Value-a.At)/Width):0;
                        if(hit){saved+=lead;covered++;}
                        if(expiry>Replay.End)continue;
                        n++;
                        if(referenceKeys.Contains(Key(a)))common++;
                        if(hit)ahead.Add(lead);
                        if(Replay.Direction(f,b.Index,b.Signal.Side).Move>0)up++;
                    }
                    ahead.Sort();
                    int h=ahead.Count;
                    double? median=h>0?(ahead[(h-1)/2]+ahead[h/2])*.5:null;
                    output.WriteLine($"{market[..3]},{shift},{warm},{name},{n},{h},{Ratio(h,n,100)},{median},{strict},{covered},{Ratio(covered,strict,100)},{Ratio(saved,strict,1)},{Ratio(up,n,100)},{common}");
                }
            }
        }
    }

    static double? Ratio(int m,int n,int scale)=>n==0?null:Math.Round((double)m/n*scale,4);
    static (long,ChanStage,int,int,int,long,decimal) Key(ChanAlert a)
    {
        var p=a.Reading.Signal;
        return (a.At,a.Stage,p.Kind,p.Side,p.FollowLevel,p.ExtremeTime,p.Price);
    }
}

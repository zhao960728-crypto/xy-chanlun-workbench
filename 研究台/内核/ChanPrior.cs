namespace MarketSync;

// 在每个快验的实际发报时钟上，保留本周之前已经能逐条核对的本币记录。不参与触发或交易。
internal sealed record PriorCount(int Total,int Favorable,int Confirmed,int Weeks);
internal sealed record PriorPeriod(PriorCount Branch,PriorCount Point,PriorCount Regime);
internal sealed record PriorExample(int Key,long At,long WeekStart,PriorPeriod? Earlier,PriorPeriod? Later);

internal static class ChanPrior
{
    internal const string Version="chan-prior-1.0";
    internal const long Day=86_400_000, Week=7*Day, Period=26*Week;
    internal static long Monday(long at)=>(at+3*Day)/Week*Week-3*Day;

    readonly record struct Item(int Key,int Index,long At,bool Extension,int Type,string Regime);
    readonly record struct Result(bool Favorable,bool Confirmed);

    struct Counts
    {
        int total,positive,confirmed,weeks;
        long last;
        internal void Add(long time,Result result)
        {
            long monday=Monday(time);
            if(total==0 || last!=monday)weeks++;
            last=monday;
            total++;
            if(result.Favorable)positive++;
            if(result.Confirmed)confirmed++;
        }
        internal readonly PriorCount Read()=>new(total,positive,confirmed,weeks);
    }

    internal static PriorExample?[] Build(TimeFrame f)
    {
        if(f.Period!=5)return [];
        var all=f.PriceSources;
        var index=new PriorExample?[all.Length];
        var issued=new List<Item>();
        var mature=new List<Result>();
        long horizon=f.Width*48;
        for(int k=0;k<all.Length;k++)
        {
            var p=all[k];
            if(!p.Quick)continue;
            var mark=p.Version.Signal;
            var bg=ChanRegimes.Before(f,p.Index,k);
            var current=new Item(k,p.Index,bg.At,p.Check?.Extension??
                throw new InvalidDataException("首报分支缺失"), (mark.FollowLevel>0?4:mark.Kind)*mark.Side,bg.Regime);
            long end=Monday(bg.At);
            int first=p.Index+1-f.Indicators[p.Index].Count;
            long begin=f.Bars[first].Time+74*f.Width;

            // 严格到期才结算。周一零点恰好满 48 根的记录最早下一周进入。
            while(mature.Count<issued.Count && issued[mature.Count].At+horizon<end)
            {
                var item=issued[mature.Count];
                int i=item.Index;
                if(i+48>=p.Index || f.Bars[i+48].Time+f.Width!=item.At+horizon)
                {
                    // 跨断点的标签永远无效。ReadPeriod 另按连续性排除整个旧段。
                    mature.Add(default);
                    continue;
                }
                var origin=all[item.Key].Version;
                bool pos=(f.Bars[i+6].Close-f.Bars[i+1].Open)*origin.Signal.Side>0;
                bool ok=f.Structure.Outcome(origin,item.At+horizon).Status=="原极值确认";
                mature.Add(new(pos,ok));
            }

            PriorPeriod? ReadPeriod(long through)
            {
                long from=through-Period;
                if(begin>from)return null;
                Counts branch=new(),point=new(),regime=new();
                for(int j=mature.Count-1;j>=0;j--)
                {
                    var past=issued[j];
                    if(past.At<from)break;
                    if(past.At+horizon>=through || past.Extension!=current.Extension)continue;
                    var score=mature[j];
                    branch.Add(past.At,score);
                    if(past.Type!=current.Type)continue;
                    point.Add(past.At,score);
                    if(past.Regime==current.Regime)regime.Add(past.At,score);
                }
                return new(branch.Read(),point.Read(),regime.Read());
            }

            index[k]=new(k,bg.At,end,ReadPeriod(end-Period),ReadPeriod(end));
            issued.Add(current);
        }
        return index;
    }
}

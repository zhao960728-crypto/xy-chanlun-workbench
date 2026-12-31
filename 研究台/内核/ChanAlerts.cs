namespace MarketSync;

internal readonly record struct TurnProgress(int Index, long Extreme, int Side, int Span, bool Extending, bool Opposite,
    bool Crosses=false)
{
    // 只供五分钟方向观察，不参与成笔或原各层判定。
    internal decimal Clearance { get; init; }
    // 此刻仍会发生包含合并的标准尾柱。留存快照供收盘之后的分钟试算。
    internal decimal StandardHigh { get; init; }
    internal decimal StandardLow { get; init; }
}

// 这是收盘当时的观测，不能包含后来版本的价格、确认或撤销时间。
internal readonly record struct ChanSnapshot(SignalRevision Source, TurnProgress Turn, long At, double Move, int Wait, int Age)
{
    internal SignalEvent Signal => Source.Signal;
    internal int Index => Turn.Index;
    internal bool Projected => Turn.Span>=4 && Turn.Extending;
    internal bool Eligible => Turn.Extreme==Signal.ExtremeTime && Turn.Side==Signal.Side &&
        !(Signal.FollowLevel>0 && Turn.Crosses);
    internal bool Impulse => Eligible && Move>=1.5;
    internal bool Selected => Eligible && Projected;
    internal bool Quick => Eligible && ((Projected && Move>=2.5) || (Turn.Opposite && Move>=1.25));
}

[Flags]
internal enum ChanStage : byte { None=0, First=1, Selected=2, Quick=4 }
internal readonly record struct ChanAlert(ChanSnapshot Reading, ChanStage Stage)
{
    internal long At => Reading.At;
    internal bool First => (Stage & ChanStage.First)!=0;
    internal bool Selected => (Stage & ChanStage.Selected)!=0;
    internal bool Quick => (Stage & ChanStage.Quick)!=0;
}

internal static class ChanAlerts
{
    internal const string Version="chan-1.0";
    // 在盘面和复算程序中用同一条时序。每一层独立取编号首报，同柱可同时达标。
    // 编号由本市场本周期的腿、类别、方向和跟随层级确定，后续换极值不允许重发同一层。
    internal static IEnumerable<ChanAlert> Trace(TimeFrame f)
    {
        var s=f.Structure;
        var slots=new SignalRevision?[6];
        var sent=new Dictionary<(long Leg,int Kind,int Side,int Follow),ChanStage>();
        long previous=0;
        foreach (var turn in s.Progress)
        {
            int i=turn.Index;
            var b=f.Bars[i];
            long at=b.Time+f.Width;
            // 同收盘有多次修订时，只处理收盘结束仍有效的版本。
            foreach (var r in s.Changes(previous+1,at))
            {
                int k=(r.Signal.Kind-1)*2+(r.Signal.Side>0?0:1);
                slots[k]=r.Pending && r.Signal.Valid ? r : null;
            }
            previous=at;
            foreach (var slot in slots)
            {
                if (slot is not {} source) continue;
                var p=source.Signal;
                double unit=f.Indicators[i].ATR;
                double move=unit>0 && double.IsFinite(unit)?(double)(b.Close-p.Price)*p.Side/unit:double.NaN;
                int wait=(int)((at-source.ObservedAt)/f.Width);
                int age=(int)((at-p.ExtremeTime)/f.Width)-1;
                ChanSnapshot reading=new(source,turn,at,move,wait,age);
                var key=(p.LegStart??p.ExtremeTime,p.Kind,p.Side,p.FollowLevel);
                var previousStages=sent.GetValueOrDefault(key);
                var stages=ChanStage.First;
                if(reading.Selected)stages|=ChanStage.Selected;
                if(reading.Quick)stages|=ChanStage.Quick;
                var added=stages & ~previousStages;
                if(added!=ChanStage.None)sent[key]=previousStages|added;
                yield return new(reading,added);
            }
        }
    }
}

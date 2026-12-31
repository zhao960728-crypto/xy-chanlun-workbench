namespace MarketSync;

internal sealed record StudyRequest(string Market, int Tf, long At, int Days = 90,
    decimal Capital = 100m, decimal Fee = 4.5m, decimal Slip = 2m, decimal Funding = 1m,
    decimal Risk = 0.5m, decimal Atr = 1.5m, decimal Reward = 2m, int Hold = 12,
    string Sample = "all", string Direction = "both")
{
    internal void Validate()
    {
        MarketArchive.Validate(Market);
        FrameBook.Check(Tf);
        if (At <= 0 || At % Candle.Minute != 0 || Days is < 2 or > 730 || Capital is < 10 or > 100000000
            || Fee is < 0 or > 100 || Slip is < 0 or > 100 || Funding is < -100 or > 100
            || Risk is < 0.01m or > 10 || Atr is < 0.1m or > 10 || Reward is < 0.1m or > 10
            || Hold is < 1 or > 240 || Sample is not ("all" or "early" or "late")
            || Direction is not ("both" or "long" or "short"))
            throw new ArgumentException("参数超出允许范围，请检查天数、资金、费用与出场条件");
        if (!Market.EndsWith("-SWAP",StringComparison.Ordinal) && Direction == "short")
            throw new ArgumentException("现货模拟只允许做多");
    }
}

internal sealed record Fill(long Decision, long EntryAt, long ExitAt, int Side, string Label, string ExitReason,
    decimal SignalClose, decimal EntryOpen, decimal Entry, decimal Stop, decimal Target, decimal Exit,
    decimal Quantity, decimal Gross, decimal Fees, decimal Funding, decimal Net,
    string? SignalId, int? Version, long? ExtremeAt, decimal? Extreme, string? Market=null)
{
    // Gross is already measured using the adverse execution price. Never subtract this a second time.
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public decimal? ExitSlippage {get;init;}
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public ExecutionDetail? Execution {get;init;}
}
internal sealed record Day(long Begin, int Entries, decimal Net);
internal sealed record Equity(long At, decimal Amount);
internal sealed record Run(string Id, string Name, string Description, int Signals, int Busy, int Rejected,
    decimal Net, decimal Gross, decimal Fees, decimal Funding, decimal Drawdown, Day[] Dates, Equity[] Curve, Fill[] Trades)
{
    public int Entries => Trades.Length;
    public int ActiveDays => Dates.Count(x=>x.Entries>0);
    public int Wins => Trades.Count(x=>x.Net>0);
    public int Longs => Trades.Count(x=>x.Side>0);
    public decimal Daily => Entries/(decimal)Dates.Length;
    public decimal? WinRate => Entries == 0 ? null : Wins/(decimal)Entries;
    public decimal? Average => Entries == 0 ? null : Net/Entries;
    public int? Quotes {get;init;}
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public CostCheck? Costs {get;init;}
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public MarginStats? Risk {get;init;}
    [System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public CapitalPath? Path {get;init;}
}

internal sealed record Experiment(string Version, string Engine, string SampleNote, string Execution,
    StudyRequest Parameters, long WarmupFrom, long Start, long End, long Split, string DataSha256, Run[] Runs);

internal static class Study
{
    internal const string Version = "XY-R2.0.0";
    internal const string Execution =
        "单市场单仓。连续 50 根预热后按周期收盘决策，下一分钟开盘成交，双边均按不利滑点和单边手续费扣费。" +
        "按止损距离和双边成本限制每笔风险，名义金额不超过当时净值，允许小数数量。止损按 ATR14 倍数，止盈按止损距离倍数。" +
        "同分钟双触先止损，跳空止损按更差开盘，止盈按目标价，超时或期末按收盘退出。永续每 8 小时固定资金费，多付空收，负值反向。" +
        "每日按样本起点划分 24 小时，开单和整笔净额归入开仓日，回撤按分钟收盘净值。未模拟深度、排队、最小下单量或强平。";

    internal static Experiment Compare(FrameBook data, StudyRequest request, CancellationToken token=default)
    {
        request.Validate();
        if (request.Market != data.Id) throw new ArgumentException("市场与行情不一致");
        if (request.At > data.End) throw new ArgumentException("所选截止时间超出市场最新收盘");
        var p = data.Swap ? request : request with { Funding=0, Direction="long" };
        long begin = p.At-p.Days*MarketArchive.Day;
        long split = begin+p.Days*7/10*MarketArchive.Day;
        long start = p.Sample == "late" ? split : begin;
        long end = p.Sample == "early" ? split : p.At;
        var (first,until) = data.Continuous(start,end);
        var frame = data.Frame(p.Tf);
        int warm = frame.LastClosed(start);
        if (warm < 0 || frame.Indicators[warm].Count < 50)
            throw new InvalidDataException("区间前连续收盘不足 50 根，请减少天数或缩短周期");
        token.ThrowIfCancellationRequested();
        var rules = Signals.Build(frame,start,end);
        var runs = new Run[rules.Length];
        ParallelRun.For(0, rules.Length, token, idx =>
            runs[idx] = Replay(data, p, rules[idx], first, until, token));
        string note = p.Sample switch { "early"=>"历史前段 · 调参区", "late"=>"历史后段 · 留段复核", _=>"历史全段 · 探索" };
        return new(Version,"严格笔 · 固定核心 · MACD 柱面积 · UTC 合成 · 仅分钟底本",
            note + "。历史数据可能已参与研究，不作独立样本外或实盘表现。", Execution, p,
            data.Begin,start,end,split,data.Fingerprint(end),runs);
    }

    sealed record Position(Trigger Signal, decimal Raw, decimal Entry, decimal Qty,
        decimal Stop, decimal Target, decimal EntryFee)
    {
        internal decimal Funding;
        internal decimal Pnl(decimal mark) => Signal.Side*(mark-Entry)*Qty;
    }

    internal static Run Replay(FrameBook data, StudyRequest p, Rule rule, int first, int until, CancellationToken token)
    {
        const long M = Candle.Minute;
        var minutes = data.Minutes;
        long start = minutes[first].Time, end = minutes[until-1].Time+M;
        var days = Enumerable.Range(0,checked((int)((end-start+MarketArchive.Day-1)/MarketArchive.Day)))
            .Select(i=>new Day(start+i*MarketArchive.Day,0,0)).ToArray();
        var trades = new List<Fill>();
        var curve = new List<Equity>{new(start,p.Capital)};
        int step = Math.Max(1,(until-first)/480);
        decimal fee = p.Fee/10000m, slip = p.Slip/10000m, cash=p.Capital, peak=cash, dd=0;
        int next=0, busy=0, rejected=0;
        Position? live = null;
        for (int i=first; i<until; i++)
        {
            if ((i&4095)==0) token.ThrowIfCancellationRequested();
            ref readonly var b = ref minutes[i];
            long close = b.Time+M;
            while (next<rule.Signals.Length && rule.Signals[next].At <= b.Time)
            {
                var signal = rule.Signals[next++];
                int side = signal.Side;
                if (signal.At != b.Time) throw new InvalidDataException("决策后首个开盘缺失");
                if (live!=null) { busy++; continue; }
                if (cash<=0 || (p.Direction=="long" && side<0) || (p.Direction=="short" && side>0)
                    || (!data.Swap && side<0)
                    || (signal.Guard is {} point && SignalLedger.PriceBreach(point,b.Open,b.Open)!=null))
                { rejected++; continue; }
                decimal entry = b.Open*(1+side*slip), distance=signal.Atr*p.Atr;
                decimal stop = entry-side*distance, target = entry+side*distance*p.Reward;
                if (distance<=0 || stop<=0 || target<=0) { rejected++; continue; }
                decimal stopFill=stop*(1-side*slip);
                decimal risk=distance + stop*slip + (entry+stopFill)*fee;
                decimal quantity=Math.Min(cash/entry,cash*(p.Risk/100m)/risk);
                decimal entryFee=quantity*entry*fee;
                live = new(signal,b.Open,entry,quantity,stop,target,entryFee);
                cash-=entryFee;
            }
            if (live is {} pos)
            {
                int side=pos.Signal.Side;
                bool adverse=side>0 ? b.Low<=pos.Stop : b.High>=pos.Stop;
                bool favorable=side>0 ? b.High>=pos.Target : b.Low<=pos.Target;
                decimal exit=0;
                string reason="";
                if (adverse)
                {
                    bool gap = side*(b.Open-pos.Stop)<0;
                    exit = gap ? b.Open : pos.Stop;
                    reason = gap ? "跳空止损" : favorable ? "同分钟双触止损" : "止损";
                }
                else if (favorable) { exit=pos.Target; reason="止盈"; }
                else
                {
                    if (data.Swap && close%(480*M)==0)
                    {
                        decimal funding=pos.Qty*b.Close*side*p.Funding/10000m;
                        cash-=funding;
                        pos.Funding+=funding;
                    }
                    if (i==until-1 || close-pos.Signal.At>=p.Hold*FrameBook.Width(p.Tf))
                    { exit=b.Close; reason=i==until-1 ? "期末结算" : "到期"; }
                }
                if (exit>0)
                {
                    exit*=1-side*slip;
                    decimal gross=pos.Pnl(exit), exitFee=exit*pos.Qty*fee;
                    decimal fees=pos.EntryFee+exitFee, net=gross-fees-pos.Funding;
                    cash+=gross-exitFee;
                    var s=pos.Signal;
                    trades.Add(new(s.At,s.At,close,side,s.Label,reason,s.Close,pos.Raw,pos.Entry,pos.Stop,
                        pos.Target,exit,pos.Qty,gross,fees,pos.Funding,net,s.Id,s.Version,s.ExtremeAt,s.Extreme));
                    int d=(int)((s.At-start)/MarketArchive.Day);
                    days[d]=days[d] with { Entries=days[d].Entries+1, Net=days[d].Net+net };
                    live=null;
                }
            }
            decimal equity=cash+(live?.Pnl(b.Close)??0);
            peak=Math.Max(peak,equity);
            dd=Math.Max(dd,(peak-equity)/peak);
            if ((i-first+1)%step==0 || i==until-1) curve.Add(new(close,equity));
        }
        if (live!=null || next!=rule.Signals.Length || trades.Count+busy+rejected!=next ||
            days.Sum(x=>x.Entries)!=trades.Count || Math.Abs(cash-p.Capital-trades.Sum(t=>t.Net))>0.000001m)
            throw new InvalidDataException("逐笔、日统计或期末净值未通过核对");
        return new(rule.Id,rule.Name,rule.Description,next,busy,rejected,cash-p.Capital,
            trades.Sum(t=>t.Gross),trades.Sum(t=>t.Fees),trades.Sum(t=>t.Funding),dd,days,curve.ToArray(),trades.ToArray());
    }
}

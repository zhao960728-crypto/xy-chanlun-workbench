namespace MarketSync;

// 每一层只接收已经锁定的下层单元。每个特征序列用相反方向的单元寻找转折。
internal sealed class SegmentBuilder
{
    readonly record struct Proof(int Peak,bool Gap);
    sealed class FeatureSearch(int direction,int origin)
    {
        public readonly int Direction=direction,Origin=origin;
        int first=origin+2,next=origin+2;
        PriceRange? left,middle;
        int centerPeak=-1;
        decimal lastReturn;
        PriceRange? pendingRight;
        public Proof? Found {get;private set;}
        public int Candidate=>Found?.Peak??centerPeak;
        // 搜索游标的字段均为值类型，投影时独立推进，不改变正式线段。
        internal FeatureSearch Copy()=>(FeatureSearch)MemberwiseClone();
        public void Retry()
        {
            // 前一窗口不能构成分型。平移一个原始特征元素，重新处理可能属于下一分型的元素。
            first+=2;next=first;left=middle=pendingRight=null;Found=null;centerPeak=-1;
        }
        bool Beyond(decimal a,decimal b)=>Direction>0?a>b:a<b;
        decimal Tip(PriceRange r)=>Direction>0?r.High:r.Low;
        decimal Return(PriceRange r)=>Direction>0?r.Low:r.High;
        int TipIndex(PriceRange r)=>(int)(Direction>0?r.HighAt:r.LowAt);
        PriceRange Combine(PriceRange a,PriceRange b)
        {
            var merged=a.Merge(b,Direction>0);
            // 特征元素内同价保留第一次到达的位置。
            return merged with {HighAt=a.High==merged.High?a.HighAt:merged.HighAt,LowAt=a.Low==merged.Low?a.LowAt:merged.LowAt};
        }
        bool Accept()
        {
            var a=left!.Value;var b=middle!.Value;
            if(centerPeak-Origin<3)return false;
            bool gap=Direction>0?b.Low>a.High:b.High<a.Low;
            Found=new(centerPeak,gap);
            return true;
        }
        public bool Read(IReadOnlyList<StrokeMark> units,int through)
        {
            if(Found.HasValue)return true;
            while(next<=through)
            {
                int end=next;next+=2;
                var r=Leg(units,end);
                if(left is not PriceRange a){left=r;continue;}
                if(middle is not PriceRange b)
                {
                    // 左元素包住新元素时合并。新元素从外侧包住左元素时仍可能形成分型中间元素。
                    if(a.High>=r.High && a.Low<=r.Low){left=Combine(a,r);continue;}
                    if(Beyond(Tip(a),Tip(r))){Retry();continue;}
                    middle=r;centerPeak=TipIndex(r);lastReturn=Return(r);continue;
                }
                if(pendingRight is PriceRange right)
                {
                    bool extended=Beyond(Return(right),Return(r));
                    if(extended && Accept())return true;
                    Retry();continue;
                }
                // 同高且低点下破（同低且高点上破）时是独立的右特征，保留中元素的极值柱。
                bool equalTipBreak=Tip(b)==Tip(r) && Beyond(Return(b),Return(r));
                if(b.Includes(r) && !equalTipBreak)
                {
                    middle=Combine(b,r);centerPeak=TipIndex(middle.Value);lastReturn=Return(r);continue;
                }
                if(!Beyond(Tip(b),Tip(a)) || Beyond(Tip(r),Tip(b)) || !Beyond(Return(b),Return(r))){Retry();continue;}
                if(!Beyond(lastReturn,Return(r))){pendingRight=r;continue;}
                if(Accept())return true;
                Retry();
            }
            return false;
        }
        public bool HasDirectedMove(IReadOnlyList<StrokeMark> units)=>
            Beyond(units[Found!.Value.Peak].Price,units[Origin].Price);

    }

    readonly List<FeatureSearch> searches=new();
    sealed class WithDraft(IReadOnlyList<StrokeMark> units,StrokeMark draft) : IReadOnlyList<StrokeMark>
    {
        public int Count=>units.Count+1;
        public StrokeMark this[int index]=>index==units.Count?draft:units[index];
        public IEnumerator<StrokeMark> GetEnumerator()=>units.Append(draft).GetEnumerator();
        System.Collections.IEnumerator System.Collections.IEnumerable.GetEnumerator()=>GetEnumerator();
    }

    // 类二延续要求不跨上级段端点。只追加此刻已知的候选端点，检查若按此价成笔，原链会否断开。
    internal bool WouldCross(IReadOnlyList<StrokeMark> units,StrokeMark draft,int follow)
    {
        int second=units.Count-2*follow;
        if (follow<=0 || second<0 || units[second].Chain!=draft.Chain) return false;
        var copy=new SegmentBuilder { origin=origin,cursor=cursor,dir=dir,provisional=provisional,Direction=Direction };
        foreach(var search in searches)copy.searches.Add(search.Copy());
        List<StrokeMark> additional=[];
        copy.Add(new WithDraft(units,draft),units.Count,additional);
        return additional.Any(p=>p.Time>units[second].Time && p.Time<draft.Time);
    }
    int origin=-1,cursor,dir,provisional=-1;
    public int? Direction {get;private set;}
    public Sketch? Draft(IReadOnlyList<StrokeMark> units)
    {
        if(searches.Count==0)return null;
        int target=searches[0].Candidate;
        if(target<origin+3)target=provisional;
        if(target<origin+3 || (dir>0?units[target].Price<=units[origin].Price:units[target].Price>=units[origin].Price))return null;
        return new(units[origin],units[target],searches.Count>1);
    }
    static PriceRange Leg(IReadOnlyList<StrokeMark> units,int end)
    {
        var a=units[end-1];var b=units[end];
        return b.Side>0?new(b.Price,a.Price,end,end-1):new(a.Price,b.Price,end-1,end);
    }
    static bool Starts(IReadOnlyList<StrokeMark> units,int start)
    {
        var a=Leg(units,start+1);var b=Leg(units,start+2);var c=Leg(units,start+3);
        return Math.Max(a.Low,Math.Max(b.Low,c.Low))<Math.Min(a.High,Math.Min(b.High,c.High)) &&
            (units[start+3].Side>0?units[start+3].Price>units[start+1].Price:units[start+3].Price<units[start+1].Price);
    }
    void Begin(IReadOnlyList<StrokeMark> units,int start)
    {
        origin=start;dir=-units[start].Side;cursor=start+1;provisional=-1;
        searches.Clear();searches.Add(new(dir,start));
    }
    Proof? Advance(IReadOnlyList<StrokeMark> units,int end)
    {
        while(true)
        {
            var search=searches[^1];
            if(!search.Read(units,end))return null;
            var proof=search.Found!.Value;
            if(proof.Gap)
            {
                // 已形成的三个特征元素锁定其成员，后续反向特征负责验证缺口。
                searches.Add(new(-search.Direction,proof.Peak));
                continue;
            }
            int failed=0;while(failed<searches.Count && searches[failed].HasDirectedMove(units))failed++;
            if(failed==searches.Count)return searches[0].Found;
            // 若实际完成的反向转折连起点价格也未越过，这条候选无法连接成段。
            // 退回产生该候选的窗口，再用截至当前的证据寻找下一组分型。
            int restart=Math.Max(0,failed-1);
            searches[restart].Retry();searches.RemoveRange(restart+1,searches.Count-restart-1);
        }
    }
    public void Add(IReadOnlyList<StrokeMark> units,int last,List<StrokeMark> output)
    {
        if(origin<0)origin=last;
        if(searches.Count==0)
        {
            while(origin+3<=last && !Starts(units,origin))origin++;
            if(origin+3>last)return;
            Begin(units,origin);
        }
        while(cursor<=last)
        {
            int end=cursor++;var p=units[end];
            if(end>=origin+3 && p.Side==dir && (provisional<0 || (dir>0?p.Price>units[provisional].Price:p.Price<units[provisional].Price)))provisional=end;
            if(Advance(units,end) is not Proof turn)continue;
            long known=units[last].ConfirmedAt;
            if(Direction==null)output.Add(units[origin] with {ConfirmedAt=known});
            output.Add(units[turn.Peak] with {ConfirmedAt=known,Reason=turn.Gap?TurnReason.ReverseFeature:TurnReason.Feature});
            Direction=dir;Begin(units,turn.Peak);
        }
    }
}


using MarketSync;
internal sealed class IndependentBars
{
    readonly record struct Box(decimal L,decimal H,long LT,long HT)
    {
        public static bool Cover(Box a, Box b)=>(a.L<=b.L && b.H<=a.H)||(b.L<=a.L && a.H<=b.H);
        public static Box Merge(Box a,Box b,bool up)
        {
            decimal l=up?Math.Max(a.L,b.L):Math.Min(a.L,b.L);
            decimal h=up?Math.Max(a.H,b.H):Math.Min(a.H,b.H);
            return new(l,h,l==b.L?b.LT:a.LT,h==b.H?b.HT:a.HT);
        }
    }
    Box? prior;
    Box seedUp,seedDown;
    readonly List<Box> boxes=new();
    bool up;
    double last,atr;
    int count;
    public void Push(PriceBar bar)
    {
        double hi=(double)bar.High,lo=(double)bar.Low;
        if(count>0){
            double tr=Math.Max(hi,last)-Math.Min(lo,last);
            if(count>14)atr-=atr/14;
            atr+=tr;
        }
        last=(double)bar.Close;
        count++;
        var b=new Box(bar.Low,bar.High,bar.Time,bar.Time);
        if(boxes.Count==0)
        {
            if(prior is not {} a){prior=seedUp=seedDown=b;return;}
            if(Box.Cover(a,b))
            {
                prior=b;
                seedUp=Box.Merge(seedUp,b,true); seedDown=Box.Merge(seedDown,b,false);
                return;
            }
            up=b.H>a.H;
            boxes.Add(up?seedUp:seedDown);
        }
        if(Box.Cover(boxes[^1],b)){boxes[^1]=Box.Merge(boxes[^1],b,up);return;}
        up=b.H>boxes[^1].H;
        boxes.Add(b);
    }
    public void Verify(ChanSnapshot seen)
    {
        static void Test(bool valid,string what){if(!valid)throw new InvalidDataException(what);}
        var p=seen.Signal;
        int end=boxes.Count-1, turn=end-2;
        bool buy=p.Side>0;
        long Extreme(Box b)=>buy?b.LT:b.HT;
        decimal Value(Box b)=>buy?b.L:b.H;
        // 按候选的极值时刻反查当前已经完整的标准柱，不读取 StrokeDirection 内部游标。
        while(turn>=1 && Extreme(boxes[turn])!=p.ExtremeTime)turn--;
        Test(turn>=1 && Value(boxes[turn])==p.Price,"extreme/price anchor");
        int span=end-turn;
        Test(span==seen.Turn.Span,"count after inclusion");
        var pillar=boxes[turn];
        decimal ceiling=Math.Max(Math.Max(boxes[turn-1].H,pillar.H),boxes[turn+1].H);
        decimal floor=Math.Min(Math.Min(boxes[turn-1].L,pillar.L),boxes[turn+1].L);
        decimal high=decimal.MinValue,low=decimal.MaxValue;
        for(int j=turn+1;j<end;j++)
        {
            high=Math.Max(high,boxes[j].H);
            low=Math.Min(low,boxes[j].L);
        }
        var tail=boxes[end];var center=boxes[end-1];var left=boxes[end-2];
        bool extension=buy?tail.H>center.H && tail.H>ceiling && tail.H>=high && tail.L>p.Price:
            tail.L<center.L && tail.L<floor && tail.L<=low && tail.H<p.Price;
        Test(extension==seen.Turn.Extending,"extension");
        bool opposite=span>=5 && (buy?
            center.H>tail.H && center.H>left.H && center.L>tail.L && center.L>left.L &&
            center.H>ceiling && center.H==high && Math.Min(left.L,tail.L)>p.Price:
            center.L<tail.L && center.L<left.L && center.H<tail.H && center.H<left.H &&
            center.L<floor && center.L==low && Math.Max(left.H,tail.H)<p.Price);
        Test(opposite==seen.Turn.Opposite,"provisional pivot");
        double move=atr>0&&count>14?(last-(double)p.Price)*p.Side/(atr/14):double.NaN;
        Test((double.IsNaN(move)&&double.IsNaN(seen.Move))||Math.Abs(move-seen.Move)<1e-9,"independent ATR");
    }
}

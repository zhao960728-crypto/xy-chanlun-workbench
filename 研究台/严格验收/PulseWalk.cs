using System.Text.Json;
using MarketSync;

// 仓库底本上的五分钟 × 六根独立复算。只读内置收盘和封存参数，不接入桌面增量，不向策略发送信号。
internal static class PulseWalk
{
    const long Step=30*Candle.Minute;
    const int Horizon=6;
    static readonly (long Start,long End)[] Periods=[(1788220800000,1796083200000),(1796083200000,1798243200000)];

    sealed class Totals
    {
        public int N{get;private set;}
        public int First{get;private set;}
        public int Covered{get;private set;}
        public int Direction{get;private set;}
        public int NoBreak{get;private set;}
        public int Flat{get;private set;}
        double intervals,brier;
        public double MeanInterval=>intervals/N;
        public double MeanBrier=>brier/N;
        internal void Add(double lo,double mid,double hi,int up,int down,int count,double end,int first)
        {
            int inside=count-up-down;
            int choice=inside>=Math.Max(up,down)?0:up>=down?1:-1;
            N++;
            if(choice==first)First++;
            if(choice==0)NoBreak++;
            if(end==0)Flat++;
            if(mid*end>0)Direction++;
            if(lo<=end && end<=hi)Covered++;
            double Error(int k,int n)=>Math.Pow((double)n/count-(first==k?1:0),2);
            brier+=Error(1,up)+Error(0,inside)+Error(-1,down);
            intervals+=hi-lo+10*Math.Max(0,Math.Max(lo-end,end-hi));
        }
    }

    // 方向的朴素参照也必须在每个起点以前已知，不能倒看整个验证期重选多数。
    sealed class Comparisons(int majority)
    {
        public int TrainingSide=>majority;
        public int Up{get;private set;}
        public int Down{get;private set;}
        public int Inside{get;private set;}
        public int Majority{get;private set;}
        public int Continue{get;private set;}
        public int Revert{get;private set;}
        public int PriorMoved{get;private set;}
        public int WorldActive{get;private set;}
        public int WorldRight{get;private set;}
        public int ModelOnWorld{get;private set;}
        internal void Add(double y,int prior,int world,int actual,double mid)
        {
            if(y>0)Up++;
            if(y<0)Down++;
            if(actual==0)Inside++;
            if(y*majority>0)Majority++;
            if(y*prior>0)Continue++;
            if(y*prior<0)Revert++;
            if(prior!=0)PriorMoved++;
            if(world==0)return;
            WorldActive++;
            if(y*world>0)WorldRight++;
            if(y*mid>0)ModelOnWorld++;
        }
    }
    static int TrainingSide(TimeFrame f,PulsePack pack,long offset)
    {
        int balance=0;
        long t=(pack.TrainStart+Step-1)/Step*Step+offset;
        for(;t+Step<pack.Active;t+=Step)
        {
            int i=f.LastClosed(t);
            if(f.Indicators[i].ClosedAt!=t || f.Indicators[i+Horizon].ClosedAt!=t+Step)
                throw new InvalidDataException("方向参照的训练时钟不齐");
            balance+=Math.Sign(f.Bars[i+Horizon].Close-f.Bars[i].Close);
        }
        return Math.Sign(balance);
    }

    internal static void Run(bool phases)
    {
        string folder=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        var repo=new MarketArchive(MarketArchive.DataRoot(),folder);
        var env=MarketEnvironment.Load(repo,true);
        var pack=PulsePack.For(5)!;
        var pooled=new Totals();
        foreach(string market in MarketArchive.Markets)
        {
            var data=repo.Load(market,Periods[^1].End,default);
            if(data.End!=Periods[^1].End || data.Gaps.Length!=0)throw new InvalidDataException("请核对双币原始分钟行情");
            var f=data.Frame(5);
            foreach(var (from,until) in Periods)
            for(int minutes=0;minutes<=(phases?25:0);minutes+=5)
            {
                long offset=minutes*Candle.Minute;
                long start=from+offset,end=start+(until-start)/Step*Step;
                var naive=new Comparisons(TrainingSide(f,pack,offset));
                var methods=new Dictionary<string,Totals>{
                    ["legacy"]=new(),["local"]=new(),["slow"]=new(),["market"]=new()};
                var engine=new PulseForecast(data,f,f.LastClosed(start),f.LastClosed(end),Horizon,env,pack);
                PathStudy? study=null;
                for(long t=start;t<end;t+=Step)
                {
                    int i=f.LastClosed(t);
                    if((t-start)%(Step*PathStudy.TestCount)==0)
                        study=new PathStudy(f,f.LastClosed(Math.Min(t+Step*PathStudy.TestCount,end)),Horizon);
                    var view=engine.One(i);
                    if(view.Selected?.Mode!="market" || view.Local==null || view.Slow==null ||
                        view.TrainedThrough>=from || view.At!=t || f.Indicators[i+Horizon].ClosedAt!=t+Step ||
                        view.Fast?.Closed!=t/PulseMarket.Width*PulseMarket.Width || view.FourHour!=MarketEnvironment.CloseAt(t))
                        throw new InvalidDataException("校准方法或时钟不符");
                    var gates=MarketLens.Gates(f,i)!;
                    decimal p=f.Bars[i].Close;
                    double atr=f.Indicators[i].ATR;
                    int first=0;
                    for(int j=i+1;j<=i+Horizon && first==0;j++)
                    {
                        decimal v=f.Bars[j].Close;
                        first=v>gates.High?1:v<gates.Low?-1:0;
                    }
                    double y=(double)(f.Bars[i+Horizon].Close-p)/atr;
                    var prior=study!.WindowBaseline(i,first,y)??throw new InvalidDataException("缺原始窗口");
                    var b=prior.Score;
                    methods["legacy"].Add(b.Low,b.Middle,b.High,b.Upper,b.Lower,prior.N,y,first);
                    double Scale(double v)=>(v-(double)p)/atr;
                    naive.Add(y,Math.Sign(p-f.Bars[i-Horizon].Close),env.Badge(t).Direction,first,
                        Scale(view.Selected.Bands[^1].Median));
                    foreach(var q in new[]{view.Local,view.Slow,view.Selected})
                    {
                        var band=q.Bands[^1];
                        void Score(Totals totals)=>totals.Add(Scale(band.P10),Scale(band.Median),Scale(band.P90),
                            q.Upper,q.Lower,q.Total,y,first);
                        Score(methods[q.Mode]);
                        if(minutes==0 && q.Mode=="market")Score(pooled);
                    }
                }
                if(methods.Values.Any(x=>x.N!=(end-start)/Step || x.N!=x.Flat+naive.Up+naive.Down))
                    throw new InvalidDataException("同期样本不齐");
                Console.WriteLine(JsonSerializer.Serialize(new{market,from,until,minutes,start,end,methods,naive}));
            }
        }
        if(pooled.N!=11136 || pooled.First!=7658 || pooled.Covered!=9034 || pooled.Direction!=5724 ||
           Math.Abs(pooled.MeanBrier-.41551315147367623)>1e-10 ||
           Math.Abs(pooled.MeanInterval-6.524755515951929)>1e-8)
            throw new InvalidDataException("与封存验证结果不符");
        Console.WriteLine("PULSE_WALK_OK "+JsonSerializer.Serialize(pooled));
    }
}

using System.Text.Json;
using MarketSync;

// 固定一季只检验价格分布。每个窗口都从自己的时点选样，不按事后表现改变方法。
internal static class PathWalk
{
    internal static void Run(int quarter)
    {
        if (quarter is not (2 or 3)) throw new ArgumentException("复核季度无效");
        var from = new DateTimeOffset(2026,3*quarter-2,1,0,0,0,TimeSpan.Zero);
        long From=from.ToUnixTimeMilliseconds(), Until=from.AddMonths(3).ToUnixTimeMilliseconds();
        var archive = new MarketArchive(MarketArchive.DataRoot(),Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
        foreach (var name in MarketArchive.Markets)
        {
            var data = archive.Load(name,Until,default);
            if (data.End!=Until || data.Gaps.Length!=0) throw new InvalidDataException("验证行情不完整");
            var sha = data.Fingerprint(Until);
            foreach (int tf in FrameBook.Periods)
            {
                var frame = data.Frame(tf);
                int start = frame.LastClosed(From), end = frame.LastClosed(Until);
                foreach (int h in new[] {3,6,12,24})
                {
                    int total = (end-start)/h;
                    var blocks = new PathCheck[(total+PathStudy.TestCount-1)/PathStudy.TestCount][];
                    Parallel.For(0,blocks.Length,new ParallelOptions { MaxDegreeOfParallelism = 4 },k =>
                    {
                        int limit = Math.Min(total,(k+1)*PathStudy.TestCount);
                        int i = start+limit*h;
                        var result = new PathStudy(frame,i,h).Check();
                        long first = From+(long)k*PathStudy.TestCount*h*frame.Width;
                        blocks[k] = result.Scored.Where(row=>row.Start>=first).ToArray();
                    });
                    var tests = blocks.SelectMany(x=>x).OrderBy(x=>x.Start).ToArray();
                    var n = tests.Length;
                    var paired = tests.Where(x=>x.Recent!=null).ToArray();
                    if (n>total || tests.Any(x=>x.Start<From || x.Known>Until || x.Known-x.Start!=h*frame.Width ||
                        (x.Start-From)%(h*frame.Width)!=0) || tests.Zip(tests.Skip(1)).Any(q=>q.First.Known>q.Second.Start))
                        throw new InvalidDataException("复核窗口边界或重叠异常");
                    var row = new {
                        version=PathStudy.Version, market=name, tf, horizon=h, from=From, until=Until, sha,
                        total, count=n, omitted=total-n, covered=tests.Count(x=>x.Low<=x.Actual && x.Actual<=x.High),
                        sumError=tests.Sum(x=>x.Error), sumFlat=tests.Sum(x=>x.FlatError),
                        smaller=tests.Count(x=>x.Error<x.FlatError), larger=tests.Count(x=>x.Error>x.FlatError),
                        upper=tests.Count(x=>x.First>0), lower=tests.Count(x=>x.First<0),
                        paired=paired.Length, matchedInterval=paired.Sum(x=>x.Similar.IntervalScore),
                        recentInterval=paired.Sum(x=>x.Recent!.IntervalScore),
                        matchedRoute=paired.Sum(x=>x.Similar.RouteScore), recentRoute=paired.Sum(x=>x.Recent!.RouteScore),
                        matchedWidth=paired.Sum(x=>x.Similar.High-x.Similar.Low),recentWidth=paired.Sum(x=>x.Recent!.High-x.Recent.Low),
                        recentCovered=paired.Count(x=>x.Recent!.Covered),
                        first=tests.FirstOrDefault()?.Start, last=tests.LastOrDefault()?.Known
                    };
                    Console.WriteLine(JsonSerializer.Serialize(row));
                }
            }
        }
    }
}

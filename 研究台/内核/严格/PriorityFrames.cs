namespace MarketSync;

// Original vote directions are untouched. For the priority experiment only,
// reproduce the frame of the last active rule, including minority votes.
// Order: half-day cross, daily cross, BTC volume, ETH impulse, ETH cross.
internal static class PriorityFrames
{
    internal static int[][] Resolve(FiveMinuteStudy.Market[] pair)
    {
        var half=pair.Select(x=>FrameBook.Aggregate(x.Bars,720)).ToArray();
        var days=pair.Select(x=>FrameBook.Aggregate(x.Bars,1440)).ToArray();
        int size=pair[0].Bars.Length/5;
        int[][] frames=[new int[size],new int[size]];
        long start=pair[0].Bars[0].Time;
        for(int k=0;k<2;k++)
        {
            int count=0;
            for(int i=0;i<half[k].Length;i++)
            {
                long at=half[k][i].Time+720*Candle.Minute;
                int j=checked((int)((at-start)/(5*Candle.Minute)));
                if(j>=size)break;
                frames[k][j]=720;
                if(at%MarketArchive.Day!=0 || i==0)continue;
                if(count>=days[k].Length || days[k][count].Time+MarketArchive.Day!=at)
                    throw new InvalidDataException("日线未对齐");
                count++;
                var x=days[k].AsSpan(0,count);
                var y=days[1-k].AsSpan(0,count);
                if(k==0 && SwingModel.VolumeBreak(half[0].AsSpan(0,i+1))!=0)continue;
                if(SwingModel.Cross(x,y,SwingModel.Lookback)!=0 || k==1 &&
                    (SwingModel.Impulse(x,y)!=0 || SwingModel.Cross(x,y,SwingModel.EtherDays)!=0))
                    frames[k][j]=1440;
            }
        }
        return frames;
    }
}

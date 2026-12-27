namespace MarketSync;

internal static class HistoryIndex
{
    // 返回首个时间大于指定时刻的索引。端点时间、确认时间各自按升序保存。
    public static int After<T>(IReadOnlyList<T> rows,long time,Func<T,long> stamp)
    {
        int lo=0,hi=rows.Count;
        while(lo<hi){int mid=lo+(hi-lo)/2;if(stamp(rows[mid])<=time)lo=mid+1;else hi=mid;}
        return lo;
    }
}

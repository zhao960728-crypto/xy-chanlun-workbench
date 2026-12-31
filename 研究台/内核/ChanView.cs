namespace MarketSync;

internal sealed record ChanNotice(long At,long Seen,long Extreme,decimal Price,decimal Close,string Id,
    string Name,int Kind,int Side,int Version,int Follow,bool First,bool Enhanced,bool Selected,bool Quick,
    int Span,bool Opposite,double? Move,int Age,bool Crosses);
internal sealed record ChanResolution(string Id,int Version,long Seen,long At,string Status,string Reason);
internal sealed record ChanDirection(string Id,int Version,long NoticeAt,long At,decimal Open,decimal Close,decimal Move);
internal sealed record ChanLog(string Version,ChanNotice[] Notices,ChanResolution[] Resolutions,ChanDirection[] Directions);

internal static class ChanView
{
    // 提示是当根的事实。后续处置作为独立、按发生时刻排序的记录返回，绝不写回提示。
    internal static ChanLog Read(TimeFrame f,long from,long through)
    {
        var all=f.Alerts;
        int start=Math.Max(0,HistoryIndex.After(all,from,x=>x.At)-64);
        int end=HistoryIndex.After(all,through,x=>x.At);
        var notices=new ChanNotice[end-start];
        var checkedVersions=new HashSet<(string Id,int Version,long Seen)>();
        List<ChanResolution> changes=[];
        List<ChanDirection> directions=[];
        for(int i=start;i<end;i++)
        {
            var alert=all[i];
            var b=alert.Reading;
            var r=b.Source;
            var p=r.Signal;
            string id=p.Id;
            notices[i-start]=new(b.At,r.ObservedAt,p.ExtremeTime,p.Price,f.Bars[b.Index].Close,id,
                p.Name,p.Kind,p.Side,r.Version,p.FollowLevel,alert.First,alert.First && b.Impulse,
                alert.Selected,alert.Quick,b.Turn.Span,b.Turn.Opposite,
                double.IsFinite(b.Move)?b.Move:null,b.Age,p.FollowLevel>0 && b.Turn.Crosses);
            long known=b.At+6*f.Width;
            if(known<=through && b.Index+6<f.Bars.Length && f.Bars[b.Index+6].Time+f.Width==known)
            {
                decimal entry=f.Bars[b.Index+1].Open, close=f.Bars[b.Index+6].Close;
                directions.Add(new(id,r.Version,b.At,known,entry,close,(close/entry-1)*p.Side));
            }
            if(!checkedVersions.Add((id,r.Version,r.ObservedAt)))continue;
            var outcome=f.Structure.Outcome(r,through);
            if(outcome.At is long at)changes.Add(new(id,r.Version,r.ObservedAt,at,outcome.Status,outcome.Note));
        }
        return new(ChanAlerts.Version,notices,changes.OrderBy(x=>x.At).ToArray(),directions.ToArray());
    }
}

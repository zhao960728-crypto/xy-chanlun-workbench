using System.Globalization;
using System.Text.Json;
using MarketSync;

CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
CultureInfo.CurrentUICulture=CultureInfo.InvariantCulture;
if(args.Length>0 && args[0]=="regime-stream"){RegimeReplay.Export(args);return;}
if(args.Length>0 && args[0]=="minute-buckets"){MinuteBuckets.Export(args);return;}
if(args.Length>0 && args[0]=="minute-board"){MinuteBoard.Run(args);return;}
if(args.Length>0 && args[0]=="flow-board"){FlowBoard.Run(args);return;}
if(args.Length>0 && args[0] is "close-board" or "close-flow-board"){CloseBoard.Run(args);return;}
if(args.Length==3 && args[0]=="regime-board"){DirectionReplay.Board(args[1],args[2],true);return;}
if(args.Length==3 && args[0]=="direction-board"){DirectionReplay.Board(args[1],args[2]);return;}
if(args.Length>0 && args[0] is "direction" or "direction-frozen" or "direction-bars"){DirectionReplay.Run(args);return;}
if (args.Length!=2 || args[0] is not ("develop" or "verify" or "stress" or "audit"))
    throw new ArgumentException("参数为 develop、verify、stress 或 audit，以及新的输出目录");
bool final=args[0]=="verify";
string folder=Path.GetFullPath(args[1]);
if (Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
    throw new IOException("请使用空目录，避免覆盖先前的试验记录");
Directory.CreateDirectory(folder);
var archive=new MarketArchive(MarketArchive.DataRoot(),Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N")));
if(args[0]=="stress"){Sensitivity.Run(archive,folder);return;}
if(args[0]=="audit"){ChanAudit.Run(archive,folder);return;}
long end=final?Replay.End:Replay.Lock;
var inputs=new List<object>();
int[] frames=[5,15,30,60,240,1440,1];
foreach (var market in MarketArchive.Markets)
{
    var data=archive.Load(market,end,default);
    if (data.End!=end || data.Gaps.Length!=0 || data.Begin!=Replay.Start)
        throw new InvalidDataException(market+" 的行情区间不符合固定试验要求");
    var fingerprint=data.Fingerprint(end);
    inputs.Add(new {market,minutes=data.Minutes.Length,sha256=fingerprint,developmentSha256=data.Fingerprint(Replay.Lock)});
    Console.WriteLine($"{market} {data.Minutes.Length} 分钟 {fingerprint}");
    foreach (int tf in frames) Replay.Export(data.Frame(tf),end,folder);
}
var design=new {
    version=ChanAlerts.Version, mode=args[0], venue="OKX", inputs, frames, horizon=Replay.Horizon,
    start=Replay.Start, development=Replay.Begin, selection=Replay.Development, validation=Replay.Lock, end,
    clock="UTC ms. at/seen/resolved are closes. extreme is open.",
    execution="Signal study only. Next open to +6 close, +/- 1 ATR over 12 bars, adverse first. No trades, fees, slippage or funding."
};
File.WriteAllText(Path.Combine(folder,"design.json"),JsonSerializer.Serialize(design,new JsonSerializerOptions{WriteIndented=true}));

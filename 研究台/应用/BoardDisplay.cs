using System.Text.Json;

namespace XYResearch;

// 仅在用户选择“设为启动默认”时保存显示选项。与行情、策略参数和回放时刻分开。
internal sealed record BoardDisplay(string Osc, string Compare, bool Ema, bool Ema20, bool Ema50, bool Ema200,
    bool Boll, bool Channel, bool Chan, bool Pens, bool Segments, bool Zones, bool Points, bool Preview, bool VolumeMean,
    bool Selected=false, bool Quick=false, bool PriceWatch=false, bool Gates=true, bool Fan=true, bool Median=false,
    bool Pulse=true, bool PulseHour=false)
{
    const string FileName = "board-display-v1.json";
    static bool Known(string key) => key is "macd" or "rsi" or "kdj" or "dmi" or "atr" or "bbw";
    bool Valid => Known(Osc) && (Compare=="" || Known(Compare) && Osc!=Compare) &&
        (!Ema || Ema20 || Ema50 || Ema200) && (!Chan || Pens || Segments || Zones);

    internal static BoardDisplay? Load(string workspace, JsonSerializerOptions json)
    {
        try
        {
            var file = new FileInfo(Path.Combine(workspace,FileName));
            if (!file.Exists || file.Length>16384) return null;
            var display = JsonSerializer.Deserialize<BoardDisplay>(File.ReadAllBytes(file.FullName),json);
            return display is { Valid:true } ? display : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return null; }
    }

    internal void Save(string workspace, JsonSerializerOptions json)
    {
        if (!Valid) throw new ArgumentException("指标显示选项无效");
        string path=Path.Combine(workspace,FileName), temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            Directory.CreateDirectory(workspace);
            File.WriteAllBytes(temp,JsonSerializer.SerializeToUtf8Bytes(this,json));
            File.Move(temp,path,true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new InvalidDataException("未能保存盘面设置，请检查本机缓存目录的写入权限",e);
        }
        finally
        {
            try { if (File.Exists(temp)) File.Delete(temp); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) {}
        }
    }
}

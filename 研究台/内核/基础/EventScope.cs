namespace MarketSync;

internal enum InstrumentKey { Local, BtcSpot, EthSpot, BtcSwap, EthSwap }
internal readonly record struct EventScope(InstrumentKey Instrument,int Minutes,LinkBasis Depth,string? CustomSymbol=null)
{
    public static InstrumentKey Parse(string? id)=>id switch {
        "BTC-USDT"=>InstrumentKey.BtcSpot,"ETH-USDT"=>InstrumentKey.EthSpot,
        "BTC-USDT-SWAP"=>InstrumentKey.BtcSwap,"ETH-USDT-SWAP"=>InstrumentKey.EthSwap,_=>InstrumentKey.Local};
    public static EventScope Create(string? id,int minutes,LinkBasis depth)
    {
        var key=Parse(id);
        string? custom=key==InstrumentKey.Local && !string.IsNullOrWhiteSpace(id)?id.Trim().ToUpperInvariant():null;
        return new(key,minutes,depth,custom);
    }
    public bool Matches(string? id)=>CustomSymbol!=null
        ?string.Equals(CustomSymbol,id?.Trim(),StringComparison.OrdinalIgnoreCase)
        :Instrument==Parse(id);
    public string Prefix=>(CustomSymbol??(Instrument switch{InstrumentKey.BtcSpot=>"BTC-USDT",InstrumentKey.EthSpot=>"ETH-USDT",
        InstrumentKey.BtcSwap=>"BTC-USDT-SWAP",InstrumentKey.EthSwap=>"ETH-USDT-SWAP",_=>"LOCAL"}))+$"/{Minutes}m/L{(int)Depth}";
}

internal readonly record struct HigherAlignment(int Expected,int Known,int Up,int Down)
{
    public int Agree(int side)=>side>0?Up:Down;
    public bool Allows(int side)=>Known==Expected && Agree(side)==Expected;
}


# XY 交易研究台

在 Windows 上研究 OKX 的 BTC、ETH USDT 永续合约。使用随仓库提供的行情即可离线回测，无需交易账户。

| 页面 | 用途 |
| --- | --- |
| 盘面指标 | 切换币种、周期和回放时点，查看 K 线及信号 |
| 策略频率与收益 | 对比稳健组、激进组的日均开单数、净收益和回撤，导出复算数据 |
| 走势分析 | 对照多个周期的方向和结构 |

## 运行

使用 Windows x64、.NET 8 SDK 和 Microsoft Edge WebView2 运行时。在仓库根目录执行以下命令，首次构建需要还原依赖。

```powershell
dotnet run --project 研究台/应用/研究台.csproj -c Release
```

## 构建与验证

```powershell
dotnet build 研究台/XY研究台.sln -c Release
dotnet run --project 研究台/严格验收/严格验收.csproj -c Release --no-build
```

[项目说明](项目说明.md)列出了行情覆盖、成交假设和信号时点。历史模拟结果不保证未来收益。

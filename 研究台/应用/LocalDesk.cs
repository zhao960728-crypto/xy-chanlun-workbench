using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using MarketSync;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Hosting;

namespace XYResearch;

internal sealed class LocalDesk : IDisposable
{
    sealed record Comparison(long At,int Days,string Sample,string Cost,
        string Revision,string Aggressive,string AggressiveVersion)
    {
        internal object Evaluate(FrameBook btc,FrameBook eth,CancellationToken ct,MarketArchive data)
        {
            var request=new PortfolioRequest(At,Days,Sample,Cost,Revision);
            if(Aggressive is "strict" or "restart" or "boost" or "priority")
            {
                if(AggressiveVersion!=(Aggressive=="priority"?PriorityCatalog.Version:Aggressive=="boost"?BoostCatalog.Version:StrictStudy.Version))throw new ArgumentException("严格版参数已更新，请重新打开研究台");
                _=TwoClockStudy.Costs(Cost);
                var strict=Aggressive switch {"priority"=>PriorityCatalog.Selected,"boost"=>BoostCatalog.Selected,"restart"=>RestartCatalog.Selected,_=>StrictCatalog.Selected};
                return new StrictStudy(btc,eth,request,strict,ct,data).Report(Cost,ct);
            }
            if(AggressiveVersion!=GrowthStudy.Version)throw new ArgumentException("激进参数版本不匹配，请重新打开研究台");
            var spec=GrowthCatalog.Select(Aggressive);
            _=TwoClockStudy.Costs(Cost);
            return new GrowthStudy(btc,eth,request,spec,ct,data).Report(Cost,ct);
        }
    }
    readonly MarketArchive archive;
    static string RequireSwap(string market) => market is "BTC-USDT-SWAP" or "ETH-USDT-SWAP"
        ? market : throw new ArgumentException("研究台仅支持 BTC、ETH 的 USDT 永续");
    readonly WebApplication app;
    readonly QuoteSync sync;
    readonly string ticket = Convert.ToHexString(RandomNumberGenerator.GetBytes(24));
    readonly Dictionary<string,byte[]> assets = new();
    readonly object cacheLock = new();
    readonly Dictionary<string,Lazy<FrameBook>> cache = new();
    readonly LinkedList<string> order = new();
    readonly SemaphoreSlim work = new(2);
    readonly CancellationTokenSource stopping = new();
    readonly JsonSerializerOptions json = new(JsonSerializerDefaults.Web);
    string origin = "";
    internal string Link => origin+"/#"+ticket;

    internal LocalDesk(MarketArchive store)
    {
        archive = store;
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions {
            Args = [], EnvironmentName = "Production", ContentRootPath=AppContext.BaseDirectory });
        builder.Logging.ClearProviders();
        builder.Configuration.Sources.Clear();
        builder.WebHost.UseKestrel(options =>
        {
            options.AddServerHeader=false;
            options.Limits.MaxRequestBodySize=16*1024;
            options.Listen(IPAddress.Loopback,0);
        });
        app=builder.Build();
        sync=new(archive,Publish,stopping.Token);
        var assembly=typeof(LocalDesk).Assembly;
        foreach (string name in assembly.GetManifestResourceNames().Where(n => n.StartsWith("web/", StringComparison.Ordinal)))
        {
            using var data=assembly.GetManifestResourceStream(name)!;
            using var memory=new MemoryStream();
            data.CopyTo(memory);
            assets[name[3..]]=memory.ToArray();
        }
        app.Run(Respond);
        app.StartAsync().GetAwaiter().GetResult();
        origin=app.Urls.Single();
    }

    void Publish(string id,FrameBook? verified)
    {
        lock(cacheLock)
        {
            cache.Remove(id);
            order.Remove(id);
            if (verified!=null) Put(id,new Lazy<FrameBook>(verified));
        }
    }

    // All access to both the map and its eviction order is under cacheLock.
    void Put(string id, Lazy<FrameBook> item)
    {
        if (order.Count>=2)
        {
            cache.Remove(order.First!.Value);
            order.RemoveFirst();
        }
        cache.Add(id,item);
        order.AddLast(id);
    }

    FrameBook Get(string id)
    {
        MarketArchive.Validate(id);
        Lazy<FrameBook> item;
        lock(cacheLock)
        {
            if (!cache.TryGetValue(id,out item!))
            {
                Put(id,item=new(()=>archive.Load(id, FrameBook.Now,stopping.Token)));
            }
            else { order.Remove(id); order.AddLast(id); }
        }
        try { return item.Value; }
        catch
        {
            lock(cacheLock)
                if(cache.GetValueOrDefault(id)==item) Publish(id,null);
            throw;
        }
    }

    async Task Respond(HttpContext context)
    {
        var req=context.Request;
        var res=context.Response;
        var ct=context.RequestAborted;
        string path=req.Path.Value??"";
        if (path=="/") path="/index.html";
        res.Headers.CacheControl="no-store";
        res.Headers["X-Content-Type-Options"]="nosniff";
        res.Headers["Referrer-Policy"]="no-referrer";
        res.Headers.ContentSecurityPolicy="default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:";
        if (origin.Length==0 || req.Host.Value!=origin["http://".Length..] ||
            req.Headers.Origin.Count>0 && req.Headers.Origin!=origin)
        { res.StatusCode=403; return; }
        if (req.Method=="GET" && assets.TryGetValue(path,out var file))
        {
            res.ContentType=Path.GetExtension(path) switch
            {
                ".html"=>"text/html; charset=utf-8", ".css"=>"text/css; charset=utf-8",
                ".js"=>"text/javascript; charset=utf-8", ".svg"=>"image/svg+xml", _=>"application/octet-stream"
            };
            await res.Body.WriteAsync(file,ct);
            return;
        }
        if (req.Headers["X-XY-Session"]!=ticket)
        { res.StatusCode=403; return; }
        string id=req.Query["market"].ToString();
        try
        {
            if(id.Length>0 && id!=QuoteSync.Pair)RequireSwap(id);
            object payload;
            switch ((req.Method,path))
            {
                case ("GET","/api/info"):
                    long now=FrameBook.Now;
                    payload=new { now, periods=FrameBook.Periods,
                        markets=QuoteSync.Targets(QuoteSync.Pair).Select(m=>archive.Info(m,now)).ToArray(),
                        sync=sync.State,version=Study.Version,portfolioVersion=CrossYearModel.Version,
                        guardVersion=DrawdownBudget.Version,growthVersion=GrowthStudy.Version,strictVersion=StrictStudy.Version };
                    break;
                case ("GET","/api/status"): payload=sync.State; break;
                case ("POST","/api/sync"): payload=sync.Start(id); break;
                case ("POST","/api/stop"): sync.Stop(); payload=sync.State; break;
                case ("POST","/api/reload"):
                    foreach (var target in QuoteSync.Targets(id)) Publish(target,null);
                    payload=new {ok=true};
                    break;
                case ("GET","/api/chart"):
                case ("GET","/api/analysis"):
                case ("POST","/api/portfolio"):
                case ("POST","/api/study"):
                    Comparison? portfolio=path=="/api/portfolio" ? await req.ReadFromJsonAsync<Comparison>(json,ct)
                        ?? throw new ArgumentException("缺少组合参数") : null;
                    StudyRequest? p=path=="/api/study" ? await req.ReadFromJsonAsync<StudyRequest>(json,ct)
                        ?? throw new ArgumentException("缺少策略参数") : null;
                    if(p!=null){RequireSwap(p.Market);p.Validate();}
                    await work.WaitAsync(ct);
                    try
                    {
                        using var cancel=CancellationTokenSource.CreateLinkedTokenSource(ct,stopping.Token);
                        var data=Get(portfolio!=null ? "BTC-USDT-SWAP" : p?.Market??RequireSwap(id));
                        cancel.Token.ThrowIfCancellationRequested();
                        if (portfolio!=null) payload=portfolio.Evaluate(data,Get("ETH-USDT-SWAP"),cancel.Token,archive);
                        else if (p!=null) payload=Study.Compare(data,p,cancel.Token);
                        else
                        {
                            if (!int.TryParse(req.Query["tf"],out int tf) || !long.TryParse(req.Query["at"],out long at))
                                throw new ArgumentException("缺少收盘时间或周期");
                            if (at==0) at=data.End;
                            payload=path=="/api/analysis" ? Views.Analysis(data,tf,at)
                                : Views.Chart(data,tf,at,int.TryParse(req.Query["limit"],out int limit) ? limit : 180);
                        }
                    }
                    finally {work.Release();}
                    break;
                default: res.StatusCode=404; return;
            }
            await res.WriteAsJsonAsync(payload,json,ct);
        }
        catch (OperationCanceledException) when(ct.IsCancellationRequested || stopping.IsCancellationRequested) {}
        catch (Exception e) when(!res.HasStarted && !ct.IsCancellationRequested)
        {
            res.StatusCode=e is InvalidDataException or JsonException or ArgumentException or BadHttpRequestException ? 400 : 500;
            string error = e is InvalidDataException or ArgumentException ? e.Message :
                e is JsonException ? "策略参数格式无效" : "读取或计算失败，请检查行情并重试";
            await res.WriteAsJsonAsync(new {error},json,ct);
        }
    }

    public void Dispose()
    {
        stopping.Cancel();
        app.StopAsync(TimeSpan.FromSeconds(4)).GetAwaiter().GetResult();
        app.DisposeAsync().AsTask().GetAwaiter().GetResult();
        stopping.Dispose();
        work.Dispose();
    }
}

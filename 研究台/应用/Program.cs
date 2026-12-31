using System.Diagnostics;
using MarketSync;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace XYResearch;

internal static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        string? Value(string key)
        {
            int i=Array.IndexOf(args,key);
            if (i==-1) return null;
            if (i+1==args.Length) throw new ArgumentException(key+" 需要一个路径");
            return Path.GetFullPath(args[i+1]);
        }
        try
        {
            string root=MarketArchive.DataRoot(Value("--data"));
            var archive=new MarketArchive(root,Value("--workspace")??MarketArchive.StateRoot(root));
            using var desk=new LocalDesk(archive);
            if (args.Contains("--serve"))
            {
                Console.WriteLine(desk.Link);
                Console.Out.Flush();
                Console.ReadLine();
                return 0;
            }
            if (args.Contains("--browser"))
            {
                using var tray=new BrowserTray(desk.Link);
                Application.Run(tray);
                return 0;
            }
            var proof=Value("--capture");
            using var form=new DeskWindow(desk.Link,archive.Workspace,proof,args.Contains("--devtools"));
            Application.Run(form);
            return form.Status;
        }
        catch (Exception e)
        {
            if (args.Contains("--serve") || args.Contains("--capture")) Console.Error.WriteLine(e.Message);
            else MessageBox.Show(e.Message,"XY 研究台启动失败",MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }

    internal static void Browse(string address) =>
        Process.Start(new ProcessStartInfo(address) { UseShellExecute=true });
}

internal sealed class BrowserTray : ApplicationContext
{
    readonly NotifyIcon? icon;
    readonly ContextMenuStrip menu=new();
    readonly Icon? customIcon;
    bool disposed;

    internal BrowserTray(string address)
    {
        try
        {
            menu.Items.Add("打开研究台",null,(_,_)=>Program.Browse(address));
            menu.Items.Add("关闭本地研究台",null,(_,_)=>ExitThread());
            customIcon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            icon=new NotifyIcon { Icon=customIcon??SystemIcons.Application,
                Text="XY 研究台 · 右键关闭本地服务",ContextMenuStrip=menu,Visible=true };
            icon.DoubleClick+=(_,_)=>Program.Browse(address);
            Program.Browse(address);
        }
        catch
        {
            Dispose(true);
            throw;
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !disposed)
        {
            disposed=true;
            if (icon!=null) { icon.Visible=false; icon.Dispose(); }
            menu.Dispose();
            customIcon?.Dispose();
        }
        base.Dispose(disposing);
    }
}

internal sealed class DeskWindow : Form
{
    readonly WebView2 web=new() { Dock=DockStyle.Fill, DefaultBackgroundColor=Color.FromArgb(13,17,23) };
    readonly CancellationTokenSource closed=new();
    readonly Icon? customIcon;
    readonly string link,workspace;
    readonly string? capture;
    readonly bool devTools;
    bool disposed;
    internal int Status {get; private set;}

    internal DeskWindow(string url,string workspace,string? capture,bool devTools=false)
    {
        link=url; this.workspace=workspace; this.capture=capture; this.devTools=devTools;
        try
        {
            Text="XY 交易研究台";
            customIcon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Icon=customIcon;
            StartPosition=FormStartPosition.CenterScreen;
            BackColor=web.DefaultBackgroundColor;
            var screen=(Screen.PrimaryScreen??Screen.AllScreens.FirstOrDefault())?.WorkingArea
                ?? new Rectangle(0,0,1280,800);
            MinimumSize=new Size(860,610);
            ClientSize=new(Math.Min(1520,screen.Width-64),Math.Min(950,screen.Height-90));
            if (capture!=null)
            {
                StartPosition=FormStartPosition.Manual;
                Location=new Point(-30000,-30000);
                ShowInTaskbar=false;
                ClientSize=new Size(1440,900);
                Status=1;
            }
            Controls.Add(web);
            Shown+=LoadDesk;
        }
        catch
        {
            Dispose(true);
            throw;
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        closed.Cancel();
        base.OnFormClosing(e);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !disposed)
        {
            disposed=true;
            closed.Cancel();
        }
        base.Dispose(disposing);
        if (disposing)
        {
            if (!web.IsDisposed) web.Dispose();
            closed.Dispose();
            customIcon?.Dispose();
        }
    }

    async void LoadDesk(object? sender,EventArgs e)
    {
        var token=closed.Token;
        try
        {
            var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(workspace,"WebView"));
            if (IsDisposed || Disposing || web.IsDisposed || token.IsCancellationRequested) return;
            await web.EnsureCoreWebView2Async(env);
            if (IsDisposed || Disposing || web.IsDisposed || token.IsCancellationRequested) return;
            var core=web.CoreWebView2;
            if (core==null) return;
            core.Settings.AreDevToolsEnabled=devTools;
            core.Settings.IsStatusBarEnabled=false;
            core.Settings.AreDefaultContextMenusEnabled=false;
            core.Settings.IsZoomControlEnabled=true;
            core.Settings.IsPasswordAutosaveEnabled=false;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.NewWindowRequested+=(_,args)=>args.Handled=true;
            core.PermissionRequested+=(_,args)=>args.State=CoreWebView2PermissionState.Deny;
            string page=link.Split('#')[0];
            core.NavigationStarting+=(_,args)=>
            {
                if (args.Uri.Split('#')[0]!=page) args.Cancel=true;
            };
            core.WebMessageReceived+=(_,args)=>
            {
                if (args.Source.Split('#')[0]==page && args.WebMessageAsJson=="\"browser\"")
                    Program.Browse(link);
            };
            core.Navigate(link);
            if (capture==null) return;
            for (int i=0; i<150; i++)
            {
                await Task.Delay(200,token);
                if (IsDisposed || Disposing || web.IsDisposed || token.IsCancellationRequested) return;
                if (await core.ExecuteScriptAsync("document.body?.dataset.ready==='true'")!="true") continue;
                await Task.Delay(350,token);
                if (IsDisposed || Disposing || web.IsDisposed || token.IsCancellationRequested) return;
                await using var image=File.Open(capture,FileMode.CreateNew);
                await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,image);
                Status=0;
                break;
            }
            if (!IsDisposed && !Disposing && !token.IsCancellationRequested) Close();
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested || IsDisposed || Disposing) {}
        catch (Exception ex)
        {
            if (IsDisposed || Disposing || token.IsCancellationRequested) return;
            if (capture!=null) { Console.Error.WriteLine(ex.Message); Close(); return; }
            web.Visible=false;
            Text="XY 研究台 · 浏览器模式（关闭此窗口即停止服务）";
            ClientSize=new Size(860,610);
            var open=new Button { Text="在浏览器中打开研究台",Dock=DockStyle.Fill,ForeColor=Color.White,FlatStyle=FlatStyle.Flat };
            open.Click+=(_,_)=>Program.Browse(link);
            Controls.Add(open);
            Program.Browse(link);
        }
    }
}

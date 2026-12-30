using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class BabyMindWindow {
    internal const string Version = "0.11.2";
    [STAThread]
    internal static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("BabyMindWindow " + Version);
            return 0;
        }
        string profile = null, marker = null;
        int width = 1320, height = 860;
        try {
            if (args.Length % 2 != 0) return 2;
            for (int i = 0; i < args.Length; i += 2) {
                switch (args[i]) {
                    case "--profile": if (profile != null) return 2; profile = args[i+1]; break;
                    case "--ready": if (marker != null) return 2; marker = args[i+1]; break;
                    case "--width": width = int.Parse(args[i+1]); break;
                    case "--height": height = int.Parse(args[i+1]); break;
                    default: return 2;
                }
            }
            if (String.IsNullOrEmpty(profile) || String.IsNullOrEmpty(marker) ||
                !Path.IsPathRooted(profile) || !Path.IsPathRooted(marker) ||
                width < 640 || width > 7680 || height < 420 || height > 4320)
                return 2;
            // A GUI subsystem process has redirected stdin but no console.
            // Decode the pipe directly instead of setting a console codepage.
            string raw;
            using (var input = new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true),false,4096))
                raw=input.ReadLine();
            Uri url;
            if (!Uri.TryCreate(raw, UriKind.Absolute, out url) ||
                url.Scheme != Uri.UriSchemeHttp || url.Host != "127.0.0.1" ||
                url.IsDefaultPort || !String.IsNullOrEmpty(url.UserInfo) || url.AbsolutePath != "/")
                return 2;
            Directory.CreateDirectory(profile);
            try { NativeMethods.SetProcessDpiAwarenessContext(new IntPtr(-4)); }
            catch (EntryPointNotFoundException) { }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new Window(url, profile, marker, width, height)) {
                Application.Run(window);
                return window.ExitResult;
            }
        } catch (Exception ex) {
            Console.Error.WriteLine("startup " + ex.GetType().FullName + " " + ex.HResult.ToString("X8") + " " + ex.StackTrace);
            WriteMarker(marker, "failed");
            return 2;
        }
    }
    internal static void WriteMarker(string marker, string value) {
        try { if (!String.IsNullOrEmpty(marker)) File.WriteAllText(marker, value, new UTF8Encoding(false)); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
internal sealed class Window : Form {
    const int WM_NCCALCSIZE=0x0083, WM_NCHITTEST=0x0084, WM_NCMOUSEMOVE=0x00A0, WM_NCMOUSELEAVE=0x02A2;
    const int WM_NCLBUTTONDOWN=0x00A1, WM_NCLBUTTONUP=0x00A2, WM_NCLBUTTONDBLCLK=0x00A3;
    const int WM_ACTIVATE=0x0006, WM_SIZE=0x0005, WM_DPICHANGED=0x02E0, WM_DWMCOMPOSITIONCHANGED=0x031E;
    const int WM_SHOWWINDOW=0x0018, HTCLIENT=1, HTLEFT=10, HTRIGHT=11, HTTOP=12, HTTOPLEFT=13, HTTOPRIGHT=14;
    const int HTBOTTOM=15, HTBOTTOMLEFT=16, HTBOTTOMRIGHT=17, HTMINBUTTON=8, HTMAXBUTTON=9, HTCLOSE=20;
    const uint SWP_FRAMECHANGED=0x20, SWP_NOACTIVATE=0x10, SWP_NOZORDER=0x04, SWP_NOMOVE=0x02, SWP_NOSIZE=0x01;
    const int SM_CXSIZEFRAME=32, SM_CYSIZEFRAME=33, SM_CXPADDEDBORDER=92;
    const int DWMWA_CAPTION_BUTTON_BOUNDS=5, DWMWA_USE_IMMERSIVE_DARK_MODE=20, DWMWA_CAPTION_COLOR=35, DWMWA_TEXT_COLOR=36;
    readonly Uri url;
    readonly string profile, marker;
    readonly WebView2 view;
    bool custom, initialized, ready, failed, closing, night, minimized;
    int dpi=96, reservedWidth=150, reservedHeight=32;
    Rectangle lastClip=Rectangle.Empty, lastBounds=Rectangle.Empty;
    string lastVisibility="";
    int previousSizeState=0, normalDpi=96;
    Size normalWindowSize=Size.Empty;
    bool restorePending=false;
    internal int ExitResult { get { return ready && !failed ? 0 : 2; } }
    internal Window(Uri url, string profile, string marker, int width, int height) {
        this.url=url; this.profile=profile; this.marker=marker;
        Text="BabyMind · 松果看护";
        StartPosition=FormStartPosition.CenterScreen;
        Size=new Size(width,height);
        MinimumSize=new Size(480,420);
        FormBorderStyle=FormBorderStyle.Sizable;
        MinimizeBox=true; MaximizeBox=true; ControlBox=true; ShowInTaskbar=true;
        AutoScaleMode=AutoScaleMode.None;
        // Keep the normal overlapped window styles. If DWM is unavailable, the
        // Python launcher will retain the existing browser-based fallback.
        bool enabled=false;
        custom=NativeMethods.DwmIsCompositionEnabled(out enabled)==0 && enabled;
        if (!custom) throw new InvalidOperationException("DWM unavailable");
        try { Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        BackColor=Color.FromArgb(0xf6,0xf2,0xe9);
        view=new WebView2();
        view.Name="BabyMindWebView";
        view.AccessibleName="BabyMind";
        view.TabStop=true;
        view.DefaultBackgroundColor=BackColor;
        Controls.Add(view);
        Shown+=async (sender, e)=>await InitializeBrowser();
    }
    protected override void OnHandleCreated(EventArgs e) {
        base.OnHandleCreated(e);
        if (!custom) return;
        UpdateMetrics();
        ExtendFrame();
        NativeMethods.SetWindowPos(Handle,IntPtr.Zero,0,0,0,0,
          SWP_FRAMECHANGED|SWP_NOACTIVATE|SWP_NOZORDER|SWP_NOMOVE|SWP_NOSIZE);
        ApplyPalette();
    }
    protected override void OnResize(EventArgs e) {
        base.OnResize(e);
        if (view!=null && IsHandleCreated) LayoutFrame();
    }
    protected override void OnVisibleChanged(EventArgs e) {
        base.OnVisibleChanged(e);
        NotifyVisibility();
    }
    protected override void OnFormClosing(FormClosingEventArgs e) {
        closing=true;
        if (!ready && !failed && e.CloseReason==CloseReason.UserClosing)
            BabyMindWindow.WriteMarker(marker,"closed");
        base.OnFormClosing(e);
    }
    void UpdateMetrics() {
        if (!IsHandleCreated) return;
        try { dpi=(int)NativeMethods.GetDpiForWindow(Handle); }
        catch (EntryPointNotFoundException) { dpi=96; }
        if (dpi<96 || dpi>480) dpi=96;
        MinimumSize=new Size(Scale(480),Scale(420));
    }
    int Scale(int logical) { return (int)Math.Ceiling(logical*dpi/96.0); }
    int Logical(int device) { return (int)Math.Ceiling(device*96.0/dpi); }
    int Metric(int metric) {
        try { return NativeMethods.GetSystemMetricsForDpi(metric,(uint)dpi); }
        catch (EntryPointNotFoundException) { return NativeMethods.GetSystemMetrics(metric); }
    }
    int EdgeX() { return Math.Max(Scale(5),Metric(SM_CXSIZEFRAME)+Metric(SM_CXPADDEDBORDER)); }
    int EdgeY() { return Math.Max(Scale(5),Metric(SM_CYSIZEFRAME)+Metric(SM_CXPADDEDBORDER)); }
    void ExtendFrame() {
        if (!custom || !IsHandleCreated) return;
        NativeMethods.MARGINS margins = new NativeMethods.MARGINS();
        // One composition pixel preserves DWM frame semantics without placing a white glass band behind the integrated caption.
        margins.cyTopHeight=1;
        if (NativeMethods.DwmExtendFrameIntoClientArea(Handle,ref margins)!=0) {
            if (!ready) failed=true;
        }
    }
    void ApplyPalette() {
        if (!IsHandleCreated) return;
        Color bg=night ? Color.FromArgb(0x0f,0x15,0x13) : Color.FromArgb(0xf6,0xf2,0xe9);
        Color fg=night ? Color.FromArgb(0xe5,0xed,0xe7) : Color.FromArgb(0x2f,0x40,0x38);
        BackColor=bg;
        if (view!=null) view.DefaultBackgroundColor=bg;
        int value=night?1:0;
        NativeMethods.DwmSetWindowAttribute(Handle,DWMWA_USE_IMMERSIVE_DARK_MODE,ref value,4);
        value=ColorTranslator.ToWin32(bg);
        NativeMethods.DwmSetWindowAttribute(Handle,DWMWA_CAPTION_COLOR,ref value,4);
        value=ColorTranslator.ToWin32(fg);
        NativeMethods.DwmSetWindowAttribute(Handle,DWMWA_TEXT_COLOR,ref value,4);
        Invalidate();
    }
    int hotCaption=0, pressedCaption=0;
    int CaptionButtonAt(Point point) {
        var rect=CaptionBounds();
        if (!rect.Contains(point) || rect.Width<3) return 0;
        int idx=Math.Min(2,(point.X-rect.Left)*3/rect.Width);
        return idx==0?HTMINBUTTON:idx==1?HTMAXBUTTON:HTCLOSE;
    }
    Point MessagePoint(IntPtr lp, bool screen) {
        long p=lp.ToInt64();
        var pt=new Point((short)(p & 0xffff),(short)((p>>16)&0xffff));
        return screen?PointToClient(pt):pt;
    }
    void ReleaseCaption() {
        pressedCaption=0;
        if(Capture)Capture=false;
        Invalidate(CaptionBounds());
    }
    protected override void OnPaint(PaintEventArgs e) {
        base.OnPaint(e);
        if (!custom || !IsHandleCreated || WindowState==FormWindowState.Minimized) return;
        // Some opaque WinForms client frames retain DWM hit zones but never
        // composite their glyphs. Paint in precisely those OS-owned spaces;
        // the system still receives real non-client hit codes and system commands.
        Rectangle cap=CaptionBounds();
        if (cap.IsEmpty) return;
        bool high=SystemInformation.HighContrast;
        Color back=high ? SystemColors.Window : BackColor;
        Color fg=high ? SystemColors.WindowText : (night?Color.FromArgb(229,237,231):Color.FromArgb(47,64,56));
        using(var baseBrush=new SolidBrush(back)) e.Graphics.FillRectangle(baseBrush,cap);
        int[] codes={HTMINBUTTON,HTMAXBUTTON,HTCLOSE};
        for(int k=0;k<3;k++) {
            int left=cap.Left+k*cap.Width/3,right=cap.Left+(k+1)*cap.Width/3;
            var slot=Rectangle.FromLTRB(left,cap.Top,right,cap.Bottom);
            bool hot=hotCaption==codes[k];
            if(hot) using(var b=new SolidBrush(high?SystemColors.Highlight:k==2?Color.FromArgb(196,43,28):
                        night?Color.FromArgb(55,65,62):Color.FromArgb(224,227,222))) e.Graphics.FillRectangle(b,slot);
            int d=Scale(10), x=(left+right-d)/2, y=cap.Top+(cap.Height-d)/2;
            using(var pen=new Pen(hot&&(k==2||high)?(high?SystemColors.HighlightText:Color.White):fg,Math.Max(1,Scale(1)))) {
                if(k==0) e.Graphics.DrawLine(pen,x,y+d/2,x+d,y+d/2);
                else if(k==1 && !NativeMethods.IsZoomed(Handle)) e.Graphics.DrawRectangle(pen,x,y,d,d);
                else if(k==1) {
                    int a=Scale(2);e.Graphics.DrawLine(pen,x+a,y,x+d,y);
                    e.Graphics.DrawLine(pen,x+d,y,x+d,y+d-a);
                    e.Graphics.DrawRectangle(pen,x,y+a,d-a,d-a);
                } else {
                    e.Graphics.DrawLine(pen,x,y,x+d,y+d);
                    e.Graphics.DrawLine(pen,x+d,y,x,y+d);
                }
            }
        }
    }
    Rectangle CaptionBounds() {
        if (!IsHandleCreated) return Rectangle.Empty;
        NativeMethods.RECT caption, outer;
        NativeMethods.POINT origin=new NativeMethods.POINT();
        if (NativeMethods.DwmGetWindowAttribute(Handle,DWMWA_CAPTION_BUTTON_BOUNDS,out caption,
            Marshal.SizeOf(typeof(NativeMethods.RECT)))==0 && caption.Right>caption.Left &&
            NativeMethods.GetWindowRect(Handle,out outer) && NativeMethods.ClientToScreen(Handle,ref origin)) {
            Rectangle r=Rectangle.FromLTRB(caption.Left+outer.Left-origin.X,caption.Top+outer.Top-origin.Y,
              caption.Right+outer.Left-origin.X,caption.Bottom+outer.Top-origin.Y);
            if (r.Width>=Scale(80) && r.Width<=Scale(300) && r.Height>=Scale(18) && r.Height<=Scale(90)
                && r.Right>=ClientSize.Width-Scale(24))
                return r;
        }
        // Before the window is visible DWM may not have calculated a rect.
        // Reserve a conservative width until it reports the real bounds.
        return new Rectangle(Math.Max(0,ClientSize.Width-Scale(154)),0,Scale(154),Scale(40));
    }
    void LayoutFrame() {
        if (view==null || !IsHandleCreated || closing || WindowState==FormWindowState.Minimized) return;
        int ex=NativeMethods.IsZoomed(Handle)?0:EdgeX(), ey=NativeMethods.IsZoomed(Handle)?0:EdgeY();
        Rectangle bounds=new Rectangle(ex,ey,Math.Max(1,ClientSize.Width-2*ex),Math.Max(1,ClientSize.Height-2*ey));
        Rectangle native=CaptionBounds();
        Rectangle clip=Rectangle.FromLTRB(native.Left-bounds.Left-Scale(3), Math.Max(0,native.Top-bounds.Top),
           bounds.Width, Math.Max(0,native.Bottom-bounds.Top+Scale(2)));
        clip=Rectangle.Intersect(new Rectangle(Point.Empty,bounds.Size),clip);
        int w=Logical(Math.Max(0,bounds.Width-clip.Left));
        int h=Logical(Math.Max(0,clip.Bottom));
        bool geometryChanged=w!=reservedWidth || h!=reservedHeight;
        reservedWidth=Math.Max(150,w); reservedHeight=Math.Max(32,h);
        if (view.Bounds!=bounds) view.Bounds=bounds;
        if (lastClip!=clip || lastBounds!=bounds) {
            var region=new Region(new Rectangle(Point.Empty,bounds.Size));
            if (!clip.IsEmpty) region.Exclude(clip);
            Region old=view.Region;
            view.Region=region;
            if (old!=null) old.Dispose();
            lastClip=clip;
            lastBounds=bounds;
        }
        if (initialized && geometryChanged) SendGeometry();
    }
    bool Local(Uri candidate) {
        return candidate!=null && candidate.Scheme==Uri.UriSchemeHttp &&
          candidate.Host==url.Host && candidate.Port==url.Port && String.IsNullOrEmpty(candidate.UserInfo);
    }
    bool Local(string raw) {
        Uri candidate; return Uri.TryCreate(raw,UriKind.Absolute,out candidate) && Local(candidate);
    }
    async Task InitializeBrowser() {
        try {
            if (failed) throw new InvalidOperationException("DWM failed");
            var options=new CoreWebView2EnvironmentOptions("--disable-background-networking --disable-sync --no-first-run");
            var env=await CoreWebView2Environment.CreateAsync(null,profile,options);
            await view.EnsureCoreWebView2Async(env);
            if (closing) return;
            var core=view.CoreWebView2;
            core.Settings.IsNonClientRegionSupportEnabled=true;
            core.Settings.AreHostObjectsAllowed=false;
            core.Settings.AreDevToolsEnabled=false;
            core.Settings.IsWebMessageEnabled=true;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.Settings.IsPasswordAutosaveEnabled=false;
            // Never grant microphone permission automatically. Default browser
            // permission UI remains in charge after explicit app interaction.
            core.PermissionRequested+=(s,e)=>{
                if (!Local(e.Uri) || (e.PermissionKind!=CoreWebView2PermissionKind.Microphone && e.PermissionKind!=CoreWebView2PermissionKind.Camera))
                    e.State=CoreWebView2PermissionState.Deny;
            };
            core.NavigationStarting+=(s,e)=>{
                if (!Local(e.Uri)) {
                    e.Cancel=true;
                    if (e.IsUserInitiated) OpenExplicitLink(e.Uri);
                }
            };
            core.NewWindowRequested+=(s,e)=>{
                e.Handled=true;
                if (e.IsUserInitiated) {
                    if (Local(e.Uri)) core.Navigate(e.Uri);
                    else OpenExplicitLink(e.Uri);
                }
            };
            core.FrameNavigationStarting+=(s,e)=>{ if (!Local(e.Uri)) e.Cancel=true; };
            core.WebMessageReceived+=(s,e)=>{
                if (!Local(e.Source)) return;
                string msg;
                try { msg=e.TryGetWebMessageAsString(); } catch (ArgumentException) { return; }
                if (msg=="theme:night" || msg=="theme:day") {
                    night=msg=="theme:night"; ApplyPalette();
                }
            };
            core.ProcessFailed+=(s,e)=>{ failed=true; BeginInvoke(new Action(()=>Close())); };
            core.NavigationCompleted+=(s,e)=>{
                if (!e.IsSuccess || !Local(core.Source)) {
                    if (!ready) { failed=true; BabyMindWindow.WriteMarker(marker,"failed"); Close(); }
                    return;
                }
                LayoutFrame(); SendGeometry(); NotifyVisibility();
                if (!ready) {
                    ready=true;
                    RememberNormalSize();
                    BabyMindWindow.WriteMarker(marker,"ready");
                }
            };
            await core.AddScriptToExecuteOnDocumentCreatedAsync(InitScript());
            initialized=true;
            LayoutFrame();
            core.Navigate(url.AbsoluteUri);
        } catch (Exception ex) {
            Console.Error.WriteLine("browser " + ex.GetType().FullName + " " + ex.HResult.ToString("X8") + " " + ex.StackTrace);
            failed=true;
            BabyMindWindow.WriteMarker(marker,"failed");
            if (!closing) Close();
        }
    }
    string InitScript() {
        return "(function(){let done=false;function start(){if(done||!document.documentElement)return;done=true;"+
          "const r=document.documentElement;r.classList.add('bm-native-window');"+
          "r.style.setProperty('--bm-caption-width','"+reservedWidth+"px');"+
          "r.style.setProperty('--bm-caption-height','"+reservedHeight+"px');"+
          "function theme(){window.chrome.webview.postMessage('theme:'+(r.getAttribute('data-theme')==='night'?'night':'day'));}"+
          "new MutationObserver(theme).observe(r,{attributes:true,attributeFilter:['data-theme']});theme();}"+
          "start();document.addEventListener('DOMContentLoaded',start,{once:true});})();";
    }
    async void SendGeometry() {
        if (!initialized || closing || view.CoreWebView2==null) return;
        try {
            await view.ExecuteScriptAsync("(function(){const r=document.documentElement;if(!r)return;"+
                "r.classList.add('bm-native-window');r.style.setProperty('--bm-caption-width','"+reservedWidth+
                "px');r.style.setProperty('--bm-caption-height','"+reservedHeight+"px');})();");
        } catch (Exception) { }
    }
    async void NotifyVisibility() {
        if (!initialized || closing || view==null || view.CoreWebView2==null) return;
        bool hidden=minimized || WindowState==FormWindowState.Minimized || !Visible;
        // Make visibility observable by WebView2 itself, even if execution of
        // the DOM notification is deferred while the desktop is minimizing.
        if (view.Visible==hidden) view.Visible=!hidden;
        string value=hidden?"true":"false";
        if (value==lastVisibility) return;
        lastVisibility=value;
        try {
            await view.ExecuteScriptAsync("(function(){const r=document.documentElement;if(!r)return;"+
                 "r.toggleAttribute('data-bm-native-hidden',"+value+");"+
                 "document.dispatchEvent(new Event('desktopvisibility'));})();");
        } catch (Exception) { }
    }
    async void NotifyActivation(bool active) {
        // WM_ACTIVATE captures Alt+Tab even when the WebView retains DOM focus.
        // Deactivation cancels PTT; activation only removes the start guard.
        if (!initialized || closing || view==null || view.CoreWebView2==null) return;
        try {
            string state=active ? "false" : "true";
            await view.ExecuteScriptAsync("(function(){const r=document.documentElement;if(!r)return;"+
                "r.toggleAttribute('data-bm-native-inactive',"+state+");"+
                (active ? "" : "document.dispatchEvent(new Event('desktopblur'));")+"})();");
        } catch (Exception) { }
    }
    static void OpenExplicitLink(string raw) {
        Uri target;
        if (!Uri.TryCreate(raw,UriKind.Absolute,out target) || target.Scheme!=Uri.UriSchemeHttps ||
            !String.IsNullOrEmpty(target.UserInfo)) return;
        try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(target.AbsoluteUri){UseShellExecute=true}); }
        catch (Exception) { }
    }
    void RememberNormalSize() {
        if (!IsHandleCreated || closing || restorePending || NativeMethods.IsZoomed(Handle) ||
            WindowState==FormWindowState.Minimized) return;
        NativeMethods.RECT r;
        if (!NativeMethods.GetWindowRect(Handle,out r)) return;
        if (r.Right>r.Left && r.Bottom>r.Top) {
            normalWindowSize=new Size(r.Right-r.Left,r.Bottom-r.Top);
            normalDpi=dpi;
        }
    }
    void RestoreCustomFrameSize(Size target, int savedDpi) {
        if (!IsHandleCreated || closing) { restorePending=false; return; }
        if (NativeMethods.IsZoomed(Handle) || WindowState==FormWindowState.Minimized) {
            restorePending=false;return;
        }
        try {
            NativeMethods.RECT r;
            if (target.IsEmpty || !NativeMethods.GetWindowRect(Handle,out r)) return;
            // WinForms can add the old non-client caption/border dimensions a
            // second time while restoring a custom-NCCALCSIZE form. Correct
            // that small frame-sized expansion only, never a real Snap/resize.
            int expectedWidth=(int)Math.Round(target.Width*dpi/(double)savedDpi);
            int expectedHeight=(int)Math.Round(target.Height*dpi/(double)savedDpi);
            int extraW=r.Right-r.Left-expectedWidth, extraH=r.Bottom-r.Top-expectedHeight;
            if (extraW>=0 && extraW<=EdgeX()*4+2 && extraH>=0 &&
                extraH<=Scale(96) && (extraW>0 || extraH>0)) {
                NativeMethods.SetWindowPos(Handle,IntPtr.Zero,0,0,expectedWidth,expectedHeight,
                    SWP_NOACTIVATE|SWP_NOZORDER|SWP_NOMOVE);
            }
        } finally { restorePending=false;RememberNormalSize();LayoutFrame(); }
    }
    protected override void WndProc(ref Message m) {
        if (!custom) { base.WndProc(ref m);return; }
        if (m.Msg==WM_NCCALCSIZE && m.WParam!=IntPtr.Zero) {
            // When maximized, remove the invisible overscan frame by fitting
            // the client to the active monitor's actual work area.
            if (NativeMethods.IsZoomed(m.HWnd)) {
                var rect=(NativeMethods.RECT)Marshal.PtrToStructure(m.LParam,typeof(NativeMethods.RECT));
                var monitor=NativeMethods.MonitorFromRect(ref rect,2);
                var info=new NativeMethods.MONITORINFO();
                info.Size=Marshal.SizeOf(typeof(NativeMethods.MONITORINFO));
                if (NativeMethods.GetMonitorInfo(monitor,ref info)) {
                    rect.Left=Math.Max(rect.Left,info.Work.Left); rect.Top=Math.Max(rect.Top,info.Work.Top);
                    rect.Right=Math.Min(rect.Right,info.Work.Right); rect.Bottom=Math.Min(rect.Bottom,info.Work.Bottom);
                    Marshal.StructureToPtr(rect,m.LParam,false);
                }
            }
            m.Result=IntPtr.Zero;
            return;
        }
        if (m.Msg==WM_NCHITTEST) {
            int button=CaptionButtonAt(MessagePoint(m.LParam,true));
            if(button!=0){m.Result=new IntPtr(button);return;}
        }
        if(m.Msg==WM_NCLBUTTONDOWN) {
            int button=CaptionButtonAt(MessagePoint(m.LParam,true));
            if(button!=0 && button==m.WParam.ToInt32()){
                pressedCaption=button;Capture=true;Invalidate(CaptionBounds());m.Result=IntPtr.Zero;return;
            }
        }
        if(pressedCaption!=0 && (m.Msg==0x0202 || m.Msg==WM_NCLBUTTONUP)) {
            int start=pressedCaption, end=CaptionButtonAt(MessagePoint(m.LParam,m.Msg==WM_NCLBUTTONUP));
            ReleaseCaption();
            if(start==end) {
                int command=start==HTMINBUTTON?0xf020:start==HTCLOSE?0xf060:NativeMethods.IsZoomed(Handle)?0xf120:0xf030;
                NativeMethods.PostMessage(Handle,0x0112,new IntPtr(command),IntPtr.Zero);
            }
            m.Result=IntPtr.Zero;return;
        }
        if(pressedCaption!=0 && (m.Msg==0x0215 || m.Msg==0x001f ||
           (m.Msg==WM_ACTIVATE && (m.WParam.ToInt64()&0xffff)==0))) ReleaseCaption();
        if(m.Msg==WM_NCMOUSEMOVE || m.Msg==WM_NCMOUSELEAVE) {
            int k=m.Msg==WM_NCMOUSELEAVE ? 0 : m.WParam.ToInt32();
            if(k!=HTMINBUTTON && k!=HTMAXBUTTON && k!=HTCLOSE)k=0;
            if(k!=hotCaption){hotCaption=k;Invalidate(CaptionBounds());}
        }
        if (m.Msg==WM_NCHITTEST || m.Msg==WM_NCMOUSEMOVE || m.Msg==WM_NCMOUSELEAVE ||
            m.Msg==WM_NCLBUTTONDOWN || m.Msg==WM_NCLBUTTONUP || m.Msg==WM_NCLBUTTONDBLCLK) {
            IntPtr hit;
            bool handled=NativeMethods.DwmDefWindowProc(m.HWnd,(uint)m.Msg,m.WParam,m.LParam,out hit);
            if (handled && (m.Msg!=WM_NCHITTEST || hit.ToInt32()!=HTCLIENT)) {
                m.Result=hit;return;
            }
            if (m.Msg==WM_NCHITTEST && !NativeMethods.IsZoomed(m.HWnd)) {
                NativeMethods.RECT wr;
                if (NativeMethods.GetWindowRect(m.HWnd,out wr)) {
                    long lp=m.LParam.ToInt64();
                    int x=(short)(lp&0xffff),y=(short)((lp>>16)&0xffff);
                    bool l=x<wr.Left+EdgeX(),r=x>=wr.Right-EdgeX(),t=y<wr.Top+EdgeY(),b=y>=wr.Bottom-EdgeY();
                    int code=t?(l?HTTOPLEFT:r?HTTOPRIGHT:HTTOP):b?(l?HTBOTTOMLEFT:r?HTBOTTOMRIGHT:HTBOTTOM):l?HTLEFT:r?HTRIGHT:HTCLIENT;
                    if (code!=HTCLIENT) { m.Result=new IntPtr(code);return; }
                }
            }
            if (handled) { m.Result=hit;return; }
        }
        bool restoring=false;
        Size target=normalWindowSize;
        int savedDpi=normalDpi;
        if (m.Msg==WM_SIZE) {
            int state=m.WParam.ToInt32();
            minimized=state==1;
            restoring=state==0 && previousSizeState!=0 && !target.IsEmpty && !restorePending;
            if (restoring) restorePending=true;
            previousSizeState=state;
        }
        base.WndProc(ref m);
        if (m.Msg==WM_SIZE && previousSizeState==0 && ready) {
            if (restoring) BeginInvoke(new Action(()=>RestoreCustomFrameSize(target,savedDpi)));
            else RememberNormalSize();
        } else if (restoring) restorePending=false;
        if (m.Msg==WM_ACTIVATE) NotifyActivation((m.WParam.ToInt64() & 0xffff)!=0);
        if (m.Msg==WM_ACTIVATE || m.Msg==WM_DWMCOMPOSITIONCHANGED) { ExtendFrame();ApplyPalette();LayoutFrame(); }
        if (m.Msg==WM_DPICHANGED) {
            UpdateMetrics();
            var r=(NativeMethods.RECT)Marshal.PtrToStructure(m.LParam,typeof(NativeMethods.RECT));
            NativeMethods.SetWindowPos(Handle,IntPtr.Zero,r.Left,r.Top,r.Right-r.Left,r.Bottom-r.Top,
                SWP_NOACTIVATE|SWP_NOZORDER);
            ExtendFrame();LayoutFrame();
        }
        if (m.Msg==WM_SIZE || m.Msg==WM_SHOWWINDOW) { NotifyVisibility();Invalidate(CaptionBounds()); }
    }
}
internal static class NativeMethods {
    [StructLayout(LayoutKind.Sequential)] internal struct RECT { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] internal struct POINT { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)] internal struct MARGINS { public int cxLeftWidth,cxRightWidth,cyTopHeight,cyBottomHeight; }
    [StructLayout(LayoutKind.Sequential)] internal struct MONITORINFO { public int Size; public RECT Monitor,Work; public uint Flags; }
    [DllImport("user32.dll",CharSet=CharSet.Auto)] internal static extern bool PostMessage(IntPtr hwnd,uint msg,IntPtr wp,IntPtr lp);
    [DllImport("dwmapi.dll")] internal static extern int DwmIsCompositionEnabled([MarshalAs(UnmanagedType.Bool)] out bool enabled);
    [DllImport("dwmapi.dll")] internal static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd,ref MARGINS margins);
    [DllImport("dwmapi.dll")] internal static extern bool DwmDefWindowProc(IntPtr hwnd,uint msg,IntPtr wp,IntPtr lp,out IntPtr result);
    [DllImport("dwmapi.dll")] internal static extern int DwmGetWindowAttribute(IntPtr hwnd,int attr,out RECT rect,int size);
    [DllImport("dwmapi.dll")] internal static extern int DwmSetWindowAttribute(IntPtr hwnd,int attr,ref int value,int size);
    [DllImport("user32.dll")] internal static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
    [DllImport("user32.dll")] internal static extern uint GetDpiForWindow(IntPtr hwnd);
    [DllImport("user32.dll")] internal static extern int GetSystemMetricsForDpi(int index,uint dpi);
    [DllImport("user32.dll")] internal static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] internal static extern bool SetWindowPos(IntPtr hwnd,IntPtr insertAfter,int x,int y,int cx,int cy,uint flags);
    [DllImport("user32.dll")] internal static extern bool GetWindowRect(IntPtr hwnd,out RECT rect);
    [DllImport("user32.dll")] internal static extern bool ClientToScreen(IntPtr hwnd,ref POINT point);
    [DllImport("user32.dll")] internal static extern bool IsZoomed(IntPtr hwnd);
    [DllImport("user32.dll")] internal static extern IntPtr MonitorFromRect(ref RECT rect,uint flags);
    [DllImport("user32.dll",CharSet=CharSet.Auto)] internal static extern bool GetMonitorInfo(IntPtr monitor,ref MONITORINFO info);
}

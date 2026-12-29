using System;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
[assembly: AssemblyTitle("Grass")]
[assembly: AssemblyProduct("Grass")]
[assembly: AssemblyDescription("Grass")]
[assembly: AssemblyVersion("1.0.1.0")]
namespace Fusion {
sealed partial class Pilot {
    [STAThread] static void Main() {
        bool first;
        using(var mutex=new Mutex(true,@"Local\Grass.Fusion",out first)) {
            if(!first) {
                MessageBox.Show("Grass 已在运行。切换版本时，请先在旧悬浮窗中选择「… → 退出」，再打开新版。","Grass",MessageBoxButton.OK,MessageBoxImage.Information);
                return;
            }
            var app=new Application {ShutdownMode=ShutdownMode.OnMainWindowClose};
            using(var host=new Host()) {
                string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                var ui=new Pilot(host,Path.Combine(local,@"Grass\Fusion\settings.dat"),Path.Combine(local,@"LumaPilot\Fusion\settings.dat"));
                var w=ui.window;
                app.MainWindow=w;
                var area=SystemParameters.WorkArea;
                w.Width=Math.Min(w.Width,area.Width-12); w.Left=area.Left+(area.Width-w.Width)/2;
                ui.bottom=area.Bottom-26; w.Top=ui.bottom-86;
                w.Loaded+=delegate {
                    ui.Place(); ui.input.Focus();
                    if(host.Start(m=>w.Dispatcher.BeginInvoke(new Action(()=>ui.Receive(m))),()=>w.Dispatcher.BeginInvoke(new Action(ui.Lost)))) ui.Initialize();
                    else ui.State("引擎未启动，请检查 runtime 和 engine 文件或进程权限",true);
                };
                w.SizeChanged+=delegate {if(w.IsLoaded && !ui.dragging) ui.Place();};
                w.Closed+=delegate {
                    ui.closed=true;
#if OVERLAY
                    global::GrassInk.Close();
#endif
                };
                app.Run(w);
            }
        }
    }
    static readonly string[] kinds={"deepseek","openai_realtime","gemini_live"};
    static readonly string[] voices={"kokoro:10","kokoro:5","kokoro:13","kokoro:3","kokoro:58","kokoro:68","system"};
    static readonly double[] speeds={0.85,0.95,1.0,1.1,1.2};
    readonly ILink link;
    readonly string path;
    internal readonly Window window;
    readonly TextBox input;
    readonly List<Notice> pending=new List<Notice>();
    Settings current=new Settings();
    bool busyLabel, online, configured, live, active, submitting, closed, dragging, readError;
    bool? liveRequest;
    int awaiting;
    double bottom;
    static Brush Color(string value){return (Brush)new BrushConverter().ConvertFromString(value);}
    internal T Find<T>(string name) where T:FrameworkElement {return (T)window.FindName(name);}
    TextBlock Label(string name){return Find<TextBlock>(name);}
    ComboBox Combo(string name){return Find<ComboBox>(name);}
    Button Btn(string name){return Find<Button>(name);}
    void Click(string name,Action action){Btn(name).Click+=delegate {action();};}
    bool Visible(string name){return Find<FrameworkElement>(name).Visibility==Visibility.Visible;}
    void Show(string name,bool on){Find<FrameworkElement>(name).Visibility=on?Visibility.Visible:Visibility.Collapsed;}
    void Place(){
        var source=PresentationSource.FromVisual(window); if(source==null) return;
        var r=System.Windows.Forms.Screen.FromHandle(new WindowInteropHelper(window).Handle).WorkingArea;
        var t=source.CompositionTarget.TransformFromDevice;
        Point a=t.Transform(new Point(r.Left,r.Top)), b=t.Transform(new Point(r.Right,r.Bottom));
        Find<ScrollViewer>("Editor").MaxHeight=Math.Max(100,Math.Min(422,b.Y-a.Y-245));
        window.Top=Math.Max(a.Y,Math.Min(b.Y,bottom)-window.ActualHeight);
        window.Left=Math.Max(a.X,Math.Min(window.Left,b.X-window.ActualWidth));
    }
    internal Pilot(ILink pipe,string file,string previous=null){
        link=pipe; path=file;
        var assembly=Assembly.GetExecutingAssembly();
        using(var s=assembly.GetManifestResourceStream("Float.xaml")) window=(Window)XamlReader.Load(s);
        using(var s=assembly.GetManifestResourceStream("App.ico")) window.Icon=BitmapFrame.Create(s,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
        try {
            // On the first launch reuse the previous protected settings without changing the old file.
            bool upgrade=!File.Exists(path) && previous!=null && File.Exists(previous);
            current=Settings.Read(upgrade?previous:path);
            if(upgrade) current.Save(path);
        } catch {readError=true;}
        window.SourceInitialized+=delegate {
            var src=HwndSource.FromHwnd(new WindowInteropHelper(window).Handle);
            src.AddHook(ActivationFilter);
        };
        input=Find<TextBox>("Input");
        input.TextChanged+=delegate {Show("Hint",input.Text.Length==0);Refresh();};
        input.KeyDown+=(s,e)=>{if(e.Key==Key.Enter){e.Handled=true; Submit();}};
        window.PreviewKeyDown+=(s,e)=>{if(e.Key==Key.Escape){e.Handled=true; Stop();}};
        Find<Border>("Bar").MouseLeftButtonDown+=(s,e)=>{
            if(e.LeftButton!=MouseButtonState.Pressed) return;
            dragging=true; try {window.DragMove();} finally { dragging=false; bottom=window.Top+window.ActualHeight; Place(); }
        };
        Combo("Dialect").ItemsSource=new[]{"HTTP 视觉 / DeepSeek","OpenAI Realtime","Gemini Live"};
        Combo("Tone").ItemsSource=new[]{"小禾 · 自然女声","晴晴 · 活泼女声","晚宁 · 低柔女声","小梨 · 明亮女声","阿辰 · 日常男声","沉舟 · 低沉男声","Windows 系统声音"};
        Combo("Speed").ItemsSource=new[]{"0.85×","0.95×","1.0×","1.1×","1.2×"};
        Click("Demo",delegate {
            if(active || submitting || live || liveRequest.HasValue || pending.Count!=0)return;
            if(Send(new {type="preview_voice",voice=voices[Combo("Tone").SelectedIndex],rate=speeds[Combo("Speed").SelectedIndex]})) State("试听 · 按红色方块停止");
        });
        Combo("Access").ItemsSource=new[]{"请求批准","完全访问"};
        Combo("Access").SelectionChanged+=delegate {
            bool full=Combo("Access").SelectedIndex==1;
            Label("Policy").Text=full?"完全访问：模型可直接使用键鼠、运行命令、修改文件或发送消息，不再逐次询问。仅在信任服务时启用。":"请求批准：引擎提出操作时，由你决定是否批准这一次。";
            Label("Policy").Foreground=Color(full?"#FFBF92":"#8AE4D3");
            Btn("Save").Content=full?"确认完全访问并保存":"保存并应用";
        };
        InstallHalo();Extras();Plus();
        Click("Send",Submit); Click("Stop",Stop); Click("Voice",Voice);
        Click("More",()=>Panel(Visible("Options")?"":"Options"));
        Click("Pointer",delegate {
            if(active || submitting || live || liveRequest.HasValue || pending.Count!=0){State("请先停止当前任务和语音");return;}
            if(Send(new {type="pointer_test"})){Panel(""); State("正在验证真实光标位置…");}
        });
        Click("Recent",()=>Panel("History")); Click("Fold",()=>Panel(""));
        Click("Settings",Edit); Click("Mode",delegate {Edit();if(Visible("Prefs") && current.Complete())Find<ScrollViewer>("Editor").ScrollToEnd();}); Click("Cancel",delegate { if(online)Send(new {type="stop_preview"});Panel(""); }); Click("Save",Save);
        Click("Quit",window.Close); Click("Deny",()=>Decide(false)); Click("Allow",()=>Decide(true));
        Refresh();
    }
    // WM_MOUSEACTIVATE: process the click without making this window the keyboard target.
    internal IntPtr ActivationFilter(IntPtr hwnd,int message,IntPtr w,IntPtr l,ref bool handled){
        if(message==0x21 && pending.Count>0){handled=true;return new IntPtr(3);} // MA_NOACTIVATE
        return IntPtr.Zero;
    }
    void Panel(string name){
        if(pending.Count!=0) return;
        foreach(string p in new[]{"Options","History","Prefs","Game"}) Show(p,p==name);
        if(name=="" && window.IsActive) input.Focus();
    }
    void State(string text,bool error=false){
        busyLabel=false; var status=Label("Status"); status.Text=text??""; status.ToolTip=status.Text;
        status.Foreground=Color(error?"#FFABBB":"#A1B6BB");
    }
    void Refresh(){
        bool full=current.access=="full";
        Btn("Mode").Content=full?"完全访问 ▾":"请求批准 ▾";
        Btn("Mode").Foreground=Color(full?"#FFC193":"#B9D6D1");
        Label("Summary").Text=current.Complete()?current.model:"尚未配置模型";
        Label("Privacy").Text=live?"语音中 · 可看屏":(active || submitting)?"任务可看屏":"待命 · 未看屏";
        Label("Privacy").ToolTip="仅在你发送任务或开启语音后，引擎才可查看所选屏幕并传给模型。按 Esc 停止。";
        Btn("Voice").Background=Color(live?"#137D78":liveRequest.HasValue?"#53456E":"Transparent");
        Btn("Voice").ToolTip=live?"关闭语音":"开启语音 · 可看屏";
        if(bound!=null){Label("Privacy").Text=live?"游戏 · 语音看屏":active?"游戏 · 看屏中":"游戏已绑定";Label("Privacy").ToolTip=bound.title+" · 任务可看屏 · … → 游戏按键可解除";}
        Label("Hint").Text=active?"补充或修改要求…":bound==null?"问问 Grass…":"说说想按什么键…";
        Btn("TryKey").IsEnabled=Btn("Bind").IsEnabled=Btn("Pointer").IsEnabled=!testing;
        Btn("Voice").IsEnabled=!testing && !liveRequest.HasValue;
        Btn("Send").IsEnabled=!testing && (!active || input.Text.Trim().Length>0) && !submitting && pending.Count==0;
    }
    internal void Initialize(){online=true; if(current.Complete()) Configure(); else NeedConfig();}
    void NeedConfig(){State(readError?"无法解密设置，请重新配置":"选择模型即可开始",readError);}
    internal void Lost(){
        if(closed) return;
        online=configured=live=active=submitting=false; liveRequest=null; awaiting=0;
        pending.Clear(); Prompt(); Refresh(); State("引擎已断开，请重启 Grass",true);
    }
    bool Send(object packet){if(online && link.Send(packet)) return true; State(online?"引擎繁忙，请重试":"引擎未连接",true);return false;}
    void Configure(){
        configured=false;
        if(Send(current.Packet())) {awaiting++; State("等待引擎确认配置…");}
    }
    bool CanStart(){
        if(installing){State("请先完成或停止安装");return false;}
        if(testing || pending.Count>0) return false;
        if(!current.Complete()){if(!Visible("Prefs"))Edit();return false;}
        if(!online || !configured){State(!online?"引擎未连接":"配置尚未确认，请检查设置",true);return false;}
        if(Visible("Prefs")){State("请先保存或取消设置");return false;}
        return true;
    }
    void Submit(){
        string text=input.Text.Trim(); if(text=="" || submitting || testing || !CanStart() || !FocusTarget(bound))return;
        if(Send(new {type="text",text,game=GamePacket()})){submitting=true;input.Clear();Panel("");Log("你",text); State("等待引擎回复…"); Refresh();}
    }
    void Voice(){
        if(testing || liveRequest.HasValue || (!live && (!CanStart() || !FocusTarget(bound))))return;
        if(Send(new {type="live",on=!live,game=GamePacket()})){liveRequest=!live; State(live?"正在关闭语音…":"正在请求语音…");Refresh();}
    }
    void Stop(){
        if(!Send(new {type="stop"}))return;
        if(testing){testing=false;Label("GameInfo").Text="已请求停止试按";}
        pending.Clear(); Prompt(); submitting=false; liveRequest=null; Refresh(); State("已请求停止");
    }
    void Log(string who,string text){
        if(String.IsNullOrEmpty(text))return;
        var log=Find<StackPanel>("Log");
        if(log.Children.Count>=80)log.Children.RemoveAt(0);
        log.Children.Add(new TextBlock {Text=who+"   "+text,TextWrapping=TextWrapping.Wrap,LineHeight=21,Margin=new Thickness(0,3,4,5),Foreground=Color(who=="Grass"?"#F0F2FF":who=="错误"?"#FFA7B7":"#AFBDE1")});
        if((who=="Grass" || who=="错误" || who=="结果") && !Visible("Prefs") && !Visible("Options") && !Visible("Game")) Panel("History");
        Find<ScrollViewer>("LogScroll").ScrollToEnd();
    }
    static string Selected(ComboBox list){return ((Device)list.SelectedItem).id;}
    void Devices(string name,Device[] devices,string id){
        bool mic=name=="MicList";
        var list=Combo(name); list.Items.Clear();
        list.Items.Add(new Device{id=mic?"":"auto", name=mic?"系统默认麦克风":"自动选择"});
        if(devices!=null)foreach(var d in devices) if(d!=null && !String.IsNullOrEmpty(d.id) && (mic || d.id!="auto")) list.Items.Add(new Device{id=d.id,name=String.IsNullOrEmpty(d.name)?d.id:d.name});
        foreach(Device d in list.Items) if(d.id==id){list.SelectedItem=d;return;}
        list.SelectedIndex=list.Items.Add(new Device{id=id,name="已保存 · "+id});
    }
    void Edit(){
        if(pending.Count>0)return;
        if(active || submitting || live || liveRequest.HasValue){State("请先按停止，再修改设置",true);return;}
        if(testing)return;
        filling=true;Combo("Local").ItemsSource=null;if(!installing)Label("LocalInfo").Text="查找已有的 Ollama / LM Studio，或用合成图验证视觉能力。";
        Find<TextBox>("Preference").Text=current.preference??"";
        Combo("Clarity").SelectedIndex=Math.Max(0,Array.IndexOf(edges,current.edge));
        Find<ScrollViewer>("Editor").ScrollToTop();Panel("Prefs"); Label("Validation").Text="";
        Find<TextBox>("Url").Text=current.url; Find<TextBox>("Model").Text=current.model; Find<PasswordBox>("Secret").Password=current.key;
        Combo("Access").SelectedIndex=current.access=="full"?1:0;
        Combo("Dialect").SelectedIndex=Array.IndexOf(kinds,current.dialect);
        Combo("Tone").SelectedIndex=Math.Max(0,Array.IndexOf(voices,current.voice));
        int speed=Array.IndexOf(speeds,current.rate);Combo("Speed").SelectedIndex=speed<0?2:speed;
        Find<CheckBox>("Tts").IsChecked=current.tts;
        ReadOptions();Devices("MicList",null,current.mic); Devices("ScreenList",null,current.display);
        if(!Send(new {type="devices"})) Label("Validation").Text="设备列表不可用，仍可保存本地设置。";
    }
    void Save(){
        var next=new Settings {preference=Find<TextBox>("Preference").Text.Trim(),edge=edges[Combo("Clarity").SelectedIndex],url=Find<TextBox>("Url").Text.Trim(),model=Find<TextBox>("Model").Text.Trim(),key=Find<PasswordBox>("Secret").Password.Trim(),
            dialect=kinds[Combo("Dialect").SelectedIndex], access=Combo("Access").SelectedIndex==1?"full":"ask",mic=Selected(Combo("MicList")),display=Selected(Combo("ScreenList")),tts=Find<CheckBox>("Tts").IsChecked==true,voice=voices[Combo("Tone").SelectedIndex],rate=speeds[Combo("Speed").SelectedIndex]};
        ApplyOptions(next);
        if(!next.Complete()){Label("Validation").Text="请检查地址、模型和密钥。HTTP 视觉用 HTTPS，实时接口用 WSS；仅本机回环允许 HTTP / WS 和空密钥。";return;}
        if(live || liveRequest.HasValue || active || submitting){Label("Validation").Text="更改配置前，请先停止当前任务和语音。";return;}
        try {next.Save(path);} catch {Label("Validation").Text="无法加密或写入本地设置。";return;}
        current=next; readError=false; Panel(""); Refresh();
        if(online)Configure();else State("仅保存到本地 · 引擎离线",true);
    }
    void Prompt(){
        Refresh();
        bool open=pending.Count>0;
        Show("ApprovePanel",open);
        if(open){foreach(string p in new[]{"History","Prefs","Options","Game"})Show(p,false);Label("Reason").Text=pending[0].text; }
        else Label("Reason").Text="";
    }
    void Decide(bool allow){
        if(pending.Count==0)return;
        string id=pending[0].id;
        if(Send(new {type="approval",id,allow})){pending.RemoveAt(0);Prompt();State(allow?"已提交单次批准":"已提交拒绝");}
    }
    internal void Receive(Notice msg){
        if(closed || !online)return;
        string text=msg.text??"";
        if(!String.IsNullOrEmpty(current.key))text=text.Replace(current.key,"••••");
        switch(msg.type){
        case "cursor":case "ink":
#if OVERLAY
            try { global::GrassInk.ShowEvent(msg.raw); } catch { State("无法显示操作标记",true); }
#endif
            break;
        case "ready":if(!current.Complete())NeedConfig();else if(!configured)State("等待引擎确认配置…");break;
        case "configured":if(awaiting>0 && --awaiting==0){configured=true;State("配置已确认");}break;
        case "busy":
            if(msg.on.HasValue){
                active=msg.on.Value;
                if(submitting || busyLabel){State(active?"执行中…":"空闲");busyLabel=active;}
                submitting=false;
                Refresh();
            }
            break;
        case "status":submitting=false;Refresh();State(text);break;
        case "error":testing=false;if(awaiting>0)awaiting--; submitting=false;liveRequest=null;State(text,true);Log("错误",text);Refresh();break;
        case "reply":submitting=false;Log("Grass",text);State(live?"语音中":"收到回复");Refresh();break;
        case "transcript":Log("语音",text);break;
        case "action":State(text);Log("动作",text);break;
        case "tool_error":State(text,true);Log("错误",text);break;
        case "tool_result":State(text);Log("结果",text);break;
        case "live":if(msg.on.HasValue){live=msg.on.Value;liveRequest=null;Refresh();State(live?"语音已开启":"语音已关闭");}break;
        case "setup":Label("LocalInfo").Text=text;if(!Visible("Prefs"))State(text);break;
        case "installed":
            Installing(false);Label("LocalInfo").Text=text;State(text,msg.on!=true);
            if(msg.on==true && Visible("Prefs") && String.IsNullOrWhiteSpace(Find<TextBox>("Url").Text))Combo("Provider").SelectedIndex=1;
            else if(msg.on==true && Combo("Provider").SelectedIndex!=1)Label("LocalInfo").Text="已就绪。在快速接入中选 Grass 本机，再验图并保存。";
            break;
        case "plan":Log("计划",text);State(text);break;
        case "remember":Record(text);break;
        case "models":if(Visible("Prefs")){Combo("Local").ItemsSource=msg.models; Label("LocalInfo").Text=msg.models==null || msg.models.Length==0?"没有找到模型，请先启动本机模型服务。":"请从列表选择模型。选择后会清空密钥。";}break;
        case "model_check":if(Visible("Prefs"))Label("LocalInfo").Text=text;break;
        case "testing":testing=msg.on==true;Refresh();break;
        case "test_result":testing=false;Label("GameInfo").Text=text;State(text,msg.on!=true);Refresh();break;
        case "devices":if(Visible("Prefs")){Devices("MicList",msg.mics,Selected(Combo("MicList")));Devices("ScreenList",msg.displays,Selected(Combo("ScreenList")));}break;
        case "approval":if(!String.IsNullOrWhiteSpace(msg.id) && !pending.Exists(n=>n.id==msg.id)){
            if(String.IsNullOrWhiteSpace(text)){Send(new {type="approval",id=msg.id,allow=false});break;}
            pending.Add(new Notice{id=msg.id,text=text});Prompt();}break;
        case "dismiss":pending.RemoveAll(n=>n.id==msg.id);Prompt();break;
        }
    }
}
}




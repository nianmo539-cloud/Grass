using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
namespace Fusion {
sealed class Target {
    internal IntPtr handle;
    internal int pid;
    internal string title;
    public override string ToString(){return title;}
    internal object Packet(bool scan){return new {hwnd=handle.ToInt64(),pid,scan};}
}
sealed partial class Pilot {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr handle,out int pid);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr handle);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr handle);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr handle,int how);
    Target bound;
    bool scanMode=true,testing;
    static readonly int[] delays={120,500,1000,3000},edges={1280,1920,2560};
    static List<Target> Windows(){
        var choices=new List<Target>();
        int own=Process.GetCurrentProcess().Id;
        foreach(var p in Process.GetProcesses())using(p){
            try {
                if(p.Id==own || p.MainWindowHandle==IntPtr.Zero || String.IsNullOrWhiteSpace(p.MainWindowTitle))continue;
                choices.Add(new Target{handle=p.MainWindowHandle,pid=p.Id,title=p.ProcessName+"  ·  "+p.MainWindowTitle});
            } catch(Exception) {continue;}
        }
        choices.Sort((a,b)=>String.Compare(a.title,b.title,StringComparison.CurrentCultureIgnoreCase));
        return choices;
    }
    internal Func<List<Target>> targets=Windows;
    bool Idle(){
        if(testing || active || submitting || live || liveRequest.HasValue || pending.Count>0){State("请先停止任务或语音",true);return false;}
        return true;
    }
    bool FocusTarget(Target t){
        if(t==null)return true;
        int pid;
        if(GetWindowThreadProcessId(t.handle,out pid)==0 || pid!=t.pid){State("目标已关闭，请重新选择游戏",true);return false;}
        var fg=GetForegroundWindow();
        if(fg==t.handle)return true;
        if(fg!=new WindowInteropHelper(window).Handle){State("请先切回选定窗口",true);return false;}
        if(IsIconic(t.handle)) ShowWindowAsync(t.handle,9);
        if(!SetForegroundWindow(t.handle)){State("无法切回游戏，请先还原游戏窗口",true);return false;}
        return true;
    }
    void ShowGames(){
        if(!Idle())return;
        Panel("Game");
        var options=targets();Combo("Targets").ItemsSource=options;
        if(bound!=null)Combo("Targets").SelectedItem=options.Find(t=>t.handle==bound.handle && t.pid==bound.pid);
        Combo("Driver").SelectedIndex=scanMode?0:1;
        Label("GameInfo").Text=bound==null?"选择窗口后，可先试按。试按不会自动绑定。":"已绑定："+bound.title;
        Btn("Unbind").IsEnabled=bound!=null;
    }
    void HandleGame(bool test){
        if(!Idle())return;
        var t=Combo("Targets").SelectedItem as Target;
        if(t==null){Label("GameInfo").Text="请先选择一个已打开的目标窗口。";return;}
        bool scan=Combo("Driver").SelectedIndex==0;
        if(!test){bound=t;scanMode=scan;Panel("");Refresh();State("已绑定 · "+t.title);return;}
        if(!FocusTarget(t))return;
        var key=(string)Combo("TestKey").SelectedItem;
        var ms=delays[Combo("Duration").SelectedIndex];
        if(Send(new {type="key_test",game=t.Packet(scan),key,ms})){
            testing=true;Refresh();Label("GameInfo").Text="正在试按 "+key+" · 鼠标点红色方块可停止";
        }
    }
    object GamePacket(){return bound==null?null:bound.Packet(scanMode);}
    void Extras(){
        Combo("TestKey").ItemsSource=new[]{"W","Space","F10"};Combo("TestKey").SelectedIndex=0;
        Combo("Driver").ItemsSource=new[]{"扫描码 · 游戏优先","虚拟键 · 兼容模式"};Combo("Driver").SelectedIndex=0;
        Combo("Duration").ItemsSource=new[]{"120 毫秒","0.5 秒","1 秒","3 秒"};Combo("Duration").SelectedIndex=1;
        Combo("Clarity").ItemsSource=new[]{"标准 · 1280","清晰 · 1920","精细 · 2560"};
        Click("Games",ShowGames);Click("Reload",ShowGames);Click("GameClose",()=>Panel(""));
        Click("TryKey",()=>HandleGame(true));Click("Bind",()=>HandleGame(false));
        Click("Unbind",delegate {if(Idle()){bound=null;Panel("");Refresh();State("已解除游戏绑定");}});
        Click("Discover",delegate {
            if(Send(new {type="discover"}))Label("LocalInfo").Text="查找本机 Ollama 和 LM Studio…";
        });
        Click("VerifyModel",delegate {
            if(Send(new {type="check_model",url=Find<TextBox>("Url").Text.Trim(),model=Find<TextBox>("Model").Text.Trim()}))Label("LocalInfo").Text="正在测试本地图像识别，仅使用合成图…";
        });
        Combo("Local").SelectionChanged+=delegate {
            var m=Combo("Local").SelectedItem as LocalModel;if(m==null)return;
            Combo("Provider").SelectedIndex=0;Combo("Dialect").SelectedIndex=0;ResetDestination();
            Find<TextBox>("Url").Text=m.url;Find<TextBox>("Model").Text=m.model;
            Label("LocalInfo").Text="已填入本机地址并清空密钥。点击验图可测试视觉能力。";
        };
    }
}
}

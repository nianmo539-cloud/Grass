using System;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Web.Script.Serialization;
using System.Collections.Generic;
namespace Fusion {
class Checks : ILink {
 static JavaScriptSerializer json=new JavaScriptSerializer();
 static Dictionary<string,object> last;
 static int count;
 public bool Send(object packet){last=json.Deserialize<Dictionary<string,object>>(json.Serialize(packet)); count++;return true;}
 static void Check(bool ok,string what){if(!ok)throw new Exception(what);Console.WriteLine("PASS "+what);}
 static void Snapshot(FrameworkElement view,string file){
   view.Measure(new Size(458,900));view.Arrange(new Rect(0,0,458,view.DesiredSize.Height));
   var bmp=new System.Windows.Media.Imaging.RenderTargetBitmap(458,(int)Math.Ceiling(view.DesiredSize.Height),96,96,System.Windows.Media.PixelFormats.Pbgra32);
   bmp.Render(view);var enc=new System.Windows.Media.Imaging.PngBitmapEncoder();enc.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bmp));
   using(var stream=File.Create(file))enc.Save(stream);
 }
 static Pilot ui;
 static void Click(string name){ui.Find<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));}
 static bool Is(string t){return (string)last["type"]==t;}
 [STAThread] static int Main(){
  string root=AppDomain.CurrentDomain.BaseDirectory, path=Path.Combine(root,"test.dat"), marker=Path.Combine(root,"closed.test");
  try {
   File.Delete(path);File.Delete(marker);
   Console.WriteLine("Local Adobe app paths found (not launched): AE={0}, PS={1}",Settings.AdobePath("After Effects","AfterFX.exe")!="",Settings.AdobePath("Photoshop","Photoshop.exe")!="");
   Check(new Settings{model="m",url="http://127.0.0.1:11434/v1"}.Complete() && new Settings{model="m",url="ws://[::1]:8080",dialect="gemini_live"}.Complete() && !new Settings{model="m",url="https://example.invalid"}.Complete(),"keyless loopback only");
   ui=new Pilot(new Checks(),path);ui.Initialize();
   var view=(FrameworkElement)ui.window.Content;
   view.Measure(new Size(458,900));view.Arrange(new Rect(0,0,458,view.DesiredSize.Height));
   Check(count==0 && view.DesiredSize.Height<110,"compact, no automatic activity");
   Check(ui.window.Title=="Grass" && ui.Find<TextBlock>("Hint").Text.Contains("Grass"),"Grass window and input hint");
   Snapshot(view,Path.Combine(root,"bar.png"));
   ui.TraceGlow(new Point(133,9));ui.Find<Grid>("Halo").Opacity=1; Snapshot(view,Path.Combine(root,"glow.png"));
   ui.TraceGlow(new Point(440,66)); Snapshot(view,Path.Combine(root,"glow-right.png"));ui.Find<Grid>("Halo").Opacity=0;
   Click("More"); Snapshot(view,Path.Combine(root,"tools.png")); Click("Pointer"); Check(Is("pointer_test") && last.Count==1,"explicit offline pointer test routed only to a fake sink");
   ui.targets=()=>new List<Target>{new Target{handle=new IntPtr(7),pid=11,title="示例游戏  ·  窗口模式"}};
   Click("Games");ui.Find<ComboBox>("Targets").SelectedIndex=0;Snapshot(view,Path.Combine(root,"game.png"));
   Click("Bind");Check(ui.Find<TextBlock>("Privacy").Text=="游戏已绑定" && Is("pointer_test"),"bind does not send input");
   Click("Games");Click("Unbind");Click("Mode");view.Measure(new Size(458,900));view.Arrange(new Rect(0,0,458,view.DesiredSize.Height));
   var preview=new System.Windows.Media.Imaging.RenderTargetBitmap(458,(int)Math.Ceiling(view.DesiredSize.Height),96,96,System.Windows.Media.PixelFormats.Pbgra32);
   preview.Render(view);var png=new System.Windows.Media.Imaging.PngBitmapEncoder();png.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(preview));
   using(var stream=File.Create(Path.Combine(root,"layout.png")))png.Save(stream);
   Check(Is("devices") && ui.Find<ComboBox>("Access").SelectedIndex==0,"unconfigured settings + ask default");
   for(int j=0;j<4000;j++)ui.TraceGlow(new Point(j%450,j%90));
   Check(!ui.Find<Grid>("Halo").IsHitTestVisible,"halo never intercepts controls");
   ui.Find<PasswordBox>("Secret").Password="fake";ui.Find<ComboBox>("Access").SelectedIndex=1;
   ui.Find<ComboBox>("Provider").SelectedIndex=2;
   Check(ui.Find<PasswordBox>("Secret").Password=="" && ui.Find<ComboBox>("Access").SelectedIndex==0,"switch resets credentials and access");
   ui.Find<ComboBox>("Provider").SelectedIndex=1;Click("InstallLocal");Check(Is("install_local") && last.Count==1,"offline mock installation request");
   Click("InstallLocal");Check(Is("stop"),"cancel mock installation");ui.Receive(new Notice{type="installed",on=false});
   Click("Discover");Check(Is("discover") && last.Count==1,"local discovery has no credentials");
   ui.Find<PasswordBox>("Secret").Password="dummy";ui.Receive(new Notice{type="models",models=new[]{new LocalModel{url="http://127.0.0.1:1234/v1",model="vl",name="local"}}});
   ui.Find<ComboBox>("Local").SelectedIndex=0;Click("VerifyModel");Check(Is("check_model") && last.Count==3 && ui.Find<PasswordBox>("Secret").Password=="","local model clears key, synthetic check only");
   Click("Demo");Check(Is("preview_voice") && last.Count==3 && (string)last["voice"]=="kokoro:10","offline demo uses no API credentials");
   ui.Find<ComboBox>("Tone").SelectedIndex=1;ui.Find<ComboBox>("Speed").SelectedIndex=3;
   ui.Receive(new Notice{type="devices",mics=new[]{new Device{id="003",name="模拟"}},displays=new[]{new Device{id="A",name="模拟屏"}}});
   ui.Find<ComboBox>("MicList").SelectedIndex=1;ui.Find<ComboBox>("ScreenList").SelectedIndex=1;
   ui.Find<TextBox>("Url").Text="https://example.invalid"; ui.Find<TextBox>("Model").Text="测试🚀"; ui.Find<PasswordBox>("Secret").Password="dummy-only-testkey";
   ui.Find<CheckBox>("Remember").IsChecked=true;
   Click("Save"); Check(Is("configure") && last.Count==18 && (string)last["mic"]=="003" && (string)last["display"]=="A" && (string)last["access"]=="ask","configure schema + device ids");
   Settings s=Settings.Read(path);Check(s.voice=="kokoro:5" && s.rate==1.1,"voice and speed saved");s.Save(path);Check(s.key=="dummy-only-testkey" && !Encoding.UTF8.GetString(File.ReadAllBytes(path)).Contains(s.key),"DPAPI + atomic replacement");
   for(int j=0;j<15;j++)ui.Receive(new Notice{type="remember",text="测试标题"+j});
   ui.Receive(new Notice{type="remember",text="密码测试"});
   var titles=Settings.Read(path).recall;Check(titles.Length==12 && titles[0]=="测试标题3" && titles[11]=="测试标题14","bounded encrypted title memory");
   Click("Settings");Click("Forget");Click("Save");Check(Settings.Read(path).recall.Length==0,"clear saved titles");
   string upgraded=path+".upgrade";
   try {
    var migration=new Pilot(new Checks(),upgraded,path);
    Check(Settings.Read(upgraded).model==s.model && Settings.Read(upgraded).key==s.key && Settings.Read(path).key==s.key,"preserve protected previous settings using synthetic data");
   } finally { File.Delete(upgraded); }
   ui=new Pilot(new Checks(),path);int n=count;ui.Initialize();Check(count==n+1 && Is("configure"),"startup configure only");
   ui.Find<TextBox>("Input").Text="离线模拟";Click("Send");Check(Is("configure"),"wait for configured");
   ui.Receive(new Notice{type="configured"});Click("Send");Check(Is("text"),"text to memory sink");
   Check(!ui.Find<Button>("Send").IsEnabled,"submission held");
   ui.Receive(new Notice{type="status",text="任意提示"});Check(ui.Find<Button>("Send").IsEnabled,"status clears submission wait");
   ui.Receive(new Notice{type="busy",on=true});ui.Receive(new Notice{type="status",text="就绪"});ui.Receive(new Notice{type="reply",text="模拟回复"});
   var entries=ui.Find<StackPanel>("Log").Children;
   Check(((TextBlock)entries[entries.Count-1]).Text.StartsWith("Grass   "),"Grass chat author");
   ui.Receive(new Notice{type="tool_error",text="模拟执行失败"});
   ui.Receive(new Notice{type="tool_result",text="已验证：测试.docx"});
   Check(((TextBlock)entries[entries.Count-2]).Text.Contains("执行失败") && ((TextBlock)entries[entries.Count-1]).Text.Contains("已验证"),"persist tool failure and verified result");
   Check(!ui.Find<Button>("Send").IsEnabled,"busy overrides reply and status");
   ui.Find<TextBox>("Input").Text="换成蓝色";Check(ui.Find<Button>("Send").IsEnabled,"can revise an active task");Click("Send");Check(Is("text") && (string)last["text"]=="换成蓝色","send revision");
   ui.Receive(new Notice{type="busy",on=false});Check(ui.Find<Button>("Send").IsEnabled,"busy false unlocks input");
   ui.Receive(new Notice{type="approval",id="one",text="测试1"});ui.Receive(new Notice{type="approval",id="two",text="测试2"});ui.Receive(new Notice{type="dismiss",id="one"});
   bool handled=false;
   Check(ui.ActivationFilter(IntPtr.Zero,0x21,IntPtr.Zero,IntPtr.Zero,ref handled).ToInt32()==3 && handled && !ui.Find<Button>("Allow").Focusable && !ui.Find<Button>("Deny").Focusable,"nonactivating approval hook and buttons");
   Click("Allow");
   Check(Is("approval") && (string)last["id"]=="two" && (bool)last["allow"],"dismiss + approve once");
   ui.Receive(new Notice{type="approval",id="three",text="测试3"});Click("Deny");Check(!(bool)last["allow"],"reject");
   ui.Receive(new Notice{type="reply",text="测试"});Click("Voice");Check(Is("live") && (bool)last["on"],"live to memory sink");
   ui.Receive(new Notice{type="live",on=true});Click("Voice");Check(!(bool)last["on"],"live off");Click("Stop");Check(Is("stop"),"stop");
   var signal=new ManualResetEvent(false);bool dev=false,ink=false;
   using(var host=new Host()){
    Check(host.Start(m=>{if(m.type=="devices")dev=m.mics[0].id=="01";if(m.type=="ink"){ink=(string)m.raw["extra"]=="原始" && m.raw.ContainsKey("points");signal.Set();}},()=>signal.Set()),"job + mock host");
    host.Send(new {type="devices"});host.Send(s.Packet());Check(signal.WaitOne(4000) && dev && ink,"argv, cwd, UTF8 JSONL, stderr drain, raw overlay dictionary");
   }
   Check(File.Exists(marker),"graceful shutdown");
   signal.Reset();System.Diagnostics.Process stubborn=null;
   using(var host=new Host()){
    if(!host.Start(m=>{stubborn=System.Diagnostics.Process.GetProcessById(Int32.Parse(m.text));signal.Set();},()=>signal.Set()))throw new Exception("start mock");
    host.Send(new {type="stop"});Check(signal.WaitOne(4000) && stubborn!=null && !stubborn.HasExited,"unresponsive test host started");
   }
   using(stubborn)Check(stubborn.WaitForExit(1000),"shutdown timeout terminates mock host");
   return 0;
  } catch(Exception e){Console.Error.WriteLine(e);return 1;}finally{File.Delete(path);File.Delete(marker);}
 }
}
}







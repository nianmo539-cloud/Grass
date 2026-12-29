using System;
using System.IO;
using System.Diagnostics;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Controls;
using System.Globalization;
using System.Collections.Generic;
using System.Linq;
namespace Fusion {
class Film:ILink {
 public bool Send(object obj){return true;}
 static Pilot ui;static FrameworkElement panel;static ImageSource leaf=GrassMark.Logo(false),tile=GrassMark.Logo(true);
 static int W=1920,H=1080; const int Rate=30;
 static string white="#EFFBF9",mint="#86F8C9",muted="#9EBCBE";
 static Dictionary<string,SolidColorBrush> cache=new Dictionary<string,SolidColorBrush>();
 static SolidColorBrush B(string hex){if(!cache.ContainsKey(hex)){var b=new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));b.Freeze();cache[hex]=b;}return cache[hex];}
 static double Sat(double t){return Math.Max(0,Math.Min(1,t));}
 static double E(double t){t=Sat(t);return t*t*(3-2*t);}
 static void Text(DrawingContext g,string s,double x,double y,double sz,string color,bool bold=false,bool center=false){
  var ft=new FormattedText(s,CultureInfo.GetCultureInfo("zh-CN"),FlowDirection.LeftToRight,new Typeface(new FontFamily("Segoe UI, Microsoft YaHei UI"),FontStyles.Normal,bold?FontWeights.SemiBold:FontWeights.Normal,FontStretches.Normal),sz,B(color));
  if(center)x-=ft.Width/2;g.DrawText(ft,new Point(x,y));
 }
 static void Box(DrawingContext g,double x,double y,double w,double h,double r,string color,string border=null){g.DrawRoundedRectangle(B(color),border==null?null:new Pen(B(border),1.4),new Rect(x,y,w,h),r,r);}
 static void Atmos(DrawingContext g,double x,double y,double width,double height,string color){var br=new RadialGradientBrush(B(color).Color,Color.FromArgb(0,0,18,24));g.DrawEllipse(br,null,new Point(x,y),width,height);}
 static void Scene(DrawingContext g,double time){
   Box(g,0,0,W,H,0,"#071116");Atmos(g,450+160*Math.Sin(time*.44),180,1150,850,"#1C5150");Atmos(g,1620,950+180*Math.Sin(time*.35),1040,790,"#123E4A");
   for(int i=0;i<18;i++){
    double o=35*i+Math.Sin(time*.68+i*.16)*38;
    var curve=new StreamGeometry();using(var ctx=curve.Open()){ctx.BeginFigure(new Point(-30,770+o),false,false);ctx.BezierTo(new Point(870,1080+o*.38),new Point(1120,570+o),new Point(2000,190+o*.42),true,false);}g.DrawGeometry(null,new Pen(B("#154EC6AC"),1.35),curve);
   }
 }
 static void Pointer(DrawingContext g,double x,double y,double a){g.PushOpacity(a);g.PushTransform(new TranslateTransform(x,y));g.DrawGeometry(B("#F4FFF9"),new Pen(B("#061F20"),2.3),Geometry.Parse("M0,0 L4,42 L14,32 L25,51 L34,46 L23,28 L38,26 Z"));g.Pop();g.Pop();}
 static void DrawUI(DrawingContext g,double t,double y,double scale,string request,string label,double glow,bool pointer){
    var box=ui.Find<TextBox>("Input");box.FontSize=14;if(box.Text!=request)box.Text=request;
    ui.Find<TextBlock>("Privacy").Text="语音中 · 可看屏";ui.Find<TextBlock>("Status").Text=label;
    panel.Measure(new Size(458,820));panel.Arrange(new Rect(0,0,458,panel.DesiredSize.Height));panel.UpdateLayout();
    double x=960-229*scale;double px,py;double f=Sat(glow);
    if(f<.48){px=24+410*f/.48;py=10;}else if(f<.58){double a=(f-.48)*Math.PI*10;px=426+22*Math.Sin(a);py=50-40*Math.Cos(a);}else {px=426-(f-.58)*960;py=93;}
    ui.TraceGlow(new Point(px,py));ui.Find<Grid>("Halo").Opacity=1;
    double h=panel.ActualHeight*scale;Atmos(g,960,y+h-22,520,130,"#A4000B10");
    var bd=new RenderTargetBitmap(1374,(int)panel.ActualHeight*3,288,288,PixelFormats.Pbgra32);bd.Render(panel);
    g.DrawImage(bd,new Rect(x,y,458*scale,h));
    if(pointer)Pointer(g,x+px*scale,y+h+(py-103)*scale,1);
 }
 static void Slide(DrawingContext g,double t,double x,double y,double s){
   g.PushTransform(new TranslateTransform(x,y));g.PushTransform(new ScaleTransform(s,s));
   Box(g,0,0,740,414,18,"#ECF9F4");Box(g,38,44,7,43,3,"#19896F");Text(g,"销售增长",63,34,40,"#0C3233",true);Text(g,"本周销售额    /    单位：万元",42,111,19,"#496C70");
   string[] labels={"周一","周二","周三","周四","周五"};int[] nums={38,49,47,63,82};
   for(int i=0;i<5;i++){double v=nums[i]*2.05*E((t-i*.095)*1.45);double bx=59+i*132;Box(g,bx,344-v,89,v,5,i==4?"#16AA83":"#94DAC6");Text(g,labels[i],bx+44,353,19,"#375955",false,true);Text(g,Math.Round(v/2.05).ToString(),bx+44,306-v,22,"#114C43",true,true);}
   Text(g,"WEEKLY    /    01",540,44,17,"#16876A",true);g.Pop();g.Pop();
 }
 static void SceneFrame(DrawingContext g,int n,double t,double dur,double time){
   Scene(g,time);double show=E(t/.45)*E((dur-t)/.4);g.PushOpacity(show);g.PushTransform(new TranslateTransform(0,28*(1-E(t/.58))));
   if(n==0 || n==5){
      double s=178+16*E(t/2);g.DrawImage(tile,new Rect(960-s/2,221-s/2+67,s,s));
      Text(g,"Grass",960,404,130,white,true,true);Text(g,n==0?"你的 Windows 桌面助手":"让电脑，听懂你的话。",960,600,51,mint,false,true);
      Text(g,"G R A S S     /     1 . 0",960,780,24,muted,false,true);
   }else{
     g.DrawImage(leaf,new Rect(106,69,58,58));Text(g,"Grass",177,66,42,white,true);Text(g,"1.0",302,82,22,mint,true);
     Text(g,"0"+n+"     /     04",1650,82,24,muted,true);Text(g,"界面演示   ·   示例数据",112,970,23,muted);
     if(n==1){Text(g,"说一句，交给 Grass。",960,243,81,white,true,true);Text(g,"语音输入   /   连续对话",960,389,34,mint,false,true);
         string line="把这份周报做成演示文稿";int cnt=(int)(line.Length*E((t-.67)/2.36));
         DrawUI(g,t,518,3.01,line.Substring(0,cnt),cnt==line.Length?"正在规划…":"正在听…",E((t-.1)/(dur-.32)),true);
     }else if(n==2){Text(g,"中途想改？",134,241,74,white,true);Text(g,"直接说。",134,350,74,mint,true);Text(g,"保留对话，更新任务要求",140,500,31,muted);
        Slide(g,t-1.8,943,201,1.13);DrawUI(g,t,685,2.19,"把重点换成销售增长",t<2?"正在听…":"已收到新要求",.14+.3*E(t/dur),false);
     }else if(n==3){Text(g,"每一步，由你决定。",960,191,77,white,true,true);Text(g,"看屏定位    /    操作前确认    /    随时停止",960,326,33,mint,false,true);
        var b=ui.Find<Border>("ApprovePanel");b.Visibility=Visibility.Visible;ui.Find<TextBlock>("Reason").Text="在桌面新建：销售周报.pptx\n同名文件自动编号，不覆盖原件。";
        DrawUI(g,t,440,2.01,"","等待你的批准…",.18+E(t/dur)*.3,false);Pointer(g,880+437*E((t-.7)/2.7),823-161*E((t-.7)/2.7),E(t-.4));
     }else if(n==4){ui.Find<Border>("ApprovePanel").Visibility=Visibility.Collapsed;Text(g,"一处开口，多种创作。",960,210,75,white,true,true);
       string[] tags={"XLSX","PPTX","PS","AE"},names={"数据工作簿","演示文稿","文字图层","动画合成"},cols={"#89F1BB","#FFB997","#7BD9FF","#C9B1FF"};
       for(int i=0;i<4;i++){double q=E((t-.5-.34*i)/.7);g.PushOpacity(q);double x=144+417*i,y=428+54*(1-q)-10*Math.Sin(t*1.3+i);Box(g,x,y,378,302,37,"#EC13272D","#35565B");Text(g,tags[i],x+42,y+43,58,cols[i],true);Text(g,names[i],x+42,y+198,33,white,true);Box(g,x+43,y+159,260*q,3,1,cols[i]);g.Pop();}
       Text(g,"Adobe 功能需要本机安装相应应用",960,817,26,muted,false,true);
     }
   }
   g.Pop();g.Pop();
   Box(g,107,1026,1706,3,1,"#223E45");Box(g,107,1026,1706*time/36,3,1,mint);
 }
 [STAThread] static int Main(string[] args){
   ui=new Pilot(new Film(),Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString()));ui.Initialize();ui.Receive(new Notice{type="live",on=true});panel=(FrameworkElement)ui.window.Content;panel.Width=458;TextOptions.SetTextFormattingMode(panel,TextFormattingMode.Ideal);
   bool demo=args.Length>1;var vis=new DrawingVisual();int[] cuts={0,5,11,18,24,31,36};
   var info=new ProcessStartInfo(args[0],"-hide_banner -loglevel error -y -f rawvideo -pix_fmt bgra -s 1920x1080 -r 30 -i pipe:0 -an -c:v libx264 -threads 5 -preset veryfast -crf 16 -pix_fmt yuv420p -movflags faststart "+(demo?"promo/halo.mp4":"promo/silent.mp4")){RedirectStandardInput=true,UseShellExecute=false,CreateNoWindow=true};
   using(var child=Process.Start(info))using(var stdout=child.StandardInput.BaseStream){var bmp=new RenderTargetBitmap(W,H,96,96,PixelFormats.Pbgra32);var pixels=new byte[W*H*4];
    int n=0;for(int i=0;i<Rate*(demo?5:36);i++){
     double time=(double)i/Rate;if(time>=cuts[n+1])n++;
     using(var g=vis.RenderOpen()){
       if(!demo)SceneFrame(g,n,time-cuts[n],cuts[n+1]-cuts[n],time);
       else{Scene(g,time);Text(g,"Grass   /   1.0",960,224,60,white,true,true);DrawUI(g,time,414,3.54,"","正在听…",E(time/5),true);Text(g,"光 随 指 尖",960,870,32,mint,false,true);}
     }
     bmp.Clear();bmp.Render(vis);bmp.CopyPixels(pixels,W*4,0);stdout.Write(pixels,0,pixels.Length);
     if(i==18 || i==70 || (!demo && (i==265 || i==430 || i==660 || i==826))){var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bmp));using(var f=File.Create("promo/"+(demo?"demo":"still")+i+".png"))png.Save(f);}
    }
    stdout.Close();child.WaitForExit();return child.ExitCode;
   }
 }
}
}

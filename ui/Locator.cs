using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Automation;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using System.Runtime.InteropServices;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;
// Read-only, single-query worker. No activation, click, keyboard, or screen capture.
class Locator {
    public class Request {
        public string query {get;set;}
        public string jpeg {get;set;}
        public int w {get;set;}
        public int h {get;set;}
        public int left {get;set;}
        public int top {get;set;}
        public int width {get;set;}
        public int height {get;set;}
        public int pid {get;set;}
        public long hwnd {get;set;}
    }
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out int pid);
    static string Clean(string s){return String.Concat(s.Where(c=>!Char.IsWhiteSpace(c))).ToLowerInvariant();}
    static void Add(List<int[]> hits,Request req,double x,double y){
        if(x<0 || x>=req.w || y<0 || y>=req.h || hits.Count>=8)return;
        if(!hits.Any(p=>Math.Abs(p[0]-x)<4 && Math.Abs(p[1]-y)<4))hits.Add(new[]{(int)x,(int)y});
    }
    static void Search(Request r,List<int[]> hits){
        int pid;var hwnd=new IntPtr(r.hwnd);
        if(hwnd==IntPtr.Zero || GetForegroundWindow()!=hwnd || GetWindowThreadProcessId(hwnd,out pid)==0 || pid!=r.pid)return;
        var root=AutomationElement.FromHandle(hwnd);
        var condition=new AndCondition(new PropertyCondition(AutomationElement.NameProperty,r.query,PropertyConditionFlags.IgnoreCase),new PropertyCondition(AutomationElement.IsOffscreenProperty,false),new PropertyCondition(AutomationElement.IsPasswordProperty,false));
        foreach(AutomationElement item in root.FindAll(TreeScope.Descendants,condition)){
            if(GetForegroundWindow()!=hwnd){hits.Clear();return;}
            var rect=item.Current.BoundingRectangle;
            if(rect.IsEmpty || rect.Width<=0 || rect.Height<=0)continue;
            var pt=new System.Windows.Point(rect.Left+rect.Width/2,rect.Top+rect.Height/2);
            var at=AutomationElement.FromPoint(pt);
            if(at==null || at.Current.IsPassword || at.Current.ProcessId!=item.Current.ProcessId || !String.Equals(at.Current.Name,r.query,StringComparison.OrdinalIgnoreCase))continue;
            Add(hits,r,(pt.X-r.left)*r.w/r.width,(pt.Y-r.top)*r.h/r.height);
            if(hits.Count==8)break;
        }
    }
    static async Task<T> AsTask<T>(Windows.Foundation.IAsyncOperation<T> op){
        var done=new TaskCompletionSource<T>();
        op.Completed=(o,s)=>{try{done.TrySetResult(o.GetResults());}catch(Exception e){done.TrySetException(e);}};
        return await done.Task.ConfigureAwait(false);
    }
    static async Task<bool> Read(Request r,List<int[]> hits){
        var engine=OcrEngine.TryCreateFromUserProfileLanguages();if(engine==null)return false;
        using(var stream=new InMemoryRandomAccessStream()){
            using(var writer=new DataWriter(stream)){writer.WriteBytes(Convert.FromBase64String(r.jpeg));await AsTask<uint>(writer.StoreAsync());writer.DetachStream();}
            stream.Seek(0);var decoder=await AsTask<BitmapDecoder>(BitmapDecoder.CreateAsync(stream));
            if(decoder.PixelWidth!=r.w || decoder.PixelHeight!=r.h)return false;
            using(var map=await AsTask<SoftwareBitmap>(decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Ignore))){
                var result=await AsTask<OcrResult>(engine.RecognizeAsync(map));var goal=Clean(r.query);
                foreach(var line in result.Lines){
                    for(int i=0;i<line.Words.Count;i++){
                        string text="";var rect=line.Words[i].BoundingRect;
                        for(int j=i;j<line.Words.Count && text.Length<goal.Length;j++){
                            var word=line.Words[j];text+=Clean(word.Text);rect.Union(word.BoundingRect);
                            if(text==goal)Add(hits,r,rect.X+rect.Width/2,rect.Y+rect.Height/2);
                            if(!goal.StartsWith(text,StringComparison.Ordinal))break;
                        }
                    }
                }
                return true;
            }
        }
    }
    [MTAThread] static int Main(){
        var json=new JavaScriptSerializer{MaxJsonLength=16777216};
        try {
            Console.InputEncoding=new UTF8Encoding(false);var req=json.Deserialize<Request>(Console.ReadLine());
            var hits=new List<int[]>();string source="UIA";
            try{Search(req,hits);}catch{hits.Clear();}
            if(hits.Count==0){source="OCR";try{if(!Read(req,hits).GetAwaiter().GetResult())source="none";}catch{source="none";}}
            Console.WriteLine(json.Serialize(new {source,hits}));return 0;
        }catch{return 1;}
    }
}



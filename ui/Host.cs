using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;

namespace Fusion {
sealed class LocalModel {
    public string url {get;set;}
    public string name {get;set;}
    public string model {get;set;}
    public bool vision {get;set;}
    public override string ToString(){return (vision?"图文 · ":"")+name;}
}
sealed class Settings {
    public string url="", model="", key="", dialect="deepseek", access="ask", mic="", display="auto";
    public int edge=1280;
    public string preference="";
    public bool tts=false, headphones=false, watch=false, remember=false;
    public string[] recall=new string[0];
    public string voice="kokoro:10";
    public double rate=1.0;
    internal bool Complete() {
        Uri u;
        if (String.IsNullOrWhiteSpace(model) || model=="your-vision-model" || !Uri.TryCreate(url,UriKind.Absolute,out u)
            || u.UserInfo!="" || u.Host=="" || u.Query!="" || u.Fragment!="") return false;
        bool local=u.Host=="localhost" || u.Host=="127.0.0.1" || (u.HostNameType==UriHostNameType.IPv6 && u.IsLoopback);
        if(!local && String.IsNullOrWhiteSpace(key)) return false;
        if(dialect=="deepseek") return u.Scheme=="https" || (local && u.Scheme=="http");
        return (dialect=="openai_realtime" || dialect=="gemini_live") && (u.Scheme=="wss" || (local && u.Scheme=="ws"));
    }
    // Only local system-wide Adobe Start menu links. No model-supplied paths or shortcut arguments.
    internal static string AdobePath(string product,string exe){
        try {
            var paths=Directory.GetFiles(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms),"Adobe "+product+"*.lnk");
            Array.Sort(paths);Array.Reverse(paths);
            var shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            foreach(string file in paths){
                var link=shell.GetType().InvokeMember("CreateShortcut",System.Reflection.BindingFlags.InvokeMethod,null,shell,new object[]{file});
                var path=(string)link.GetType().InvokeMember("TargetPath",System.Reflection.BindingFlags.GetProperty,null,link,null);
                if(!String.IsNullOrEmpty(path) && !path.StartsWith(@"\\") && Path.GetFileName(path).Equals(exe,StringComparison.OrdinalIgnoreCase) && File.Exists(path))return path;
            }
        }catch{}
        return "";
    }
    internal object Packet() {
        var adobe=new {compose_ae=AdobePath("After Effects","AfterFX.exe"),compose_ps=AdobePath("Photoshop","Photoshop.exe")};
        return new {type="configure",url,model,key,dialect,access,mic,display,tts,voice,rate,edge,preference,adobe,headphones,watch,remember,recall=remember?recall:new string[0]};
    }
    internal static Settings Read(string path) {
        if (!File.Exists(path)) return new Settings();
        byte[] plain=ProtectedData.Unprotect(File.ReadAllBytes(path),null,DataProtectionScope.CurrentUser);
        var s=new JavaScriptSerializer().Deserialize<Settings>(Encoding.UTF8.GetString(plain));
        if(!s.Complete()) throw new InvalidDataException();
        if(s.access!="full") s.access="ask";
        s.mic=s.mic??""; if(String.IsNullOrEmpty(s.display)) s.display="auto";
        return s;
    }
    internal void Save(string path) {
        byte[] data=ProtectedData.Protect(Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(this)),null,DataProtectionScope.CurrentUser);
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        string tmp=path+".new";
        try {
            File.WriteAllBytes(tmp,data);
            if(File.Exists(path)) File.Replace(tmp,path,null); else File.Move(tmp,path);
        } finally { if(File.Exists(tmp)) File.Delete(tmp); }
    }
}
sealed class Device {
    public string id {get;set;}
    public string name {get;set;}
    public override string ToString(){return name;}
}
sealed class Notice {
    internal Dictionary<string,object> raw;
    public string type {get;set;}
    public string id {get;set;}
    public string text {get;set;}
    public bool? on {get;set;}
    public Device[] mics {get;set;}
    public LocalModel[] models {get;set;}
    public Device[] displays {get;set;}
}
interface ILink { bool Send(object item); }
sealed class Host : ILink, IDisposable {
    // x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION; BasicLimitInformation.LimitFlags
    [StructLayout(LayoutKind.Explicit,Size=144)] struct Limits { [FieldOffset(16)] internal uint flags; }
    [DllImport("kernel32.dll")] static extern IntPtr CreateJobObject(IntPtr attr,string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job,int kind,ref Limits data,int size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    IntPtr job;
    Process child;
    readonly BlockingCollection<string> queue=new BlockingCollection<string>(128);
    readonly UTF8Encoding utf=new UTF8Encoding(false);
    volatile bool connected, closing;
    internal bool Start(Action<Notice> receive, Action lost) {
        string root=AppDomain.CurrentDomain.BaseDirectory;
        string exe=Path.Combine(root,@"runtime\python.exe"), script=Path.Combine(root,@"engine\host.py");
        if(!File.Exists(exe)||!File.Exists(script)) return false;
        try {
            job=CreateJobObject(IntPtr.Zero,null);
            var limits=new Limits {flags=0x2000 | 0x1000}; // Kill only the host; document processes silently break away.
            if(job==IntPtr.Zero || !SetInformationJobObject(job,9,ref limits,144)) throw new IOException();
            var info=new ProcessStartInfo(exe,"-I -B -u \""+script+"\"") {
                WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
                StandardOutputEncoding=utf,StandardErrorEncoding=utf
            };
            child=Process.Start(info);
            if(!AssignProcessToJobObject(job,child.Handle)) throw new IOException();
            var proc=child;
            var output=proc.StandardOutput;
            var input=proc.StandardInput.BaseStream;
            var errors=proc.StandardError.BaseStream;
            connected=true;
            Action fail=delegate {
                if(closing) return;
                connected=false;
                try { if(!proc.HasExited) proc.Kill(); } catch {}
                if(!closing) lost();
            };
            ThreadPool.QueueUserWorkItem(delegate { try { errors.CopyTo(Stream.Null); } catch {} });
            ThreadPool.QueueUserWorkItem(delegate {
                try {
                    foreach(string line in queue.GetConsumingEnumerable()) {
                        var bytes=utf.GetBytes(line+"\n"); input.Write(bytes,0,bytes.Length); input.Flush();
                    }
                } catch { fail(); }
            });
            ThreadPool.QueueUserWorkItem(delegate {
                try {
                    string line; var json=new JavaScriptSerializer();
                    while((line=output.ReadLine())!=null && !closing) {
                        Notice msg;
                        try {
                            var raw=json.Deserialize<Dictionary<string,object>>(line);
                            string type=raw["type"] as string;
                            msg=(type=="cursor" || type=="ink") ? new Notice {type=type,raw=raw} : json.ConvertToType<Notice>(raw);
                        } catch { continue; }
                        if(msg!=null && msg.type!=null) receive(msg);
                    }
                } catch {} finally { fail(); }
            });
            return true;
        } catch { Dispose(); return false; }
    }
    public bool Send(object item) {
        return connected && !closing && queue.TryAdd(new JavaScriptSerializer().Serialize(item));
    }
    public void Dispose() {
        if(closing) return;
        closing=true;
        if(connected) queue.TryAdd("{\"type\":\"shutdown\"}");
        queue.CompleteAdding();
        if(child!=null) {
            try { if(!child.WaitForExit(connected?850:0)) child.Kill(); } catch {}
        }
        if(job!=IntPtr.Zero) CloseHandle(job);
        if(child!=null) { try {child.WaitForExit(500);} catch {} child.Dispose(); }
    }
}
}





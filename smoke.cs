using System;
using System.Threading;
namespace Fusion {
  class Smoke {
    static int Main(){
      using(var host = new Host()){
        var ready=new ManualResetEvent(false);var configured=new ManualResetEvent(false);var stop=new ManualResetEvent(false);
        bool lost=false;
        if(!host.Start(msg=>{
          if(msg.type=="ready") ready.Set();
          if(msg.type=="configured") configured.Set();
          if(msg.type=="status" && msg.text=="已停止") stop.Set();
        },()=>{lost=true;}))return 2;
        if(!ready.WaitOne(15000)) return 3;
        if(!host.Send(new Settings{model="模拟视觉 🚀",url="http://localhost:11434/v1"}.Packet()) || !configured.WaitOne(4000))return 4;
        if(!host.Send(new {type="stop"}) || !stop.WaitOne(4000) || lost) return 5;
        Console.WriteLine("PASS: C# host and packaged CPython handshake, UTF-8, configure without starting devices, stop + shutdown");
        return 0;
      }
    }
  }
}

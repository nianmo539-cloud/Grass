using System;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using System.Collections.Generic;
class Mock {
 static int Main(string[] args){
  Console.OutputEncoding=new UTF8Encoding(false); Console.InputEncoding=new UTF8Encoding(false);
  string root=Path.GetDirectoryName(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'));
  if(args.Length!=4 || args[0]!="-I" || args[1]!="-B" || args[2]!="-u" || args[3]!=Path.Combine(root,@"engine\host.py") || Environment.CurrentDirectory!=root)return 2;
  Console.Error.Write(new string('x',100000));
  Console.WriteLine("bad json");
  var json=new JavaScriptSerializer();
  string line;
  while((line=Console.ReadLine())!=null){
   var d=json.Deserialize<Dictionary<string,object>>(line);
   if((string)d["type"]=="stop"){
    Console.WriteLine(json.Serialize(new {type="status",text=System.Diagnostics.Process.GetCurrentProcess().Id.ToString()}));
    System.Threading.Thread.Sleep(15000);return 0;
   }
   if((string)d["type"]=="shutdown"){File.WriteAllText("closed.test","yes");return 0;}
   if((string)d["type"]=="devices") Console.WriteLine("{\"type\":\"devices\",\"mics\":[{\"id\":\"01\",\"name\":\"模拟设备\"}]}");
   if((string)d["type"]=="configure" && (string)d["model"]=="测试🚀") Console.WriteLine("{\"type\":\"ink\",\"points\":[1,2],\"extra\":\"原始\"}");
  }
  return 1;
 }
}


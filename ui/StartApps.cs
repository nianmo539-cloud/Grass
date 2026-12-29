using System;
using System.Collections.Generic;
using System.Text;
using System.Web.Script.Serialization;

// Read-only inventory, no query, command line or user data passed into the shell.
static class StartApps {
    [STAThread] static int Main() {
        try {
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
            dynamic entries=shell.NameSpace("shell:AppsFolder").Items();
            var rows=new List<string[]>();
            foreach(dynamic item in entries) {
                try {
                    string name=item.Name, id=item.Path;
                    if(String.IsNullOrWhiteSpace(name) || String.IsNullOrWhiteSpace(id))continue;
                    string target=item.ExtendedProperty("System.Link.TargetParsingPath") as string;
                    rows.Add(new[]{name,id,target??""});
                } catch(System.Runtime.InteropServices.COMException){}
            }
            var data=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(rows));
            Console.OpenStandardOutput().Write(data,0,data.Length);
            return 0;
        } catch {return 1;}
    }
}

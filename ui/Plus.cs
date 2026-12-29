using System;
using System.Collections.Generic;
using System.Windows.Controls;
namespace Fusion {
sealed partial class Pilot {
    static readonly string[] endpoints={"","http://127.0.0.1:17543/v1","https://openrouter.ai/api/v1","https://openrouter.ai/api/v1"};
    static readonly string[] models={"","qwen3-vl:2b","google/gemma-4-31b-it:free","openrouter/free"};
    bool filling,installing,forget;
    void Plus(){
        var list=Combo("Provider");
        list.ItemsSource=new[]{"手动配置","Grass 本机 · 无需密钥","OpenRouter · Gemma 4 31B 免费版","OpenRouter · 免费自动路由"};
        list.SelectionChanged+=delegate {
            int i=list.SelectedIndex;
            Label("ProviderInfo").Text=i>1?"需自行填写 OpenRouter 密钥，有额度限制。屏幕和对话会发送至第三方模型。":"本机视觉首次下载约 3.7 GB，优先使用 E 盘。也可查找已有模型。";
            if(filling || i<1)return;
            filling=true;
            ResetDestination(); Combo("Dialect").SelectedIndex=0;
            Find<TextBox>("Url").Text=endpoints[i];Find<TextBox>("Model").Text=models[i];
            Combo("Local").SelectedIndex=-1; filling=false;
        };
        Find<TextBox>("Url").TextChanged+=delegate {if(!filling){list.SelectedIndex=0;ResetDestination();}};
        Find<TextBox>("Model").TextChanged+=delegate {if(!filling){list.SelectedIndex=0;Combo("Access").SelectedIndex=0;}};
        Click("InstallLocal",delegate {
            if(installing){Stop();return;}
            if(Idle() && Send(new {type="install_local"})){
                Installing(true);Label("LocalInfo").Text="正在检查本机组件…";
            }
        });
        Click("Forget",delegate {forget=true;Show("MemList",false);Label("Validation").Text="保存后将清空任务标题。";});
    }
    void Installing(bool value){
        installing=value;Btn("InstallLocal").Content=value?"停止安装":"安装 / 启动";
        Btn("Save").IsEnabled=!value;Btn("VerifyModel").IsEnabled=!value;
    }
    void ResetDestination(){
        Find<PasswordBox>("Secret").Clear();Find<TextBox>("Preference").Clear();
        Combo("Access").SelectedIndex=0;Find<CheckBox>("Watch").IsChecked=false;
        Find<CheckBox>("Remember").IsChecked=false;forget=true;Show("MemList",false);
    }
    void ReadOptions(){
        filling=false;forget=false;
        int idx=Array.IndexOf(models,current.model);
        Combo("Provider").SelectedIndex=0;
        filling=true;
        if(idx>0 && endpoints[idx]==current.url && current.dialect==kinds[0])Combo("Provider").SelectedIndex=idx;
        filling=false;
        Find<CheckBox>("Headphones").IsChecked=current.headphones;
        Find<CheckBox>("Watch").IsChecked=current.watch;
        Find<CheckBox>("Remember").IsChecked=current.remember;
        var titles=current.recall??new string[0];
        Find<TextBox>("MemList").Text=String.Join("\n",titles);Show("MemList",titles.Length>0);
    }
    void ApplyOptions(Settings next){
        next.headphones=Find<CheckBox>("Headphones").IsChecked==true;
        next.watch=Find<CheckBox>("Watch").IsChecked==true;
        next.remember=next.dialect==kinds[0] && Find<CheckBox>("Remember").IsChecked==true;
        if(next.remember && !forget && next.url==current.url && next.model==current.model && next.key==current.key)next.recall=current.recall??new string[0];
    }
    void Record(string title){
        if(!current.remember || current.dialect!=kinds[0] || String.IsNullOrWhiteSpace(title))return;
        string lower=title.ToLowerInvariant();
        foreach(string word in new[]{"密码","验证码","密钥","口令","password","secret","token","api key","api_key","sk-","••••"})if(lower.Contains(word))return;
        title=title.Trim().Replace('\n',' ').Replace('\r',' ');if(title.Length>160)title=title.Substring(0,160);
        var items=new List<string>(current.recall??new string[0]);items.Remove(title);items.Add(title);
        if(items.Count>12)items.RemoveRange(0,items.Count-12);
        current.recall=items.ToArray();try{current.Save(path);}catch{State("记忆未保存，请检查设置目录",true);}
    }
}
}

// Offline WPF fixture. Only its own local window handle is ever inspected.
// There is no browser, network connection, user profile or device in the test.
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Web.Script.Serialization;

class LocalArea : StackPanel {
    public AutomationControlType Role;
    public string Css="";
    public LocalArea(AutomationControlType role,string name) {
        Role=role;
        AutomationProperties.SetName(this,name);
        MinHeight=16;
    }
    protected override AutomationPeer OnCreateAutomationPeer() { return new LocalPeer(this); }
}
class LocalPeer: FrameworkElementAutomationPeer,IValueProvider {
    LocalArea local;
    public LocalPeer(LocalArea area):base(area) {local=area;}
    protected override AutomationControlType GetAutomationControlTypeCore(){return local.Role;}
    protected override string GetClassNameCore(){return local.Css;}
    protected override bool IsControlElementCore() {return true;}
    protected override bool IsContentElementCore() {return true;}
    public override object GetPattern(PatternInterface api) {
        if(local.Role==AutomationControlType.Document&&api==PatternInterface.Value)return this;
        return base.GetPattern(api);
    }
    public bool IsReadOnly {get{return true;}}
    // An inert string for the native page identity check, never navigated.
    public string Value {get{return "http://ac.assets/web/ac/spa/index.html?fixture=1#/remote-print";}}
    public void SetValue(string text){throw new InvalidOperationException();}
}
class StyledButton:Button {
    public string Css="";
    protected override AutomationPeer OnCreateAutomationPeer(){return new StyledPeer(this);}
}
class StyledPeer:ButtonAutomationPeer{
    StyledButton btn;
    public StyledPeer(StyledButton b):base(b){btn=b;}
    protected override string GetClassNameCore(){return btn.Css;}
}

class DialogFixture {
    static int clicks;
    static int stops,confirms;
    static void FakeBench(){
        var page=new LocalArea(AutomationControlType.Document,"Fixture");
        var item=new LocalArea(AutomationControlType.Group,""){Css="printer-item selected"};
        foreach(var val in new[]{Printer,Model,"Printing"})item.Children.Add(new TextBlock{Text=val});
        page.Children.Add(item);
        var card=new LocalArea(AutomationControlType.Group,""){Css="module-body module-body--detail-hot"};
        card.Children.Add(new TextBlock{Text=task});
        var end=new StyledButton{Content="结束",Css="action-btn stop-btn"};
        card.Children.Add(end);
        page.Children.Add(card);
        page.Children.Add(new TextBlock{Text="设备信息"});
        page.Children.Add(new TextBlock{Text=Printer});
        page.Children.Add(new TextBlock{Text=Model});
        end.Click+=(s,e)=>{
            stops++;
            var box=new LocalArea(AutomationControlType.Group,""){Css="wb2-local"};
            box.Children.Add(new TextBlock{Text="正在打印中，确定要停止吗？"});
            box.Children.Add(new StyledButton{Content="取消",Css="wb2-ghost-btn"});
            var yes=new StyledButton{Content="确定",Css="wb2-danger-btn-sm"};
            yes.Click+=(o,args)=>{confirms++;};
            box.Children.Add(yes);
            page.Children.Add(box);
        };
        window.Content=page;
    }
    static Dictionary<string,object> BenchCall(AutomationElement root){
        var doc=root.FindFirst(TreeScope.Descendants,new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Document));
        adapter.GetField("args",flags).SetValue(null,fields);
        var result=adapter.GetMethod("ControlTask",flags).Invoke(null,new object[]{doc,"workbench_stop"});
        return json.Deserialize<Dictionary<string,object>>(json.Serialize(result));
    }
    static Window window;
    static TextBlock message;
    static Button material;
    static IntPtr hwnd;
    static readonly string stem="SNA000B111C222";
    static readonly string task=stem+"-1234567801";
    const string Printer="Local fixture 01";
    const string Model="Anycubic Kobra X";
    static readonly JavaScriptSerializer json=new JavaScriptSerializer();
    static Dictionary<string,object> fields=new Dictionary<string,object>();
    static BindingFlags flags=BindingFlags.NonPublic|BindingFlags.Static;
    static Type adapter=typeof(SlicerNextDesktop);
    static Dictionary<string,object> Inspect(AutomationElement root,string op) {
        adapter.GetField("args",flags).SetValue(null,fields);
        var result=adapter.GetMethod("Inspect",flags).Invoke(null,new object[]{root,op});
        return json.Deserialize<Dictionary<string,object>>(json.Serialize(result));
    }
    static bool Blocked(Dictionary<string,object> result) {
        return result.ContainsKey("invoked") && !(bool)result["invoked"]&&clicks==0;
    }
    static void Label(string text){
        window.Dispatcher.Invoke(new Action(()=>message.Text=text));
        Thread.Sleep(130);
    }
    static void Run(){
        string stage="initial";
        try {
            Thread.Sleep(250);
            var root=AutomationElement.FromHandle(hwnd);
            if(root.Current.ProcessId!=System.Diagnostics.Process.GetCurrentProcess().Id)throw new InvalidOperationException("Own window required");
            fields.Add("stem",stem);
            fields.Add("task",task);
            fields.Add("printer",Printer);
            fields.Add("machine",Model);
            fields.Add("ack","unconfirmed");
            stage="observe";
            var frame=Inspect(root,"observe");
            if((string)frame["phase"]!="dialog")throw new InvalidOperationException("Expected local document");
            fields["dialog"]=frame["dialog"];
            fields["stamp"]=frame["stamp"];
            stage="authorization";
            bool bad=Blocked(Inspect(root,"send"));
            fields["ack"]="confirmed-single-plate";
            fields["printer"]="Wrong local target";
            bool wrong=Blocked(Inspect(root,"send"));
            fields["printer"]=Printer;
            stage="mapping changed";
            window.Dispatcher.Invoke(new Action(()=>material.Content="PLA 2"));
            Thread.Sleep(200);
            bool stale=Blocked(Inspect(root,"send"));
            var current=Inspect(root,"observe");
            if((string)current["stamp"]==(string)fields["stamp"])throw new InvalidOperationException("Expected a changed fingerprint");
            fields["stamp"]=current["stamp"];
            stage="submit to own button";
            int before=clicks;
            var reply=Inspect(root,"send");
            if(!reply.ContainsKey("receipt")){
                Console.WriteLine(json.Serialize(new{error="local button did not fire",reply=reply,tree=current["rows"]}));
                return;
            }
            stage="receipts";
            Label("文件上传失败");
            var failure=Inspect(root,"receipt")["receipt"];
            Label("正在发送打印任务…(20%)");
            var progress=Inspect(root,"receipt")["receipt"];
            Label("请确认是否继续");
            var waiting=Inspect(root,"receipt")["receipt"];
            fields["dialog"]="different";
            var changed=!(bool)Inspect(root,"receipt")["ok"];
            stage="workbench";
            window.Dispatcher.Invoke(new Action(FakeBench));
            Thread.Sleep(260);
            fields["ack"]="stop-only-this-task";
            fields["job_stem"]="SN999999999999";
            fields["task"]="SN999999999999-1234567801";
            var blocked=BenchCall(root);
            bool rejected=!(bool)blocked["task_matches"]&&stops==0&&confirms==0;
            fields["job_stem"]=stem;
            fields["task"]=task;
            var good=BenchCall(root);
            Thread.Sleep(240);
            Console.WriteLine(json.Serialize(new {before=before,total=clicks,wrong_target=wrong,stale=stale,bad_ack=bad,
              wrong_task_blocked=rejected,correct_task=good["task_matches"],end_count=stops,confirm_count=confirms,cancel_result=good["phase"],
              receipt=reply["receipt"],failure=failure,waiting=waiting,progress=progress,dialog_changed=changed}));
        }catch(Exception e){
            Console.WriteLine(json.Serialize(new{error=e.GetBaseException().Message,stage=stage,kind=e.GetBaseException().GetType().Name}));
        }finally{
            window.Dispatcher.BeginInvoke(new Action(()=>window.Close()));
        }
    }
    [STAThread]
    public static void Main(){
        Console.OutputEncoding=new System.Text.UTF8Encoding(false);
        var app=new Application();
        window=new Window{Width=380,Height=440,Left=5,Top=5,Title="Isolated offline dialog test",ShowInTaskbar=false,ShowActivated=false};
        var page=new LocalArea(AutomationControlType.Document,"Mock page");
        var dialog=new LocalArea(AutomationControlType.Window,"开始打印");
        window.Content=page;
        page.Children.Add(dialog);
        foreach(string val in new[]{"打印任务：",task,"for",Model})dialog.Children.Add(new TextBlock{Text=val});
        material=new Button{Content="PLA 4"};
        dialog.Children.Add(material);
        dialog.Children.Add(new TextBlock{Text="请选择打印机"});
        dialog.Children.Add(new LocalArea(AutomationControlType.ComboBox,""));
        dialog.Children.Add(new TextBlock{Text=Printer});
        var submit=new Button{Content="发送打印"};
        message=new TextBlock{Text="本地模拟"};
        submit.Click+=(sender,eventArgs)=>{
            Interlocked.Increment(ref clicks);
            message.Text="任务发送成功，即将跳转工作台(3 s)";
        };
        dialog.Children.Add(submit);
        dialog.Children.Add(message);
        window.ContentRendered+=(s,e)=>{
            if(hwnd!=IntPtr.Zero)return;
            hwnd=new WindowInteropHelper(window).Handle;
            var thread=new Thread(Run);
            thread.IsBackground=true;
            thread.SetApartmentState(ApartmentState.MTA);
            thread.Start();
        };
        app.Run(window);
    }
}

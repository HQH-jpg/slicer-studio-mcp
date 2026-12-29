using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using System.Runtime.InteropServices;
using System.Reflection;
using System.Security.Cryptography;
[assembly: AssemblyTitle("Slicer Next MCP | Official print dialog adapter")]
[assembly: AssemblyVersion("1.2.0.0")]

partial class SlicerNextDesktop {
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static Dictionary<string,object> args;
    static string Param(string name) {
        object value;
        return args.TryGetValue(name,out value) ? Convert.ToString(value) : "";
    }
    static object Fail(string code) {return new {ok=false,reason=code};}
    static object NoSubmit() { return new {ok=false,reason="precondition_changed",invoked=false}; }
    static bool Visible(AutomationElement el) {return el.Current.IsEnabled && !el.Current.IsOffscreen;}
    static bool Has(AutomationElement el,AutomationPattern pattern) {
        object value;
        return el.TryGetCurrentPattern(pattern,out value);
    }
    static bool Invoke(AutomationElement el) {
        object obj;
        if(!Visible(el) || !el.TryGetCurrentPattern(InvokePattern.Pattern,out obj))return false;
        ((InvokePattern)obj).Invoke();
        return true;
    }
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window,out RectI rect);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd,uint message,IntPtr wParam,IntPtr lParam);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint tid);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(
        IntPtr hObj,int index,StringBuilder output,uint length,out uint needed);
    static bool PrivateDesktop(){
        var s=new StringBuilder(128);
        uint needed;
        if(!GetUserObjectInformation(GetThreadDesktop(GetCurrentThreadId()),2,s,256,out needed))return false;
        return String.Equals(s.ToString(),"SlicerNextMCP_"+Param("stem"),StringComparison.Ordinal);
    }
    static object ClosePreview(AutomationElement root,List<AutomationElement> documents){
        if(!PrivateDesktop()||Param("scope")!="release-own-preview")return Fail("not_background");
        var h=new IntPtr(root.Current.NativeWindowHandle);
        if(h==IntPtr.Zero)return Fail("no_handle");
        if(documents.Count==1){
            var doc=documents[0];
            var txt=OfType(doc,ControlType.Text).Where(e=>!e.Current.IsOffscreen).Select(e=>e.Current.Name).ToList();
            if(!txt.Any(name=>Regex.IsMatch(name,"^"+Regex.Escape(Param("stem"))+@"(?:-\d{6,14})?$"))||
               txt.Any(name=>name.Contains("正在发送打印任务")))return Fail("unexpected_dialog");
            var btn=OfType(doc,ControlType.Button).Where(e=>!e.Current.IsOffscreen).ToList();
            var close=btn.Where(e=>e.Current.Name=="关闭此对话框").ToList();
            if(close.Count!=1||btn.Count(e=>e.Current.Name=="发送打印")!=1||!Invoke(close[0]))return Fail("dialog_blocked");
            for(int attempt=0;attempt<24 && !root.Current.IsEnabled;attempt++) System.Threading.Thread.Sleep(120);
        }
        if(!root.Current.IsEnabled || root.Current.NativeWindowHandle!=h.ToInt32()||
            !root.Current.Name.StartsWith(Param("stem"),StringComparison.Ordinal))return Fail("preview_blocked");
        using(var p=Process.GetProcessById(root.Current.ProcessId)){
            if(!PostMessage(h,0x0010,IntPtr.Zero,IntPtr.Zero))return Fail("close_failed");
            if(!p.WaitForExit(6500))return Fail("close_pending");
        }
        return new {ok=true,phase="closed"};
    }
    [StructLayout(LayoutKind.Sequential)] struct RectI {public int left,top,right,bottom;}
    static object OpenReview(AutomationElement root,AutomationElement entry,bool bench=false) {
        if(!Visible(root)||!Visible(entry)||!(bench?IsBenchEntry(entry):IsRemoteEntry(entry)))return Fail("blocked_preview");
        if(Invoke(entry))return new {ok=true,phase="opening"};
        // Slicer Next 2.0.1 uses a custom wx pane without InvokePattern for this
        // single, non-submitting action. Address its verified child HWND only.
        var child=new IntPtr(entry.Current.NativeWindowHandle);
        var parent=new IntPtr(root.Current.NativeWindowHandle);
        if(entry.Current.ProcessId!=root.Current.ProcessId || !IsChild(parent,child))return Fail("wrong_control");
        var target=AutomationElement.FromHandle(child);
        if(!(bench?IsBenchEntry(target):IsRemoteEntry(target))||!Visible(target))return Fail("preview_changed");
        RectI bounds;
        if(!GetClientRect(child,out bounds)||bounds.right<12||bounds.bottom<10||
            bounds.right>720 || bounds.bottom>200)return Fail("bad_control_size");
        IntPtr point=new IntPtr((bounds.right/2)|((bounds.bottom/2)<<16));
        if(!PostMessage(child,0x201,new IntPtr(1),point)||!PostMessage(child,0x202,IntPtr.Zero,point))
            return Fail("entry_unavailable");
        return new {ok=true,phase="opening"};
    }
    static string Hash(object value) {
        using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(Json.Serialize(value)))).Replace("-","").ToLowerInvariant();
    }
    static string Receipt(AutomationElement doc) {
        string text=String.Join("\n",OfType(doc,ControlType.Text).Where(el=>!el.Current.IsOffscreen)
             .Select(el=>el.Current.Name.Trim()).Where(s=>s!=Param("printer")&&s!=Param("task")).Take(140));
        if(Regex.IsMatch(text,@"(?m)^任务发送成功(?:$|[,，。！!\s])"))return "official_success";
        if(text.Contains("发送失败")||text.Contains("上传失败")||text.Contains("上传文件失败"))return "official_failure";
        if(text.Contains("确认清盘")||text.Contains("是否继续")||text.Contains("请确认")||text.Contains("确认打印"))return "operator_needed";
        if(text.Contains("正在发送打印任务"))return "sending";
        return "unknown";
    }
    static object WatchReceipt(AutomationElement doc) {
        string receipt="unknown";
        var timer=Stopwatch.StartNew();
        do {
            try {
                string observed=Receipt(doc);
                if(observed!="unknown")receipt=observed;
                if(receipt!="unknown" && receipt!="sending")break;
            } catch(ElementNotAvailableException){break;}
            System.Threading.Thread.Sleep(220);
        } while(timer.ElapsedMilliseconds<(Param("stop_test")=="yes"?1800:14000));
        return new {ok=true,phase="submitted",invoked=true,receipt=receipt};
    }
    static object Send(AutomationElement doc, List<AutomationElement> all,string stamp) {
        if(Param("ack")!="confirmed-single-plate"||!String.Equals(Param("stamp"),stamp,StringComparison.Ordinal)||
           !IsRemote(doc)||!Regex.IsMatch(Param("task"),"^"+Regex.Escape(Param("stem"))+@"(?:-\d{6,14})?$")||
           String.IsNullOrWhiteSpace(Param("printer"))||String.IsNullOrWhiteSpace(Param("machine")))return NoSubmit();
        var shown=all.Where(el=>!el.Current.IsOffscreen).ToList();
        var windows=shown.Where(el=>Kind(el)=="Window").ToList();
        var names=shown.Where(el=>Kind(el)=="Text").Select(el=>el.Current.Name.Trim()).ToList();
        var btn=shown.Where(el=>Kind(el)=="Button"&&el.Current.Name=="发送打印").ToList();
        var items=shown.Where(el=>Kind(el)=="Text"||Kind(el)=="ComboBox").ToList();
        int combo=items.FindIndex(el=>Kind(el)=="ComboBox");
        if(windows.Count!=1||windows[0].Current.Name!="开始打印"||btn.Count!=1||!Visible(btn[0])||
           !Has(btn[0],InvokePattern.Pattern)||!names.Contains(Param("task"))||!names.Contains(Param("machine"))||
           !names.Contains("请选择打印机")||combo<0||combo+1>=items.Count||items[combo+1].Current.Name.Trim()!=Param("printer")||
           shown.Count(el=>Kind(el)=="ComboBox")!=1||shown.Any(el=>Kind(el)=="ListItem"||Kind(el)=="Edit"))return NoSubmit();
        if(!Invoke(btn[0]))return NoSubmit();
        return WatchReceipt(doc);
    }
    static string PatternValue(AutomationElement el) {
        object p;
        if(el.TryGetCurrentPattern(ValuePattern.Pattern,out p))
            return ((ValuePattern)p).Current.Value ?? "";
        return "";
    }
    static string Kind(AutomationElement el) {
        return el.Current.ControlType.ProgrammaticName.Replace("ControlType.","");
    }
    static string Id(AutomationElement el) {return String.Join(".",el.GetRuntimeId());}
    static bool IsRemote(AutomationElement el) {
        if(el.Current.ControlType!=ControlType.Document)return false;
        Uri uri;
        if(!Uri.TryCreate(PatternValue(el),UriKind.Absolute,out uri))return false;
        return uri.Scheme=="http" && uri.Host=="ac.assets" && uri.AbsolutePath=="/web/ac/spa/index.html" && uri.Fragment=="#/remote-print";
    }
    static IEnumerable<AutomationElement> Children(AutomationElement root) {
        return root.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<AutomationElement>();
    }
    static IEnumerable<AutomationElement> OfType(AutomationElement root,ControlType type) {
        return root.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.ControlTypeProperty,type)).Cast<AutomationElement>();
    }
    static bool IsRemoteEntry(AutomationElement el) {
        return (el.Current.Name=="远程打印" || el.Current.Name=="Remote Print") &&
               el.Current.ControlType==ControlType.Pane && !el.Current.IsOffscreen &&
               el.Current.NativeWindowHandle!=0;
    }
    static List<AutomationElement> MaterialLabels(AutomationElement doc) {
        var shown=Children(doc).Where(el=>!el.Current.IsOffscreen).ToList();
        if(!IsRemote(doc)||shown.Count(e=>Kind(e)=="Window")!=1||
             !shown.Any(e=>Kind(e)=="Window"&&e.Current.Name=="开始打印")||
             shown.Count(e=>Kind(e)=="ComboBox")!=1||
             shown.Count(e=>Kind(e)=="Button"&&e.Current.Name=="发送打印")!=1 ||
             shown.Any(e=>Kind(e)=="Edit"||Kind(e)=="ListItem"))return null;
        var items=shown.Where(e=>Kind(e)=="Text"||Kind(e)=="ComboBox"||Kind(e)=="Button").ToList();
        int start=items.FindIndex(e=>Kind(e)=="Text"&&e.Current.Name=="for");
        int end=items.FindIndex(e=>Kind(e)=="Text"&&e.Current.Name=="请选择打印机");
        int box=items.FindIndex(e=>Kind(e)=="ComboBox");
        int task=items.FindIndex(e=>Kind(e)=="Text"&&e.Current.Name=="打印任务：");
        if(task<0||task+1>=start||start+1>=end||end>=box||box+1>=items.Count||
           !Regex.IsMatch(items[task+1].Current.Name,"^"+Regex.Escape(Param("stem"))+@"(?:-\d{6,14})?$")||
           items[task+1].Current.Name!=Param("task")||items[start+1].Current.Name!=Param("machine")||
           items[box+1].Current.Name.Trim()!=Param("printer")||String.IsNullOrWhiteSpace(Param("printer")))return null;
        var labels=items.GetRange(start+2,end-start-2).Where(e=>Kind(e)=="Button"&&e.Current.Name.Trim()!="").ToList();
        if(labels.Count==0||labels.Count>16||labels.Any(e=>!Regex.IsMatch(e.Current.Name.Trim(),
                @"^[A-Za-z0-9][A-Za-z0-9 _+./()\-]{0,46} (?:-|[1-9][0-9]?)$")))return null;
        return labels;
    }
    static readonly Regex SlotLabel=new Regex(@"^([1-9][0-9]?) ([-A-Za-z0-9 _+./()]{1,48}?)(?: select_item_click)?$");
    static List<AutomationElement> OpenSlots(AutomationElement doc) {
        var buttons=OfType(doc,ControlType.Button).Where(el=>!el.Current.IsOffscreen).ToList();
        int last=buttons.FindIndex(b=>b.Current.Name=="发送打印");
        if(last<0)return new List<AutomationElement>();
        return buttons.Skip(last+1).Where(e=>SlotLabel.IsMatch(e.Current.Name.Trim())).ToList();
    }
    static object Slots(AutomationElement doc,string op) {
        int number;
        if(!Int32.TryParse(Param("index"),out number)||number<1||number>16)return Fail("index");
        var labels=MaterialLabels(doc);
        if(labels==null||labels.Count<number||OpenSlots(doc).Count!=0)return Fail("mapping_unavailable");
        var label=labels[number-1];
        if(label.Current.Name.Trim()!=Param("label")||!Invoke(label))return Fail("mapping_changed");
        try {
            var opts=new List<AutomationElement>();
            for(int attempt=0;attempt<12;attempt++){
                System.Threading.Thread.Sleep(150);
                opts=OpenSlots(doc);
                if(opts.Count>0)break;
            }
            if(opts.Count==0||opts.Count>64)return Fail("no_options");
            var choices=opts.Select(e=>new{item=e,match=SlotLabel.Match(e.Current.Name.Trim())})
                .Select(x=>new{item=x.item,slot=Int32.Parse(x.match.Groups[1].Value),
                    material=x.match.Groups[2].Value.Trim(),enabled=Visible(x.item)&&Has(x.item,InvokePattern.Pattern)}).ToList();
            if(choices.Select(c=>c.slot).Distinct().Count()!=choices.Count)return Fail("ambiguous_slots");
            if(op=="slots")return new {ok=true,phase="slots",
                slots=choices.Select(c=>new {slot=c.slot,material=c.material,enabled=c.enabled&&c.material!="-"}).ToArray()};
            var current=MaterialLabels(doc);
            if(current==null||current.Count<number||current[number-1].Current.Name.Trim()!=Param("label"))return Fail("mapping_changed");
            var found=choices.Where(c=>c.slot.ToString()==Param("slot")&&c.material==Param("material")&&
                     c.enabled&&c.material!="-").ToList();
            if(found.Count!=1)return Fail("slot_unavailable");
            var fresh=SlotLabel.Match(found[0].item.Current.Name.Trim());
            if(!fresh.Success||fresh.Groups[1].Value!=Param("slot")||fresh.Groups[2].Value!=Param("material")||
                !Invoke(found[0].item))return Fail("slot_unavailable");
            System.Threading.Thread.Sleep(550);
            return new {ok=true,phase="mapped"};
        }finally{
            if(OpenSlots(doc).Count!=0){
                var current=MaterialLabels(doc);
                if(current!=null&&current.Count>=number)Invoke(current[number-1]);
            }
            System.Threading.Thread.Sleep(330);
        }
    }
    static object Inspect(AutomationElement root, string op) {
        if(IsBenchOperation(op))return Workbench(root,op);
        var documents=OfType(root,ControlType.Document).Where(IsRemote).ToList();
        if(documents.Count>1)return Fail("multiple_dialogs");
        if(op=="close_preview")return ClosePreview(root,documents);
        if(documents.Count==0){
            var names=OfType(root,ControlType.Pane).Where(IsRemoteEntry).ToList();
            if(op=="open_review" && names.Count==1)return OpenReview(root,names[0]);
            if(op=="send")return NoSubmit();
            return new {ok=true,phase="preview",enabled=names.Count==1 && names[0].Current.IsEnabled,
                active=root.Current.IsEnabled, count=names.Count};
        }
        var doc=documents[0];
        if(op=="slots"||op=="set_slot")return Slots(doc,op);
        if(op=="receipt"){
            if(Param("dialog")!=Id(doc))return Fail("dialog_changed");
            return new {ok=true,phase="submitted",receipt=Receipt(doc)};
        }
        var all=Children(doc).ToList();
        if(op=="expand" || op=="choose"){
            if(!all.Any(e=>Kind(e)=="Text"&&e.Current.Name=="请选择打印机") ||
               !all.Any(e=>Kind(e)=="Text"&&e.Current.Name.StartsWith(Param("stem"),StringComparison.Ordinal))||
               all.Count(e=>Kind(e)=="Window"&&!e.Current.IsOffscreen)!=1)return Fail("not_ready");
            var boxes=all.Where(e=>Kind(e)=="ComboBox" && e.Current.IsEnabled && !e.Current.IsOffscreen).ToList();
            if(boxes.Count!=1)return Fail("no_unique_selector");
            object x;
            if(!boxes[0].TryGetCurrentPattern(ExpandCollapsePattern.Pattern,out x))return Fail("no_expand");
            var exp=(ExpandCollapsePattern)x;
            if(exp.Current.ExpandCollapseState!=ExpandCollapseState.Expanded)exp.Expand();
            System.Threading.Thread.Sleep(600);
            var opts=OfType(doc,ControlType.ListItem).ToList();
            string[] labels=opts.Select(el=>el.Current.Name.Trim()).Where(n=>n.Length>0&&n.Length<180).ToArray();
            if(op=="expand"){
                if(exp.Current.ExpandCollapseState==ExpandCollapseState.Expanded) {
                    // WebView2 may report UIA_E_INVALIDOPERATION after closing the popup.
                    // Only accept this if a fresh query confirms that the list is gone.
                    for(int attempt=0;attempt<3;attempt++){
                        if(exp.Current.ExpandCollapseState==ExpandCollapseState.Expanded){
                            try { exp.Collapse(); } catch(InvalidOperationException) {}
                        }
                        for(int wait=0;wait<8;wait++){
                            System.Threading.Thread.Sleep(140);
                            if(!OfType(doc,ControlType.ListItem).Any(e=>!e.Current.IsOffscreen))break;
                        }
                        if(!OfType(doc,ControlType.ListItem).Any(e=>!e.Current.IsOffscreen))break;
                        if(attempt==2)return Fail("selector_open");
                    }
                }
                return new {ok=true,phase="choices",devices=labels};
            }
            var targets=opts.Where(el=>el.Current.Name.Trim()==Param("printer")).ToList();
            if(targets.Count!=1 || !targets[0].Current.IsEnabled) return Fail("target_missing");
            if(targets[0].Current.IsOffscreen&&targets[0].TryGetCurrentPattern(ScrollItemPattern.Pattern,out x)){
                ((ScrollItemPattern)x).ScrollIntoView();
                System.Threading.Thread.Sleep(220);
            }
            if(!Invoke(targets[0])){
                if(!targets[0].TryGetCurrentPattern(SelectionItemPattern.Pattern,out x))return Fail("not_selectable");
                ((SelectionItemPattern)x).Select();
            }
            System.Threading.Thread.Sleep(1250);
            if(OfType(doc,ControlType.ListItem).Any(e=>!e.Current.IsOffscreen)){
                if(exp.Current.ExpandCollapseState==ExpandCollapseState.Expanded){
                    try { exp.Collapse(); } catch(InvalidOperationException) {}
                    System.Threading.Thread.Sleep(550);
                }
            }
            return new {ok=true,phase="chosen"};
        }
        if(op!="observe" && op!="send" && op!="open_review")return Fail("not_ready");
        var rows=new List<object>();
        foreach(var el in all.Take(400)) {
            string kind=Kind(el);
            if(!new[]{"Window","Text","Button","CheckBox","ComboBox","ListItem","RadioButton","TabItem","MenuItem","DataItem","Edit","List"}.Contains(kind))continue;
            string n=el.Current.Name ?? "";
            if(n.Length>256 || el.Current.IsPassword)continue;
            object p;
            string toggle=el.TryGetCurrentPattern(TogglePattern.Pattern,out p) ? ((TogglePattern)p).Current.ToggleState.ToString() : "";
            rows.Add(new {kind=kind,name=n,enabled=el.Current.IsEnabled,off=el.Current.IsOffscreen,id=Id(el),
             toggle=toggle,invoke=el.TryGetCurrentPattern(InvokePattern.Pattern,out p),
             select=el.TryGetCurrentPattern(SelectionItemPattern.Pattern,out p),
             expand=el.TryGetCurrentPattern(ExpandCollapsePattern.Pattern,out p)});
        }
        string stamp=Hash(new {window=Id(root),dialog=Id(doc),rows=rows});
        if(op=="send")return Send(doc,all,stamp);
        return new {ok=true,phase="dialog",dialog=Id(doc),stamp=stamp,rows=rows};
    }
    static object Run() {
        string op=Param("op");
        if(!IsBenchOperation(op)&&!new[]{"observe","open_review","expand","choose","slots","set_slot","send","receipt","close_preview"}.Contains(op))return Fail("unsupported");
        if(Param("background")=="yes"&&!PrivateDesktop())return Fail("not_background");
        int id;
        if(!Int32.TryParse(Param("pid"),out id)||id<=0)return Fail("no_process");
        using(var proc=Process.GetProcessById(id)){
            var path=proc.MainModule.FileName;
            if(!String.Equals(path,Param("exe"),StringComparison.OrdinalIgnoreCase)||
               !String.Equals(Path.GetFileName(path),"AnycubicSlicerNext.exe",StringComparison.OrdinalIgnoreCase))
                return Fail("different_app");
            string stem=Param("stem");
            if(!Regex.IsMatch(stem,@"^SN[a-zA-Z0-9]{6,24}$"))return Fail("invalid_stem");
            var roots=AutomationElement.RootElement.FindAll(TreeScope.Children,
                new PropertyCondition(AutomationElement.ProcessIdProperty,id)).Cast<AutomationElement>().Where(e=>
                Regex.IsMatch(e.Current.Name,"^"+Regex.Escape(stem)+@"(?:（个人模式）|\s*\(Personal Mode\))?$",
                RegexOptions.CultureInvariant|RegexOptions.IgnoreCase)).ToList();
            if(roots.Count!=1)return Fail("not_ready");
            return Inspect(roots[0],op);
        }
    }
    [MTAThread]
    public static void Main() {
        Console.InputEncoding=new UTF8Encoding(false);
        Console.OutputEncoding=new UTF8Encoding(false);
        object result;
        try{
            args=Json.Deserialize<Dictionary<string,object>>(Console.In.ReadToEnd());
            result=Run();
        }catch(ArgumentException){result=Fail("not_running");}
        catch(ElementNotAvailableException){result=Fail("ui_changed");}
        catch(Exception){result=Fail("access_unavailable");}
        Console.WriteLine(Json.Serialize(result));
    }
}

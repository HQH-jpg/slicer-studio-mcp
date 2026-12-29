using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Automation;
using System.Text.RegularExpressions;

partial class SlicerNextDesktop {
    static bool IsBenchOperation(string op) {
        return new []{"workbench_open","workbench_read","workbench_choose","workbench_stop","workbench_confirm"}.Contains(op);
    }
    static bool IsBenchEntry(AutomationElement el){
        return el.Current.Name=="工作台" && el.Current.ControlType==ControlType.Pane&&
               !el.Current.IsOffscreen&&el.Current.NativeWindowHandle!=0&&el.Current.ClassName=="wxWindowNR";
    }
    static string Page(AutomationElement doc) {
        if(doc.Current.ControlType!=ControlType.Document)return "";
        Uri url;
        if(!Uri.TryCreate(PatternValue(doc),UriKind.Absolute,out url))return "";
        if(url.Scheme!="http"||url.Host!="ac.assets"||url.AbsolutePath!="/web/ac/spa/index.html")return "";
        return url.Fragment.Split('?')[0];
    }
    static object Workbench(AutomationElement root, string op) {
        if(!PrivateDesktop()||!Visible(root))return Fail("not_own_desktop");
        var documents=OfType(root,ControlType.Document).Where(el=>!el.Current.IsOffscreen).ToList();
        var matches=documents.Where(e=>Page(e)=="#/workbench/personal").ToList();
        if(op=="workbench_open" && matches.Count==0){
            var candidates=OfType(root,ControlType.Pane).Where(IsBenchEntry).ToList();
            if(candidates.Count!=1||documents.Any(IsRemote))return Fail("no_single_entry");
            return OpenReview(root,candidates[0],true);
        }
        if(matches.Count!=1)return Fail("waiting_for_workbench");
        var doc=matches[0];
        return ControlTask(doc,op);
    }
    static List<AutomationElement> Css(AutomationElement root,string cls) {
        return root.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.ClassNameProperty,cls))
            .Cast<AutomationElement>().Where(e=>!e.Current.IsOffscreen).ToList();
    }
    static string[] Labels(AutomationElement root){
        var labels=new List<string>();
        foreach(var el in OfType(root,ControlType.Text)){
            try { if(!el.Current.IsOffscreen)labels.Add(el.Current.Name.Trim()); }
            catch(ElementNotAvailableException){continue;}
        }
        return labels.ToArray();
    }
    static bool TitleMatches(string title){
        string expected=Param("task"),origin=Param("job_stem");
        if(!Regex.IsMatch(origin,@"^SN[A-F0-9]{12}$")||
            !Regex.IsMatch(expected,"^"+Regex.Escape(origin)+@"(?:-\d{6,14})?$"))return false;
        return Regex.IsMatch(title.Trim(),"^(?:"+Regex.Escape(origin)+"|"+Regex.Escape(expected)+
            @")(?:\.gcode(?:\.3mf)?|\.3mf)?$",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    }
    static bool ValidPanel(AutomationElement doc,AutomationElement target,string printer,string machine){
        if(target.Current.ClassName!="printer-item selected")return false;
        var text=Labels(target);
        if(text.Length<3||text[0]!=printer||text[1]!=machine)return false;
        var panel=Labels(doc);
        int index=Array.IndexOf(panel,"设备信息");
        return index>=0&&panel.Skip(index+1).Take(12).Contains(printer)&&panel.Skip(index+1).Take(12).Contains(machine);
    }
    static bool ActiveTitle(AutomationElement card){
        var text=OfType(card,ControlType.Text).FirstOrDefault(e=>!e.Current.IsOffscreen);
        return text!=null&&TitleMatches(text.Current.Name);
    }
    static bool IsStopPrompt(AutomationElement doc) {
        var notes=doc.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.NameProperty,"正在打印中，确定要停止吗？"))
            .Cast<AutomationElement>().Where(e=>!e.Current.IsOffscreen&&Kind(e)=="Text").ToList();
        return notes.Count==1;
    }
    static object ConfirmStop(AutomationElement doc,AutomationElement target,AutomationElement card,string printer,string machine) {
        for(int i=0;i<25;i++) {
            System.Threading.Thread.Sleep(140);
            if(!IsStopPrompt(doc))continue;
            var yes=Css(doc,"wb2-danger-btn-sm").Where(e=>Kind(e)=="Button"&&e.Current.Name.Trim()=="确定").ToList();
            var no=Css(doc,"wb2-ghost-btn").Where(e=>Kind(e)=="Button"&&e.Current.Name.Trim()=="取消").ToList();
            if(yes.Count!=1||no.Count!=1)continue;
            if(!ValidPanel(doc,target,printer,machine)||!ActiveTitle(card)||!IsStopPrompt(doc))
                return Fail("stop_identity_changed");
            try{
                if(!Invoke(yes[0]))return Fail("stop_unavailable");
            }catch(Exception){
                return new {ok=false,phase="confirmation_unknown",task_matches=true};
            }
            return new {ok=true,phase="stop_confirmed",task_matches=true,invoked=true};
        }
        return new {ok=false,phase="stop_pending",reason="prompt_not_recognized",task_matches=true,invoked=false};
    }
    static object ControlTask(AutomationElement doc,string op) {
        var devices=doc.FindAll(TreeScope.Descendants,new OrCondition(
            new PropertyCondition(AutomationElement.ClassNameProperty,"printer-item"),
            new PropertyCondition(AutomationElement.ClassNameProperty,"printer-item selected")))
            .Cast<AutomationElement>().Where(el=>Kind(el)=="Group").ToList();
        string printer=Param("printer");
        if(String.IsNullOrWhiteSpace(printer))return Fail("no_printer");
        var targets=devices.Where(item=>OfType(item,ControlType.Text).Select(e=>e.Current.Name.Trim()).FirstOrDefault()==printer).ToList();
        if(targets.Count!=1)return Fail("target_not_unique");
        var target=targets[0];
        var labels=OfType(target,ControlType.Text).Select(e=>e.Current.Name.Trim()).ToArray();
        if(labels.Length<3||labels[0]!=printer||!labels[1].StartsWith("Anycubic ",StringComparison.Ordinal))return Fail("missing_identity");
        if(Param("machine")!=""&&labels[1]!=Param("machine"))return Fail("wrong_machine");
        bool active=target.Current.ClassName=="printer-item selected";
        if(!active&&op=="workbench_choose"){
            if(!Invoke(target))return Fail("cannot_select");
            System.Threading.Thread.Sleep(1600);
            return new {ok=true,phase="selecting"};
        }
        if(!active)return Fail("not_selected");
        var machine=labels[1];
        if(!ValidPanel(doc,target,printer,machine))return Fail("device_transition");
        var cards=Css(doc,"module-body module-body--detail-hot");
        if(cards.Count==0)cards=Css(doc,"module-body").Where(c=>Css(c,"action-btn stop-btn").Count==1||Css(c,"action-btn stop-btn disabled").Count==1).ToList();
        var card=cards.Count==1?cards[0]:null;
        var titleOk=card!=null&&ActiveTitle(card);
        var buttons=card==null?new List<AutomationElement>():Css(card,"action-btn stop-btn");
        bool supported=buttons.Count==1&&Visible(buttons[0])&&Has(buttons[0],InvokePattern.Pattern)&&
              (buttons[0].Current.Name.Trim()=="结束"||Labels(buttons[0]).Contains("结束"));
        bool empty=OfType(doc,ControlType.Button).Any(el=>el.Current.ClassName.Contains("empty-start-btn")&&el.Current.Name=="开始打印"&&!el.Current.IsOffscreen);
        bool free=new[]{"Free","Idle","空闲","闲置","空闲中"}.Contains(labels[2]);
        bool stopped=card!=null&&Labels(card).Any(s=>new[]{"已取消","打印已取消","已停止","停止成功","打印中断","打印已停止","打印取消","打印已中断"}.Contains(s));
        bool prompt=IsStopPrompt(doc);
        if(op=="workbench_stop"||op=="workbench_confirm"){
            if(Param("ack")!="stop-only-this-task"||Param("machine")!=machine||!titleOk)
                return new {ok=false,reason="unmatched_job",phase="not_submitted",status=labels[2],task_matches=false,
                            idle=free&&empty,printing=card!=null,cancel_supported=supported};
            if(prompt&&op=="workbench_confirm")return ConfirmStop(doc,target,card,printer,machine);
            if(prompt||op!="workbench_stop"||!supported)return new {ok=false,reason=prompt?"stop_pending":"stop_not_enabled",task_matches=true};
            if(!ValidPanel(doc,target,printer,machine)||!ActiveTitle(card)||buttons[0].Current.ClassName!="action-btn stop-btn")
                return Fail("task_changed");
            if(!Invoke(buttons[0]))return Fail("stop_not_available");
            return ConfirmStop(doc,target,card,printer,machine);
        }
        var modes=OfType(doc,ControlType.TabItem).Where(e=>!e.Current.IsOffscreen&&e.Current.ClassName=="tab-item active").Select(e=>e.Current.Name.Trim()).ToList();
        var slots=Css(doc,"slot-item").Select(el=>Labels(el)).Where(a=>a.Length>0&&Regex.IsMatch(a[0],@"^[a-zA-Z0-9 _./+\-]{1,30}$")).Select(a=>a[0]).ToArray();
        var temperatures=Css(doc,"control-item").Select(e=>Labels(e)).Where(a=>a.Length>1&&(a[0]=="喷嘴"||a[0]=="热床"))
            .Select(a=>new{item=a[0],values=a.Skip(1).Where(s=>Regex.IsMatch(s,@"^/?\s*\d{1,3}\s*(?:℃|°C)$")).ToArray()}).ToArray();
        return new {ok=true,phase="workbench",status=labels[2],count=devices.Count(),matched=active,
            idle=free&&empty&&card==null,printing=card!=null,task_matches=titleOk,cancel_supported=supported,
            stop_prompt=prompt,stopped=stopped,external=modes.Contains("料架"),materials=slots,temperatures=temperatures};
    }
}

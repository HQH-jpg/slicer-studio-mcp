using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
internal static partial class Studio {
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",SetLastError=true)]
    static extern IntPtr QueryCheck(IntPtr hwnd,uint msg,IntPtr wp,IntPtr lp,uint flags,uint ms,out UIntPtr value);
    internal const string BendLine="PETG-CF在AMS-A中需谨慎使用，因为容易断在工具头上方的弯折铁氟龙料管里。";
    static bool Unchecked(Node box){
        UIntPtr check;
        return box!=null&&box.enabled&&box.Same()&&IsWindowEnabled(box.h)&&
            QueryCheck(box.h,0x00F0,IntPtr.Zero,IntPtr.Zero,2,500,out check)!=IntPtr.Zero&&check==UIntPtr.Zero;
    }
    internal static bool ExactBend(string title,string[] lines) {
        return title=="打印前检查"&&lines.Length==1&&lines[0].Replace("\r","").Replace("\n","")==BendLine;
    }
    static Node BendButton(Node root,Node dialog,string expected,string action,out IntPtr prompt) {
        prompt=IntPtr.Zero;
        var tops=Windows(IntPtr.Zero);
        if(!background||dialog==null||dialog.h.ToString()!=expected||IsWindowEnabled(root.h)||
           IsWindowEnabled(dialog.h)||Root(tops)==null||!root.Same()||!dialog.Same()||Val("printer")==""||
           Val("task")!=stem+".gcode")return null;
        var outer=Windows(dialog.h);
        var sel=Selector(outer);
        if(sel==null||sel.name!=Val("printer")||Named(outer,Val("task"),"Static")==null)return null;
        var modal=One(tops.Where(x=>x.parent==dialog.h));
        if(modal==null||modal.cls!="#32770"||!modal.enabled||!modal.Same()||tops.Any(x=>x.parent==modal.h))return null;
        var nodes=Windows(modal.h);
        var msg=nodes.Where(x=>x.cls=="Static"&&x.name!="").Select(x=>x.name).ToArray();
        if(!ExactBend(modal.name,msg))return null;
        var cancel=Named(nodes,"返回修改","wxWindow");
        var proceed=Named(nodes,"继续打印","wxWindow");
        var toggle=Named(nodes,"不再显示","Button");
        if(!Unchecked(toggle)||cancel==null||proceed==null||!proceed.enabled||!cancel.enabled||
           !cancel.Same()||!proceed.Same()||!IsWindowEnabled(cancel.h)||!IsWindowEnabled(proceed.h))return null;
        foreach(var n in nodes){
            if(n==cancel||n==proceed||n==toggle||n.cls=="Static")continue;
            if((n.cls!="wxWindowNR"&&n.cls!="wxWindow")||(n.name!=""&&n.name!="panel"))return null;
        }
        prompt=modal.h;
        return action=="继续打印"?proceed:null;
    }
    // This is reachable only synchronously from Submit, not via receipt/status.
    static bool ContinueBend(Node root,Review view) {
        if(!background||Val("ack_bend")!="same-single-notice"||Val("machine")!="Bambu Lab H2D"||
           Val("ack")!="confirmed-single-plate"||Val("printer")!=view.printer||Val("task")!=view.task||
           Val("stamp")!=view.stamp||Val("stop_test")=="yes"||view.warnings.Count!=1||
           view.warnings[0]!=BendLine||view.cards.Count!=1||!view.enabled)return false;
        var card=view.cards[0];
        if(card.warning||card.color_mismatch||card.material!="PETG-CF"||!(card.side=="right"||card.side=="left")||
           !new[]{"A1","A2","A3","A4"}.Contains(card.mapping))return false;
        IntPtr firstId,nextId;
        string expected=view.dialog.h.ToString();
        var first=BendButton(root,view.dialog,expected,"继续打印",out firstId);
        if(first==null)return false;
        Thread.Sleep(120);
        var next=BendButton(root,view.dialog,expected,"继续打印",out nextId);
        return next!=null&&nextId==firstId&&first.h==next.h&&first.Same()&&
            Own(nextId)&&IsWindowEnabled(nextId)&&view.action.Same()&&view.printerBox.Same()&&Click(next);
    }
}

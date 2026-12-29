// Typed actions only. No global pointer, keyboard simulation, or clipboard access.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Reflection;

[assembly:AssemblyTitle("Bambu Studio MCP · Desktop adapter")]
[assembly:AssemblyVersion("1.0.3.0")]
[assembly:AssemblyFileVersion("1.0.3.0")]

internal static partial class Studio {
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint thread);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr h,int key,StringBuilder b,int size,out int n);
    delegate bool Callback(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(Callback f, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h,Callback f,IntPtr l);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int id);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder text,int len);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder text,int len);
    [StructLayout(LayoutKind.Sequential)] struct Box {public int l,t,r,b;}
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Box rect);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,uint msg,IntPtr wp,IntPtr lp);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Box rect);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h,IntPtr dest,uint flags);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    static JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength=2097152 };
    static Dictionary<string,string> request;
    static int pid;
    static string stem;
    static bool background;
    static string Val(string k) { string v;return request.TryGetValue(k,out v)?v:""; }
    static int Num(string k) { int v;return int.TryParse(Val(k),out v)?v:0; }
    static string Title(IntPtr h) {
        var b=new StringBuilder(360);GetWindowText(h,b,b.Capacity);return b.ToString().Trim();
    }
    static string ClassName(IntPtr h) {
        var b=new StringBuilder(100);GetClassName(h,b,b.Capacity);return b.ToString();
    }
    static bool Own(IntPtr h) {
        int id;return h!=IntPtr.Zero && GetWindowThreadProcessId(h,out id)!=0 && id==pid && IsWindowVisible(h);
    }
    internal sealed class Node {
        internal IntPtr h,parent;
        internal string cls,name;
        internal Rectangle rect;
        internal bool enabled;
        internal int Width {get{return rect.Width;}}
        internal int Height {get{return rect.Height;}}
        internal Node(IntPtr handle) {
            h=handle;parent=GetParent(h);cls=ClassName(h);
            name=cls=="Edit"?"":Title(h);enabled=IsWindowEnabled(h);
            Box b;if(GetWindowRect(h,out b))rect=Rectangle.FromLTRB(b.l,b.t,b.r,b.b);
        }
        internal bool Same() {
            return Own(h)&&GetParent(h)==parent&&ClassName(h)==cls&&Title(h)==name;
        }
    }
    static List<Node> Windows(IntPtr root) {
        var nodes=new List<Node>();
        Callback collect=delegate(IntPtr h,IntPtr l) {
            if(Own(h))nodes.Add(new Node(h));
            return nodes.Count<1800;
        };
        if(root==IntPtr.Zero) EnumWindows(collect,IntPtr.Zero);
        else if(Own(root))EnumChildWindows(root,collect,IntPtr.Zero);
        if(nodes.Count>=1800)throw new InvalidOperationException();
        return nodes;
    }
    static Node One(IEnumerable<Node> nodes) {
        var matches=nodes.Take(2).ToArray();return matches.Length==1?matches[0]:null;
    }
    static Node Named(List<Node> list,string name,string cls) {
        return One(list.Where(x=>x.name==name&&x.cls==cls));
    }
    static bool IsChildOf(Node x,IntPtr ancestor) {
        IntPtr p=x.parent;
        for(int i=0;i<12 && p!=IntPtr.Zero;i++) {
            if(p==ancestor)return true;p=GetParent(p);
        }
        return false;
    }
    static bool Click(Node control,int y=-1) {
        if(control==null||!control.enabled||!control.Same()||!IsWindowEnabled(control.h))return false;
        Box b;if(!GetClientRect(control.h,out b)||b.r<8||b.b<8||b.r>2600||b.b>4000)return false;
        if(y<0)y=b.b/2;
        if(y<3||y>=b.b-2)return false;
        var xy=new IntPtr((b.r/2)|(y<<16));
        return PostMessage(control.h,0x201,new IntPtr(1),xy)&&PostMessage(control.h,0x202,IntPtr.Zero,xy);
    }
    static Node Root(List<Node> tops) {
        return Named(tops,stem+".gcode - BambuStudio","wxWindowNR");
    }
    static Node Dialog(List<Node> tops,Node root) {
        return One(tops.Where(x=>x.parent==root.h&&x.name=="发送打印任务"&&x.cls=="#32770"));
    }
    static Node Popup(List<Node> tops,Node dialog) {
        return One(tops.Where(x=>x.parent==dialog.h&&x.name=="panel"&&x.cls=="wxWindowNR"));
    }
    static object Fail(string code) {return new {ok=false,reason=code};}
    static object Unchanged() {return new {ok=false,reason="precondition_changed",invoked=false};}

    static object Release(Node root,Node dialog) {
        if(!background || Val("scope")!="release-own-preview"||!root.Same())return Fail("not_background");
        if(dialog!=null) {
            if(!dialog.enabled||Named(Windows(dialog.h),stem+".gcode","Static")==null||!dialog.Same())return Fail("unmatched_job");
            PostMessage(dialog.h,16,IntPtr.Zero,IntPtr.Zero);
            for(int i=0;i<25&&Own(dialog.h);i++)Thread.Sleep(90);
        }
        if(!root.Same()||!IsWindowEnabled(root.h))return Fail("modal_open");
        if(!PostMessage(root.h,16,IntPtr.Zero,IntPtr.Zero))return Fail("close_failed");
        for(int i=0;i<70;i++) {
            if(!Own(root.h))return new {ok=true,phase="closed"};
            Thread.Sleep(100);
        }
        return Fail("close_pending");
    }
    static object Run() {
        pid=Num("pid");stem=Val("stem");background=Val("background")=="yes";
        if(!Regex.IsMatch(stem,@"\ABS[0-9A-F]{12}\z")||pid<=0)return Fail("invalid_identity");
        var name=new StringBuilder(400);int n;
        if(!GetUserObjectInformation(GetThreadDesktop(GetCurrentThreadId()),2,name,800,out n))return Fail("no_desktop");
        if(background ? name.ToString()!="BambuStudioMCP_"+stem : !name.ToString().Equals("Default",StringComparison.OrdinalIgnoreCase))
            return Fail("not_background");
        try {
            using(var p=Process.GetProcessById(pid)) {
                if(p.HasExited)return Fail("not_running");
                var file=p.MainModule.FileName;
                if(!file.Equals(Val("exe"),StringComparison.OrdinalIgnoreCase)||!Path.GetFileName(file).Equals("bambu-studio.exe",StringComparison.OrdinalIgnoreCase))
                    return Fail("different_app");
            }
        } catch(ArgumentException){return Fail("not_running");}
        string op=Val("op");
        var tops=Windows(IntPtr.Zero);
        Node root=Root(tops);
        if(root==null)return Fail("waiting_for_preview");
        Node dialog=Dialog(tops,root);
        if(op=="close_preview")return Release(root,dialog);
        if(op=="receipt")return Receipt(root,Val("dialog"),false);
        if(op=="followup_image")return Followup(root,dialog,tops,true);
        if(op.StartsWith("workbench_",StringComparison.Ordinal))
            return Monitor(root,tops,op);
        if(dialog==null){
            if(op=="send")return Unchanged();
            if(op!="observe"&&op!="open_review")return Fail("no_review");
            var nodes=Windows(root.h);
            Node action=Named(nodes,"打印单盘","wxWindowNR"),slice=Named(nodes,"切片单盘","wxWindowNR");
            bool enabled=root.enabled&&action!=null&&action.enabled&&slice!=null&&!slice.enabled&&action.Width<=380&&action.Height<=150;
            if(op=="open_review"){
                if(!enabled||!root.Same()||!IsWindowEnabled(root.h)||!Click(action))return Fail("review_unavailable");
                return new {ok=true,phase="opening"};
            }
            return new {ok=true,phase="preview",enabled=enabled};
        }
        if(!dialog.enabled||root.enabled||!root.Same()||!dialog.Same())
            return op=="send"?Unchanged():Fail("modal_open");
        return ReviewAction(root,dialog,op);
    }
    public static void Main(){
        SetProcessDPIAware();Console.OutputEncoding=new UTF8Encoding(false);
        Console.InputEncoding=new UTF8Encoding(false);
        try {
            string data=Console.In.ReadToEnd();
            if(data.Length>16000)throw new InvalidDataException();
            request=Json.Deserialize<Dictionary<string,string>>(data);
            Console.WriteLine(Json.Serialize(Run()));
        } catch(Exception){Console.WriteLine(Json.Serialize(Fail("unavailable")));}
    }
}

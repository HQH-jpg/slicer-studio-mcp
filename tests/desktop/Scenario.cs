// Build only in the test target. All native control messages stay inside this
// process, on a disposable desktop containing only synthetic controls.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Threading;
using System.Runtime.InteropServices;
using System.Collections.Generic;
using System.Text;
using System.Windows.Forms;
using System.Linq;

internal static partial class Studio {
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool SetWindowText(IntPtr h,string text);
    [DllImport("user32.dll")] static extern bool EnableWindow(IntPtr h,bool enable);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int cmd);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateWindowEx(int styleEx,string cls,string caption,int style,int x,int y,int w,int h,IntPtr parent,IntPtr menu,IntPtr module,IntPtr param);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr DefWindowProc(IntPtr h,uint msg,IntPtr w,IntPtr l);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern ushort RegisterClass(ref ClassInfo c);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr GetModuleHandle(string name);
    delegate IntPtr Handler(IntPtr h,uint msg,IntPtr w,IntPtr l);
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct ClassInfo {
        internal uint style;
        internal Handler proc;
        internal int clsExtra,wndExtra;
        internal IntPtr instance,icon,cursor,brush;
        internal string menu,cls;
    }
    static readonly Handler HandlerFn=DefWindowProc;
    static string job="BS001122334455",target="测试设备";
    static int sends,stops,confirmations,pauses;
    static int proceeds,backs;
    static IntPtr bendWnd,bendText;
    static IntPtr mainWindow,reviewDlg,oldJob,submitBtn,selected,stopControl,pauseControl,question,reviewMsg,idleText;
    static IntPtr percentNumber,percentUnit,extraNumber;
    static List<PaintControl> controls=new List<PaintControl>();
    static ManualResetEvent started=new ManualResetEvent(false);
    static Exception failure;
    static void Check(bool good,string label) {if(!good)throw new InvalidOperationException(label);}
    static IntPtr Add(IntPtr parent,string title,string cls,int x=0,int y=0,int w=300,int h=28,bool top=false){
        int style=top?unchecked((int)0x90000000):0x50000000;
        var el=CreateWindowEx(0,cls,title,style,x,y,w,h,parent,IntPtr.Zero,GetModuleHandle(null),IntPtr.Zero);
        Check(el!=IntPtr.Zero,"create "+cls);
        return el;
    }
    class PaintControl : NativeWindow {
        [StructLayout(LayoutKind.Sequential)]
        struct PS {public IntPtr hdc;public int erase;public Box box;public int restore,increment;
            [MarshalAs(UnmanagedType.ByValArray, SizeConst=32)] public byte[] data;}
        [DllImport("user32.dll")] static extern IntPtr BeginPaint(IntPtr hwnd,out PS paint);
        [DllImport("user32.dll")] static extern bool EndPaint(IntPtr hwnd,ref PS paint);
        [DllImport("user32.dll")] static extern bool InvalidateRect(IntPtr hwnd,IntPtr r,bool erase);
        Action<Graphics> painter;
        Action action;
        internal PaintControl(IntPtr el,Action<Graphics> p,Action a=null) {
            painter=p;action=a;AssignHandle(el);InvalidateRect(el,IntPtr.Zero,true);
        }
        protected override void WndProc(ref Message m) {
            if(m.Msg==15&&painter!=null){
                PS ps;var dc=BeginPaint(m.HWnd,out ps);
                try {using(var g=Graphics.FromHdc(dc)){g.Clear(Color.White);painter(g);}}
                finally{EndPaint(m.HWnd,ref ps);}
                m.Result=IntPtr.Zero;return;
            }
            if((m.Msg==0x317||m.Msg==0x318)&&painter!=null){
                using(var g=Graphics.FromHdc(m.WParam)){g.Clear(Color.White);painter(g);}
                m.Result=new IntPtr(1);return;
            }
            if(m.Msg==0x201||m.Msg==0x202){
                if(m.Msg==0x202&&action!=null)action();
                m.Result=IntPtr.Zero;return;
            }
            base.WndProc(ref m);
        }
    }
    static void Ask() {
        stops++;question=Add(mainWindow,"取消打印","#32770",30,30,450,230,true);
        Add(question,"您确定要停止打印吗？","Static",15,15);
        Add(question,"否","wxWindow",40,115,90,36);
        var ok=Add(question,"是","wxWindow",170,115,90,36);
        controls.Add(new PaintControl(ok,null,delegate{
            confirmations++;ShowWindow(question,0);
            SetWindowText(oldJob,"N/A");SetWindowText(idleText,"N/A");
            EnableWindow(pauseControl,false);EnableWindow(stopControl,false);
        }));
    }
    static void Layout() {
        foreach(string key in new[]{"wxWindow","wxWindowNR"}){
            var c=new ClassInfo{instance=GetModuleHandle(null),proc=HandlerFn,cls=key};
            Check(RegisterClass(ref c)!=0,"register fixture");
        }
        mainWindow=Add(IntPtr.Zero,stem+".gcode - BambuStudio","wxWindowNR",100,100,900,720,true);
        var sidebar=Add(mainWindow,"control","wxWindowNR",0,0,264,160);
        var header=Add(sidebar,"panel","wxWindowNR",0,0,264,63);
        controls.Add(new PaintControl(header,delegate(Graphics g){
            using(var font=new Font("Microsoft YaHei UI",18,FontStyle.Regular,GraphicsUnit.Pixel))g.DrawString(target,font,Brushes.Black,80,20);
            g.FillRectangle(Brushes.Green,222,26,10,6);
        }));
        Add(sidebar,"设备状态","wxWindow",0,65);
        Add(mainWindow,"校准","wxWindow",300,82,70,28);
        var panel=Add(mainWindow,"panel","wxWindowNR",20,200,650,260);
        var title=Add(panel,"panel","wxWindowNR",0,0,540,40);
        Add(title,"打印进度","Static",0,0);
        var row=Add(panel,"panel","wxWindowNR",0,58,600,35);
        oldJob=Add(row,"another.gcode","Static");
        var buttons=Add(panel,"panel","wxWindowNR",0,110,550,58);
        pauseControl=Add(buttons,"","Button",225,8,20,29);
        stopControl=Add(buttons,"","Button",280,8,20,29);
        idleText=Add(buttons,"打印中","Static",0,3,140,28);
        percentNumber=Add(buttons,"100","Static",146,3,39,28);
        percentUnit=Add(buttons,"%","Static",185,8,18,21);
        extraNumber=Add(buttons,"","Static",315,8,32,21);
        controls.Add(new PaintControl(pauseControl,null,delegate{pauses++;}));
        controls.Add(new PaintControl(stopControl,delegate(Graphics g){g.FillRectangle(Brushes.Red,2,6,16,16);},Ask));
        reviewDlg=Add(mainWindow,"发送打印任务","#32770",120,100,670,480,true);
        Add(reviewDlg,stem+".gcode","Static",45,35);
        Add(reviewDlg,"打印机","Static",0,64,80,24);
        var selectorParent=Add(reviewDlg,"panel","wxWindowNR",30,90,360,72);
        selected=Add(selectorParent,target,"wxWindow",0,0,320,60);
        submitBtn=Add(reviewDlg,"发送","wxWindow",200,330,100,44);
        reviewMsg=Add(reviewDlg,"等待发送","Static",15,220,420,30);
        controls.Add(new PaintControl(submitBtn,null,delegate{sends++;SetWindowText(reviewMsg,"发送成功");}));
        bendWnd=Add(reviewDlg,"打印前检查","#32770",30,30,520,300,true);
        bendText=Add(bendWnd,BendLine.Replace("料管","料\n管"),"Static",0,10,465,80);
        Add(bendWnd,"不再显示","Button",10,120,120,35);
        var go=Add(bendWnd,"继续打印","wxWindow",150,120,110,35);
        var back=Add(bendWnd,"返回修改","wxWindow",280,120,110,35);
        controls.Add(new PaintControl(go,null,delegate{proceeds++;ShowWindow(bendWnd,0);EnableWindow(reviewDlg,true);}));
        controls.Add(new PaintControl(back,null,delegate{backs++;}));
        ShowWindow(bendWnd,0);
    }
    internal static int Scenario(){
        SetProcessDPIAware();
        pid=Process.GetCurrentProcess().Id;
        background=true;stem="BS1234567890AB";
        var name=new StringBuilder(400);int n;
        Check(GetUserObjectInformation(GetThreadDesktop(GetCurrentThreadId()),2,name,800,out n)&&name.ToString().StartsWith("BambuStudioMCP_Sandbox_"),"run via verify_desktop.py");
        var thread=new Thread(delegate(){
            try{Layout();started.Set();Application.Run();}
            catch(Exception e){failure=e;started.Set();}
        });
        thread.SetApartmentState(ApartmentState.STA);thread.IsBackground=true;thread.Start();
        Check(started.WaitOne(6000),"start");
        if(failure!=null)throw failure;
        Thread.Sleep(650);
        var root=new Node(mainWindow);
        var review=new Review{dialog=new Node(reviewDlg),printerBox=new Node(selected),action=new Node(submitBtn),
            model="Bambu Lab H2D 0.4/0.4mm",task=stem+".gcode",printer=target,enabled=true,stamp="review"};
        review.cards.Add(new Card{warning=false,material="PLA",mapping="A2",side="right"});
        request=new Dictionary<string,string>{{"ack","confirmed-single-plate"},{"task",review.task},{"printer",target},{"stamp","stale"}};
        string stale=Json.Serialize(Submit(root,review));
        Check(stale.Contains("precondition_changed")&&sends==0,"reject stale stamp");
        request["stamp"]="review";
        string submitted=Json.Serialize(Submit(root,review));
        Check(submitted.Contains("official_success")&&sends==1,"simulated submit and success "+submitted);
        Console.WriteLine("Synthetic submit and receipt OK");
        ShowWindow(bendWnd,8);
        EnableWindow(mainWindow,false);
        EnableWindow(reviewDlg,false);
        root=new Node(mainWindow);
        request["machine"]="Bambu Lab H2D";
        request["dialog"]=reviewDlg.ToString();
        review.cards[0].material="PETG-CF";
        review.warnings.Add(BendLine);
        string peek=Json.Serialize(Receipt(root,reviewDlg.ToString(),false));
        Check(peek.Contains("operator_needed")&&peek.Contains("继续打印")&&peek.Contains("打印前检查"),"prompt read "+peek);
        Check(!ContinueBend(root,review),"no scoped permission");
        request["ack_bend"]="same-single-notice";
        SetWindowText(bendText,BendLine+"请退料。");
        Check(!ContinueBend(root,review)&&proceeds==0,"different notice blocked");
        SetWindowText(bendText,BendLine.Replace("料管","料\n管"));
        request["printer"]="another";
        Check(!ContinueBend(root,review)&&proceeds==0,"wrong device");
        request["printer"]=target;
        Check(ContinueBend(root,review),"bound authorized notice");
        Thread.Sleep(240);
        Check(!ContinueBend(root,review)&&proceeds==1&&sends==1&&backs==0,"exactly once");
        EnableWindow(mainWindow,true);
        root=new Node(mainWindow);
        Console.WriteLine("Scoped modal read, deny and single continuation OK");
        ShowWindow(reviewDlg,0);
        request=new Dictionary<string,string>{{"job_stem",job},{"task",job+".gcode"},{"machine","Bambu Lab H2D"},{"printer",target},{"ack","stop-only-this-task"}};
        Func<string,string> monitor=op=>Json.Serialize(Monitor(root,Windows(IntPtr.Zero),op));
        string first=monitor("workbench_read");
        Check(first.Contains("\"printing\":true")&&first.Contains("\"task_matches\":false"),"detect foreign task "+first);
        Check(monitor("workbench_stop").Contains("unmatched_job")&&stops==0,"protect foreign task");
        SetWindowText(oldJob,job+".gcode");
        var prepared=monitor("workbench_stop");
        Check(prepared.Contains("stop_dialog"),"request stop "+prepared);
        Thread.Sleep(250);
        Check(stops==1&&pauses==0,"only stop");
        SetWindowText(oldJob,"other.gcode");
        Check(monitor("workbench_confirm").Contains("unmatched_job")&&confirmations==0,"changed job guard");
        SetWindowText(oldJob,job+".gcode");
        var stopped=monitor("workbench_confirm");
        Check(stopped.Contains("stop_confirmed"),"confirm stop "+stopped);
        Thread.Sleep(230);
        Check(confirmations==1&&pauses==0,"confirmed once");
        for(int i=0;i<2;i++){string s=monitor("workbench_read");Check(s.Contains("\"idle\":true"),"idle "+s);}
        SetWindowText(oldJob,"previous.gcode");
        SetWindowText(idleText,"正在打印");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"100 percent is not enough");
        SetWindowText(idleText,"完成");
        Check(monitor("workbench_read").Contains("\"idle\":true"),"prior completed job and two inactive controls");
        SetWindowText(percentNumber,"99");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"99 percent still busy");
        SetWindowText(percentNumber,"100");
        SetWindowText(percentUnit,"");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"missing percent unit");
        SetWindowText(percentUnit,"%");
        SetWindowText(extraNumber,"100");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"ambiguous 100");
        SetWindowText(extraNumber,"");
        EnableWindow(pauseControl,true);
        Check(monitor("workbench_read").Contains("\"idle\":false"),"pause enabled");
        EnableWindow(pauseControl,false);
        SetWindowText(oldJob,job+".gcode");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"cannot reuse this job or verify cancellation via completion");
        SetWindowText(oldJob,"previous.gcode");
        SetWindowText(idleText,"耗材用尽");
        Check(monitor("workbench_read").Contains("\"idle\":false"),"warning is not completion");
        Console.WriteLine("Synthetic device guard, dialog confirmation and idle/finished readings OK");
        return 0;
    }
}
internal class ScenarioTest {
    public static int Main(){
        try{return Studio.Scenario();}
        catch(Exception ex){Console.Error.WriteLine(ex.Message);return 1;}
    }
}

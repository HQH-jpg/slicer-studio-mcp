using System;
using System.Text;
using System.Drawing;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;

internal static partial class Studio {
    static string Hash(byte[] bytes) {
        using(var hash=SHA256.Create()){return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-","");}
    }
    internal sealed class Card {
        public string side,material,mapping;
        public bool warning,color_mismatch;
    }
    sealed class Review {
        internal string printer,task,model,bed,stamp;
        internal bool enabled;
        internal Node printerBox,action,dialog;
        internal List<Node> boxes=new List<Node>();
        internal List<Card> cards=new List<Card>();
        internal Dictionary<string,string> options=new Dictionary<string,string>();
        internal List<string> warnings=new List<string>();
        internal object Output(){
            return new{ok=true,phase="dialog",dialog=dialog.h.ToString(),task=task,printer=printer,model_label=model,
                enabled=enabled,bed=bed,stamp=stamp,options=options,cards=cards,warnings=warnings};
        }
    }
    static string[] settings={"延时摄影","自动热床调平","动态流量校准","喷嘴偏移校准","打印前调平","流量校准","热床调平","振动补偿","打印前校准"};
    static string[] labels={"打印机","耗材丝","左喷嘴","右喷嘴","打印板","打印选项","打印设置","选项","AMS","外置料架","使用AMS","启用AMS"};
    // A tool-changing printer has a third row below the spool. Only accept
    // that layout under one unambiguous nozzle heading. Do not infer Ext.
    internal static bool MaterialShape(int width,int height,bool hasSide) {
        if(width<40||width>210||height<30)return false;
        return width>=height*1.16&&width<=height*1.38||
               (hasSide&&width>=height*.74&&width<=height*.82);
    }
    // The old single pixel at 17% overlapped white lettering in PETG-CF.
    // Use channel medians across the swatch, away from the green outline.
    static Color Swatch(Bitmap b,double left,double top,double right,double bottom){
        int[] r=new int[256],g=new int[256],blue=new int[256];int n=0;
        for(int y=(int)(top*b.Height);y<bottom*b.Height;y++)
            for(int x=(int)(left*b.Width);x<right*b.Width;x++){
                Color c=b.GetPixel(x,y);r[c.R]++;g[c.G]++;blue[c.B]++;n++;
            }
        Func<int[],int> median=hist=>{
            int count=0;
            for(int i=0;i<256;i++){count+=hist[i];if(count>n/2)return i;}
            return 0;
        };
        return Color.FromArgb(median(r),median(g),median(blue));
    }
    internal static Card CardFrom(Bitmap b,string side) {
        if(!MaterialShape(b.Width,b.Height,side=="left"||side=="right"))
            return new Card{side=side,material="",mapping="",warning=true};
        bool tall=b.Height>b.Width;
        var material=Material(tall?Label(b,.028,.19):Label(b,.03,.36));
        var slot=tall?Label(b,.31,.19,.43,.29):Label(b,.51,.32,.44,.265);
        if(!ValidSlot(slot))slot=tall?Label(b,.303,.192,.432,.296):Label(b,.51,.32,.385,.342);
        int alarm=0;
        for(int y=(int)(b.Height*(tall?.29:.47));y<b.Height*(tall?.59:.90);y++)
            for(int x=(int)(b.Width*.20);x<b.Width*.54;x++){
                var c=b.GetPixel(x,y);
                if(c.R>197&&c.G<80&&c.B<75)alarm++;
            }
        // Text, not the card hue, identifies a mapping. Solid spools may themselves be red.
        bool invalid=!ValidSlot(slot)||String.IsNullOrEmpty(material);
        bool danger=invalid&&alarm>b.Width*.15;
        bool mismatch=false;
        // Compare visible swatches away from lettering. Neutral backgrounds are not guesses of material type.
        if(!invalid) {
            Color top=Swatch(b,.08,tall?.05:.08,.92,tall?.22:.35);
            Color bottom=Swatch(b,.21,tall?.37:.61,.30,tall?.46:.75);
            mismatch=Math.Abs(top.R-bottom.R)+Math.Abs(top.G-bottom.G)+Math.Abs(top.B-bottom.B)>80;
        }
        return new Card{material=material,side=side,mapping=invalid?"":slot,warning=invalid||danger,color_mismatch=mismatch};
    }
    static Node Selector(List<Node> nodes) {
        var label=Named(nodes,"打印机","Static");
        if(label==null)return null;
        return One(nodes.Where(x=>x.cls=="wxWindow"&&x.Width>=190&&x.Height>=35&&x.Height<205&&
            GetParent(x.parent)==label.parent&&x.Width>3.4*x.Height&&x.Width<8.5*x.Height));
    }
    static List<Node> MaterialBoxes(List<Node> nodes) {
        var material=Named(nodes,"耗材丝","Static");
        if(material==null)return new List<Node>();
        var sides=nodes.Where(x=>x.cls=="Static"&&(x.name=="左喷嘴"||x.name=="右喷嘴")).ToArray();
        return nodes.Where(x=>x.name=="panel"&&x.cls=="wxWindowNR"&&x.rect.Y>material.rect.Y&&
            (sides.Length==0||One(sides.Where(s=>s.parent==x.parent))!=null)&&
            MaterialShape(x.Width,x.Height,sides.Length!=0)&&!nodes.Any(c=>c.parent==x.h))
            .OrderBy(x=>sides.Any(s=>s.parent==x.parent&&s.name=="右喷嘴")?1:0).ThenBy(x=>x.rect.Y).ThenBy(x=>x.rect.X).ToList();
    }
    static Review Observe(Node dialog,List<Node> nodes) {
        var v=new Review{dialog=dialog,task=stem+".gcode",printerBox=Selector(nodes),
            action=Named(nodes,"发送","wxWindow"),boxes=MaterialBoxes(nodes)};
        if(Named(nodes,v.task,"Static")==null||v.action==null)return null;
        v.printer=v.printerBox==null?"":v.printerBox.name;
        v.enabled=v.action.enabled&&dialog.enabled;
        var assets=new List<string>();v.bed="";v.model="";
        using(var image=Paint(dialog)) {
            if(v.printerBox!=null) {
                using(var b=Part(image,dialog,v.printerBox))v.model=ReadModel(b);
            }
            foreach(var row in nodes.Where(x=>x.cls=="Static"&&x.name!="")) {
                string s=row.name;
                if(s==v.task||labels.Contains(s)||s.StartsWith("对耗材左右分组不满意")||
                  Regex.IsMatch(s,@"^(?:[0-9.]+ *(?:d|h|m|s|g|kg|min|小时|分钟|秒) *)+$"))continue;
                if(settings.Contains(s)){
                    var control=One(nodes.Where(x=>x.parent==row.parent&&x.name=="panel"&&x.Height>13&&x.Width>2.5*x.Height&&x.Width<6.0*x.Height));
                    if(control!=null) {
                        using(var b=Part(image,dialog,control)){
                            v.options[s]=Option(b);
                            assets.Add(Hash(Png(b)));
                        }
                    } else v.options[s]="未识别";
                } else if((s.EndsWith("打印板")||s.EndsWith("打印板材"))&&s.Length<30){
                    v.bed=s;
                } else if(s.Length<=320 && !s.Contains("://") && !s.Contains("@"))v.warnings.Add(s);
                else v.warnings.Add("官方页面还有需要人工检查的提示");
            }
            foreach(var box in v.boxes.Take(16)){
                Node side=One(nodes.Where(x=>x.parent==box.parent&&x.cls=="Static"&&(x.name=="左喷嘴"||x.name=="右喷嘴")));
                using(var b=Part(image,dialog,box)){
                    assets.Add(Hash(Png(b)));
                    v.cards.Add(CardFrom(b,side==null?"single":side.name=="右喷嘴"?"right":"left"));
                }
            }
        }
        if(v.boxes.Count>16)v.warnings.Add("材料卡过多");
        if(v.options.Values.Any(s=>s=="未识别"))v.warnings.Add("部分打印选项未能核实");
        var identity=new object[]{v.dialog.h.ToString(),v.action.h.ToString(),v.task,v.printer,v.model,v.enabled,v.bed,v.warnings,v.cards,v.options,assets};
        v.stamp=Hash(Encoding.UTF8.GetBytes(Json.Serialize(identity)));
        return v;
    }
    internal static string Delivery(string s) {
        if(s=="发送成功"||s=="发送完成"||s.StartsWith("已发送完成，即将自动跳转到设备页面")||
            s.StartsWith("成功发送。即将关闭当前页面")||s.StartsWith("已成功发送。将在"))return "official_success";
        if(s=="发送失败"||s.StartsWith("发送失败。您可以点击")||s=="发送失败，请重试！")return "official_failure";
        if(s=="正在通过云端服务发送打印任务"||s=="正在发送打印配置"||s=="正在发送的任务"||s.StartsWith("正在上传")||s.StartsWith("正在发送打印任务"))return "sending";
        return "unknown";
    }
    static object Receipt(Node root,string expected,bool invoked) {
        var tops=Windows(IntPtr.Zero);
        var dialog=Dialog(tops,root);
        string state="unknown";
        if(dialog!=null&&dialog.h.ToString()==expected){
            if(!dialog.enabled&&tops.Any(x=>x.parent==dialog.h&&x.cls=="#32770")){
                if(!invoked && background)return Followup(root,dialog,tops,false);
                state="operator_needed";
            }
            else {
                var statuses=Windows(dialog.h).Where(x=>x.cls=="Static").Select(x=>Delivery(x.name)).Where(x=>x!="unknown").Distinct().ToArray();
                if(statuses.Length==1)state=statuses[0];
            }
        }
        return new {ok=true,invoked=invoked,receipt=state};
    }
    static object Submit(Node root,Review view){
        if(Val("ack")!="confirmed-single-plate"||Val("task")!=view.task||Val("stamp")!=view.stamp||
            Val("printer")!=view.printer||String.IsNullOrEmpty(view.printer)||!view.enabled||view.model==""||
            view.cards.Count==0||view.cards.Any(c=>c.warning)||!view.dialog.Same()||!IsWindowEnabled(view.dialog.h)||
            Popup(Windows(IntPtr.Zero),view.dialog)!=null||!view.printerBox.Same()||
            Named(Windows(view.dialog.h),view.task,"Static")==null)return Unchanged();
        if(!Click(view.action))return new {ok=false,receipt="unknown"};
        bool continued=false;
        for(int i=0;i<(Val("stop_test")=="yes"?1:36);i++){
            Thread.Sleep(220);
            var receipt=Receipt(root,view.dialog.h.ToString(),true);
            if(!Own(view.dialog.h))return receipt;
            var status=Json.Serialize(receipt);
            if(!continued&&status.Contains("operator_needed")&&ContinueBend(root,view)){
                continued=true;
                Thread.Sleep(360);
                continue;
            }
            if(status.Contains("official_success")||status.Contains("official_failure")||status.Contains("operator_needed"))return receipt;
        }
        return Receipt(root,view.dialog.h.ToString(),true);
    }
    static object ReviewAction(Node root,Node dialog,string op) {
        var nodes=Windows(dialog.h);
        if(Named(nodes,stem+".gcode","Static")==null)return op=="send"?Unchanged():Fail("unmatched_job");
        if(op=="image"&&Val("view")=="dialog"){
            using(var b=Paint(dialog))return ImageResult(b);
        }
        if(op=="expand"||op=="choose"||(op=="image"&&Val("view")=="printers"))
            return Printers(dialog,nodes,op);
        if(op=="slots"||op=="set_slot"||(op=="image"&&Val("view")=="slots"))
            return Slots(dialog,nodes,op);
        if(op!="send"&&op!="observe")return Fail("unsupported");
        if(Popup(Windows(IntPtr.Zero),dialog)!=null)return op=="send"?Unchanged():Fail("menu_open");
        var frame=Observe(dialog,nodes);
        if(frame==null)return op=="send"?Unchanged():Fail("waiting_for_dialog");
        return op=="send"?Submit(root,frame):frame.Output();
    }
}

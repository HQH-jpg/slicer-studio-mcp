// Synthetic controls only. This executable never starts Studio or a desktop session.
using System;
using System.IO;
using System.Drawing;
using System.Linq;
internal class LogicCheck {
    static void Check(bool condition,string what){
        if(!condition){Console.Error.WriteLine("Failed: "+what);throw new Exception(what);}
    }
    static void NozzleCards(){
        Check(Studio.MaterialShape(83,65,false),"classic single");
        Check(Studio.MaterialShape(83,65,true),"classic dual");
        foreach(var size in new[]{new Size(66,85),new Size(83,107),new Size(99,128),new Size(132,170)}){
            Check(Studio.MaterialShape(size.Width,size.Height,true),"nozzle row at common DPI");
            Check(!Studio.MaterialShape(size.Width,size.Height,false),"nozzle row requires unique side");
        }
        Check(!Studio.MaterialShape(83,83,true)&&!Studio.MaterialShape(60,100,true),"other controls");
        using(var b=new Bitmap(83,107))using(var g=Graphics.FromImage(b)){
            g.Clear(Color.White);
            var blank=Studio.CardFrom(b,"left");
            Check(blank.warning && blank.mapping=="","blank tall card cannot imply Ext");
            using(var font=new Font("Microsoft YaHei UI",15,FontStyle.Regular,GraphicsUnit.Pixel)){
                g.FillRectangle(Brushes.Black,3,3,77,23);
                g.DrawString("PA",font,Brushes.White,30,3);
                g.FillRectangle(Brushes.Black,14,33,14,22);
                g.DrawString("L",font,Brushes.Black,51,76);
                Check(Studio.CardFrom(b,"left").warning,"nozzle mark is not a slot");
                g.DrawString("Ext",font,Brushes.Black,34,34);
                var card=Studio.CardFrom(b,"left");
                Check(card.side=="left"&&card.material=="PA"&&card.mapping=="Ext"&&!card.warning&&!card.color_mismatch,"tall PA Ext "+card.material+" / "+card.mapping);
                Check(Studio.CardFrom(b,"single").warning,"do not infer side");
                g.FillRectangle(Brushes.Cyan,14,33,14,22);
                Check(Studio.CardFrom(b,"left").color_mismatch,"sample the spool and not the nozzle");
            }
        }
    }
    static void Main(string[] args) {
        NozzleCards();
        using(var b=new Bitmap(120,35))using(var g=Graphics.FromImage(b)){
            var neutral=Color.FromArgb(238,238,238);
            g.Clear(neutral);
            Check(Studio.Option(b)=="未识别","blank toggle");
            using(var font=new Font("Microsoft YaHei UI",15,FontStyle.Regular,GraphicsUnit.Pixel)){
                g.DrawString("打开",font,Brushes.Gray,10,5);
                g.FillRectangle(Brushes.White,60,3,56,28);
                g.DrawString("关闭",font,Brushes.Gray,68,5);
                Check(Studio.Option(b)=="未识别","no disabled border");
                g.DrawRectangle(Pens.LightGray,60,3,55,27);
                Check(Studio.Option(b)=="关闭","disabled right selected");
                g.FillRectangle(Brushes.White,3,3,55,28);
                g.DrawRectangle(Pens.LightGray,3,3,54,27);
                g.DrawString("打开",font,Brushes.Gray,10,5);
                Check(Studio.Option(b)=="未识别","ambiguous disabled");
            }
        }
        using(var b=new Bitmap(20,29))using(var g=Graphics.FromImage(b)){
            g.Clear(Color.White);
            Check(!Studio.StopShape(b),"blank");
            g.FillRectangle(Brushes.OrangeRed,2,6,5,16);g.FillRectangle(Brushes.OrangeRed,13,6,5,16);
            Check(!Studio.StopShape(b),"pause");
            g.FillRectangle(Brushes.Red,2,6,16,16);
            Check(Studio.StopShape(b),"stop square");
        }
        Check(Studio.ValidSlot("A1")&&Studio.ValidSlot("HT-A")&&!Studio.ValidSlot("Al")&&!Studio.ValidSlot("?"),"slot");
        Check(Studio.IsTask("BSABCDEF012345.gcode","BSABCDEF012345"),"same task");
        Check(!Studio.IsTask("old_BSABCDEF012345.gcode","BSABCDEF012345"),"prefixed task");
        Check(!Studio.IsTask("BSABCDEF012345.gcode.3mf (1)","BSABCDEF012345"),"similar task");
        Check(Studio.Delivery("已发送完成，即将自动跳转到设备页面（2秒）")=="official_success","receipt");
        Check(Studio.Delivery("云服务发送失败。通过局域网发送打印任务，无打印历史记录。")=="unknown","uncertain network fallback");
        Check(Studio.Delivery("发送失败")=="official_failure","failure");
        Check(Studio.Delivery("正在通过云端服务发送打印任务")=="sending","cloud sending is not success");
        Check(Studio.Delivery("正在通过云端服务发送打印任务失败")=="unknown","unknown cloud text");
        Check(!Studio.ExactBend("提示",new[]{Studio.BendLine}),"wrong modal title");
        Check(!Studio.ExactBend("打印前检查",new[]{Studio.BendLine,"请退料。"}),"extra warning");
        Check(Studio.Delivery("发送")=="unknown","send label");
        Check(Studio.Delivery("打印机正在执行其他打印任务")=="unknown","busy");
        if(args.Length==0){Console.WriteLine("Synthetic desktop checks passed");return;}
        // Optional local samples for OCR regression. Do not log device names or job titles.
        string d=args[0];
        using(var b=new Bitmap(Path.Combine(d,"button_pair0.png")))Check(!Studio.StopShape(b),"pause reference");
        using(var b=new Bitmap(Path.Combine(d,"button_pair1.png")))Check(Studio.StopShape(b),"stop reference");
        using(var menu=new Bitmap(Path.Combine(d,"menu01.png")))using(var header=new Bitmap(Path.Combine(d,"device_header0.png"))) {
            var rows=Studio.DeviceRows(menu);var s=Studio.HeaderName(header);
            Console.WriteLine("Rows={0}, headerMatches={1}, unique={2}, lengths={3}",rows.Count,rows.Count(r=>Studio.Compact(r.text)==Studio.Compact(s)),rows.Select(r=>r.text).Distinct().Count(),String.Join(",",rows.Select(r=>r.text.Length)));
        }
        using(var b=new Bitmap(Path.Combine(d,"review-demo01.png"))){
            using(var printer=b.Clone(new Rectangle(295,234,375,75),b.PixelFormat))
                Console.WriteLine("Machine: {0}",Studio.ReadModel(printer));
            using(var card=b.Clone(new Rectangle(47,461,83,65),b.PixelFormat))
                Console.WriteLine("Card: {0} / {1}",Studio.Label(card,.03,.36),Studio.Label(card,.46,.45,.08,.60));
            using(var opt=b.Clone(new Rectangle(690,644,175,35),b.PixelFormat))
                Console.WriteLine("Option: {0}",Studio.Option(opt));
        }
        using(var b=new Bitmap(Path.Combine(d,"internal-right-dialog.png")))
        using(var card=b.Clone(new Rectangle(490,445,83,65),b.PixelFormat)){
            var c=Studio.CardFrom(card,"right");
            Console.WriteLine("Mapped: {0} / {1}, warning={2}, different={3}",c.material,c.mapping,c.warning,c.color_mismatch);
        }
        using(var b=new Bitmap(Path.Combine(d,"internal-right-slots.png"))){
            foreach(var p in new[]{new Point(18,96),new Point(367,103),new Point(435,103),new Point(503,103),new Point(571,103),new Point(367,212),new Point(351,324)}){
                using(var slot=b.Clone(new Rectangle(p.X,p.Y,60,75),b.PixelFormat)){
                    var result=Studio.SlotLabels(slot,p.X==18||p.X==351);
                    Console.WriteLine("Slot: {0} / {1} / {2}",result[0],result[1],Studio.LegibleTile(slot,p.X==18||p.X==351));
                    if(p.X==435)Check(Studio.LegibleTile(slot,false)&&result[0]=="A2"&&result[1]=="PLA","active card");
                    if(p.X==503)Check(!Studio.LegibleTile(slot,false),"greyed card");
                }
            }
        }
    }
}

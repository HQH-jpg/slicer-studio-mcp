using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Controls;
using System.Collections.Generic;
using Map=System.Collections.Generic.Dictionary<string,object>;
internal static class InspectHub {
    static void Must(bool value,string why){if(!value)throw new Exception(why);}
    static void Save(Hub h,string name,int width=1140,int height=748,int scale=1){
        var visual=(FrameworkElement)h.window.Content;
        visual.Measure(new Size(width,height));
        visual.Arrange(new Rect(0,0,width,height));visual.UpdateLayout();
        var b=new RenderTargetBitmap(width*scale,height*scale,96*scale,96*scale,PixelFormats.Pbgra32);
        var back=new DrawingVisual();
        using(var dc=back.RenderOpen())dc.DrawRectangle(h.window.Background,null,new Rect(0,0,width,height));
        b.Render(back);b.Render(visual);
        var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(b));
        using(var f=File.Create("build/"+name+".png"))png.Save(f);
    }
    [STAThread]
    public static int Main(string[] args){
        try {
            var h=new Hub();
            var state=Hub.Parse(File.ReadAllText("film/demo/snapshot.json"));
            Must(Hub.Rows(state,"requests").Length==0,"Do not capture any private requests");
            Must(Hub.Rows(state,"jobs").All(r=>new[]{"cube.stl","Spiral_Pen_Cup.stl"}.Contains(Hub.Title(r))),"Unexpected model in sample");
            h.LoadData(state);
            Save(h,"home");Save(h,"home-film",1140,748,2);
            Save(h,"home-small",944,645);
            h.Show(1);Save(h,"history");
            h.Filter="bambu";h.ShowRows();Save(h,"filtered");
            h.Show(2);Save(h,"requests");
            h.Show(3);Save(h,"docs");Save(h,"docs-film",1140,748,2);
            h.Show(4);Save(h,"settings");
            foreach(string brand in new[]{"anycubic","bambu"}){
                var item=Hub.Rows(state,"jobs").First(j=>Hub.Str(j,"brand")==brand);
                h.Show(1);h.Details(item,File.ReadAllBytes("film/assets/"+brand+"-plate.png"));
                Save(h,"detail-"+brand);
                Save(h,"detail-"+brand+"-film",1140,748,2);
            }
            state["adapters"]=Hub.Rows(state,"adapters").Take(1).ToArray();
            state["jobs"]=new Map[0];state["codex"]="absent";state["tool_count"]=22;
            h.LoadData(state);h.Show(0);Save(h,"single",945,640);
            string folder=Path.Combine("build","ledger-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            string template=Path.Combine(folder,"blank.md"),result=Path.Combine(folder,"项目台账.md");
            File.WriteAllText(template,"模板");
            Hub.CopyLedger(template,result);
            Must(File.ReadAllText(result)=="模板","copied");
            File.WriteAllText(result,"existing");
            try {Hub.CopyLedger(template,result);throw new Exception("Overwrote an existing project");}
            catch(IOException){}
            Must(File.ReadAllText(result)=="existing","protected");
            string prompt=Hub.Prompt("本地文件夹");
            Must(prompt.Contains(Hub.Guide)&&prompt.Contains(Hub.Management)&&prompt.Contains("只读")&&prompt.Contains("slicer_studio"),"prompt");
            Console.WriteLine("Rendered dashboard, single-brand mode, histories, preview, documents, settings. Template overwrite blocked.");
            return 0;
        }catch(Exception e){Console.Error.WriteLine(e);return 1;}
    }
}

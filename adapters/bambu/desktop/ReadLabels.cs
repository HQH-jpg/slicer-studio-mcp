using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Windows.Media.Ocr;
using Windows.Graphics.Imaging;
using Windows.Globalization;

internal static partial class Studio {
    // Only the owned dialog, its menus and small device controls are painted.
    static Bitmap Paint(Node n) {
        if(n==null||!n.Same()||n.Width<5||n.Height<5||n.Width>3200||n.Height>4000||n.Width*n.Height>6000000)
            throw new InvalidOperationException();
        var b=new Bitmap(n.Width,n.Height,PixelFormat.Format32bppRgb);
        try {
            using(var g=Graphics.FromImage(b)){
                var dc=g.GetHdc();
                try {if(!PrintWindow(n.h,dc,2))throw new InvalidOperationException();}
                finally {g.ReleaseHdc(dc);}
            }
            return b;
        } catch {b.Dispose();throw;}
    }
    static Bitmap Part(Bitmap b,Node parent,Node item) {
        var r=item.rect;r.Offset(-parent.rect.X,-parent.rect.Y);
        if(!new Rectangle(0,0,b.Width,b.Height).Contains(r)||r.Width<4||r.Height<4)throw new InvalidOperationException();
        return b.Clone(r,PixelFormat.Format32bppRgb);
    }
    internal static Bitmap Crop(Bitmap b,double x,double y,double width,double height) {
        var rect=Rectangle.FromLTRB((int)(x*b.Width),(int)(y*b.Height),
            Math.Min(b.Width,(int)Math.Round((x+width)*b.Width)),Math.Min(b.Height,(int)Math.Round((y+height)*b.Height)));
        return b.Clone(rect,PixelFormat.Format32bppRgb);
    }
    static byte[] Png(Bitmap b) {
        using(var mem=new MemoryStream()){b.Save(mem,ImageFormat.Png);return mem.ToArray();}
    }
    static object ImageResult(Bitmap b) {
        byte[] data=Png(b);
        if(data.Length>1500000)return Fail("image_size");
        return new {ok=true,png=Convert.ToBase64String(data)};
    }
    internal sealed class Line {
        public string text;
        public int y;
    }
    static Dictionary<string,OcrEngine> engines=new Dictionary<string,OcrEngine>();
    internal static List<Line> ReadLines(Bitmap b,string tag,int scale=3,bool contrast=false) {
        OcrEngine engine;
        if(!engines.TryGetValue(tag,out engine)){
            engine=OcrEngine.TryCreateFromLanguage(new Language(tag));engines.Add(tag,engine);
        }
        var answer=new List<Line>();
        if(engine==null)return answer;
        scale=Math.Min(scale,(int)OcrEngine.MaxImageDimension/Math.Max(b.Width,b.Height));
        if(scale<1)return answer;
        using(var up=new Bitmap(b.Width*scale,b.Height*scale,PixelFormat.Format32bppRgb)){
            if(contrast)Enhance(b);
            using(var g=Graphics.FromImage(up)){
                g.InterpolationMode=InterpolationMode.HighQualityBicubic;
                g.DrawImage(b,new Rectangle(0,0,up.Width,up.Height));
            }
            using(var mem=new MemoryStream()){
                up.Save(mem,ImageFormat.Png);mem.Position=0;
                using(var stream=mem.AsRandomAccessStream()){
                    var decoder=BitmapDecoder.CreateAsync(stream).AsTask().GetAwaiter().GetResult();
                    using(var soft=decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Ignore).AsTask().GetAwaiter().GetResult()){
                        var result=engine.RecognizeAsync(soft).AsTask().GetAwaiter().GetResult();
                        foreach(var line in result.Lines){
                            var words=line.Words.OrderBy(w=>w.BoundingRect.X).ToArray();
                            if(words.Length==0)continue;
                            var text=new StringBuilder();double previous=-1;
                            foreach(var word in words) {
                                var box=word.BoundingRect;
                                if(previous>=0&&box.X-previous>box.Height*0.25)text.Append(' ');
                                text.Append(word.Text);previous=box.X+box.Width;
                            }
                            answer.Add(new Line{text=text.ToString().Trim().Normalize(NormalizationForm.FormKC),y=(int)(words.Average(w=>w.BoundingRect.Y+w.BoundingRect.Height/2.0)/scale)});
                        }
                    }
                }
            }
        }
        return answer.OrderBy(x=>x.y).ToList();
    }
    static int Gray(Color c){return (30*c.R+59*c.G+11*c.B)/100;}
    static void Enhance(Bitmap b) {
        int low=255,high=0;
        for(int y=0;y<b.Height;y++)for(int x=0;x<b.Width;x++) {
            int v=Gray(b.GetPixel(x,y));low=Math.Min(low,v);high=Math.Max(high,v);
        }
        if(high-low<10)return;
        bool invert=Gray(b.GetPixel(1,1))<(low+high)/2;
        for(int y=0;y<b.Height;y++)for(int x=0;x<b.Width;x++){
            int col=(Gray(b.GetPixel(x,y))-low)*255/(high-low);if(invert)col=255-col;
            b.SetPixel(x,y,Color.FromArgb(col,col,col));
        }
    }
    internal static string Compact(string t){return Regex.Replace(t,@"\s","");}
    internal static string ReadModel(Bitmap selector){
        using(var lower=Crop(selector,0.215,0.50,0.785,0.45)){
            foreach(string tag in new[]{"en-US","zh-Hans-CN"}){
                string label=String.Join(" ",ReadLines(lower,tag,4).Select(l=>l.text)).Replace("．",".").Trim();
                if(Regex.IsMatch(Compact(label),@"^BambuLab[A-Za-z0-9]+(?:\d\.\d)(?:/\d\.\d)*mm$",RegexOptions.IgnoreCase))return label;
            }
        }
        return "";
    }
    internal static List<Line> DeviceRows(Bitmap menu) {
        using(var names=Crop(menu,0.19,0,0.80,1)){
            return ReadLines(names,"zh-Hans-CN").Where(l=>l.text.Length>0&&l.text.Length<=180&&l.y>4&&l.y<menu.Height-4).ToList();
        }
    }
    internal static string HeaderName(Bitmap header){
        using(var center=Crop(header,0.25,0.14,0.565,0.72)){
            var lines=ReadLines(center,"zh-Hans-CN",4);
            return lines.Count==1?lines[0].text:"";
        }
    }
    static bool Red(Color c) {return c.R>155 && c.R-c.G>85 && c.R-c.B>80;}
    internal static bool StopShape(Bitmap b) {
        int minx=b.Width,miny=b.Height,maxx=-1,maxy=-1,count=0;
        for(int y=0;y<b.Height;y++)for(int x=0;x<b.Width;x++) {
            var c=b.GetPixel(x,y);
            if(!Red(c)||c.G>90||c.B>100)continue;
            count++;minx=Math.Min(minx,x);miny=Math.Min(miny,y);maxx=Math.Max(maxx,x);maxy=Math.Max(maxy,y);
        }
        int w=maxx-minx+1,h=maxy-miny+1;
        return w>=8&&h>=8&&Math.Abs(w-h)<=2&&w>=b.Width*.55&&h>=b.Height*.36&&
               Math.Abs(minx+maxx-b.Width+1)<=4&&Math.Abs(miny+maxy-b.Height+1)<=5&&count>=w*h*.88;
    }
    // Disabled binary controls retain the white selected segment with
    // grey top/bottom strokes. An empty or ambiguous control stays unknown.
    static string DisabledBinary(Bitmap b){
        if(b.Width<70||b.Height<20||b.Width<3.15*b.Height||b.Width>3.75*b.Height)return "未识别";
        int selected=-1;
        for(int i=0;i<2;i++){
            int x0=i*b.Width/2,x1=(i+1)*b.Width/2;
            int white=0,gray=0,letters=0,upper=0,lower=0,area=(x1-x0)*b.Height;
            for(int y=0;y<b.Height;y++) {
                int edge=0;
                for(int x=x0;x<x1;x++){
                    var c=b.GetPixel(x,y);
                    if(Math.Abs(c.R-c.G)>4||Math.Abs(c.G-c.B)>4)continue;
                    if(c.R>=250)white++;
                    if(c.R>=232&&c.R<=242)gray++;
                    if(c.R>=119&&c.R<=175)letters++;
                    if(c.R>=196&&c.R<=218)edge++;
                }
                if(y<.22*b.Height)upper=Math.Max(upper,edge);
                if(y>.77*b.Height)lower=Math.Max(lower,edge);
            }
            if(letters<area*.005)return "未识别";
            if(white>area*.33&&upper>(x1-x0)*.60&&lower>(x1-x0)*.60){
                if(selected!=-1)return "未识别";
                selected=i;
            } else if(gray<area*.62||white>area*.10)return "未识别";
        }
        return selected==0?"打开":selected==1?"关闭":"未识别";
    }
    internal static string Option(Bitmap b) {
        int n=b.Width/(double)b.Height>4.1?3:2;var scores=new int[n];
        for(int y=0;y<b.Height;y++)for(int x=0;x<b.Width;x++){
            var c=b.GetPixel(x,y);if(c.G-c.R>40&&c.G-c.B>22)scores[x*n/b.Width]++;
        }
        if(n==2&&scores.Max()==0)return DisabledBinary(b);
        int index=Array.IndexOf(scores,scores.Max());
        if(scores[index]<10||scores.Any(v=>v!=scores[index]&&v>scores[index]/3)||scores.Count(s=>s==scores[index])!=1)return "未识别";
        return n==3?new[]{"自动","打开","关闭"}[index]:new[]{"打开","关闭"}[index];
    }
    internal static string Label(Bitmap b,double top,double height,double left=0.05,double width=0.90) {
        using(var body=Crop(b,left,top,width,height)) {
            Enhance(body);
            int first=body.Width,last=-1;
            for(int x=0;x<body.Width;x++)for(int y=1;y<body.Height-1;y++)
                if(Gray(body.GetPixel(x,y))<115){first=Math.Min(first,x);last=Math.Max(last,x);}
            if(last-first<2)return "";
            int w=last-first+1;
            using(var item=body.Clone(new Rectangle(first,0,w,body.Height),body.PixelFormat))
            using(var sheet=new Bitmap(Math.Max(290,(w+12)*5+32),2*(body.Height+16)+20)){
                using(var g=Graphics.FromImage(sheet)){
                    g.Clear(Color.White);
                    for(int j=0;j<5;j++){
                        g.DrawImageUnscaled(item,15+j*(w+2),10);
                        g.DrawImageUnscaled(item,15+j*(w+12),body.Height+26);
                    }
                }
                var lines=ReadLines(sheet,"en-US",3);
                Func<string,string> clean=s=>Compact(s).Replace('—','-').Replace('–','-').Replace('„','.').Replace('…','.');
                var counts=new Dictionary<string,int>();
                foreach(var line in lines){
                    foreach(string chunk in line.text.Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries)){
                        string word=clean(chunk);int votes=1;
                        for(int n=5;n>1;n--){
                            if(word.Length%n!=0||word.Length/n<2)continue;
                            string t=word.Substring(0,word.Length/n);
                            if(String.Concat(Enumerable.Repeat(t,n))==word){word=t;votes=n;break;}
                        }
                        if(word.Length<2||word.Length>20)continue;
                        int total;
                        counts.TryGetValue(word,out total);counts[word]=total+votes;
                    }
                }
                var best=counts.OrderByDescending(k=>k.Value).ToList();
                if(best.Count==0||best[0].Value<2||(best.Count>1&&best[0].Value==best[1].Value))return "";
                return best[0].Key;
            }
        }
    }
    internal static bool ValidSlot(string label) {
        return Regex.IsMatch(label,@"\A(?:[A-Z][1-9][0-9]?|HT-[A-Z]|Ext)\z");
    }
    internal static string Material(string text) {
        if(text.EndsWith("...",StringComparison.Ordinal)||text.Contains("…"))return text;
        return Regex.IsMatch(text,@"\A[A-Za-z0-9?+_\-/.]{1,24}\z")?text:"";
    }
}

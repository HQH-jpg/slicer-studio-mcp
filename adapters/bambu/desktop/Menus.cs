using System;
using System.Collections.Generic;
using System.Linq;
using System.Drawing;
using System.Threading;

internal static partial class Studio {
    static Node OpenMenu(Node dialog,Node trigger) {
        if(trigger==null||!dialog.Same()||!IsWindowEnabled(dialog.h)||Windows(IntPtr.Zero).Any(x=>x.parent==dialog.h)||!Click(trigger))return null;
        for(int i=0;i<24;i++){
            Thread.Sleep(85);
            var popup=Popup(Windows(IntPtr.Zero),dialog);
            if(popup!=null&&popup.enabled&&popup.Width>=100&&popup.Height>=20) {
                Thread.Sleep(180);
                return Popup(Windows(IntPtr.Zero),dialog);
            }
        }
        return null;
    }
    static void CloseMenu(Node dialog,Node selector) {
        // The printer selector toggles its own menu and dismisses a filament menu.
        for(int pass=0;pass<2;pass++){
            var pop=Popup(Windows(IntPtr.Zero),dialog);
            if(pop==null||!dialog.Same()||!IsWindowEnabled(dialog.h)||!Click(selector))return;
            Thread.Sleep(220);
        }
    }
    static object Printers(Node dialog,List<Node> nodes,string op){
        var selector=Selector(nodes);
        if(selector==null)return Fail("no_printer_menu");
        var children=Windows(IntPtr.Zero).Where(x=>x.parent==dialog.h).ToList();
        // Read a still-open native list only when its shape is unambiguous.
        var popup=One(children);
        if(children.Count>0&&(popup==null||!popup.enabled||popup.name!="panel"||
            popup.cls!="wxWindowNR"||popup.Width<100||popup.Height<20||
            Windows(popup.h).Count!=0||Math.Abs(popup.Width-selector.Width)>12||
            !selector.Same()||!popup.Same()||op=="choose"))return Fail("menu_open");
        if(popup==null)popup=OpenMenu(dialog,selector);
        if(popup==null)return Fail("no_printer_menu");
        try {
            if(Windows(popup.h).Count!=0||Math.Abs(popup.Width-selector.Width)>12)return Fail("unrecognized_printer_menu");
            using(var image=Paint(popup)){
                if(op=="image")return ImageResult(image);
                var rows=DeviceRows(image);
                foreach(var row in rows)if(Compact(row.text)==Compact(selector.name))row.text=selector.name;
                if(op=="expand")return new {ok=true,phase="choices",devices=rows.Select(x=>x.text).ToArray(),selected=selector.name};
                var target=Val("printer");
                var matches=rows.Where(x=>Compact(x.text)==Compact(target)).ToArray();
                if(matches.Length!=1||String.IsNullOrWhiteSpace(target)||!selector.Same())return Fail("ambiguous_device");
                if(selector.name==target)return new {ok=true,phase="selected"};
                if(!Click(popup,matches[0].y))return Fail("selection_unavailable");
                for(int i=0;i<22;i++){
                    Thread.Sleep(150);var selected=Selector(Windows(dialog.h));
                    if(selected!=null && selected.name==target) {
                        Thread.Sleep(550);return new {ok=true,phase="selected"};
                    }
                }
                return Fail("different_printer");
            }
        }finally{CloseMenu(dialog,selector);}
    }
    internal sealed class Slot {
        public int slot;
        public string label,material,side;
        public bool enabled;
    }
    internal static string[] SlotLabels(Bitmap b,bool external=false){
        string name=Label(b,external?.215:.39,.295,.115,.77);
        string material=Material(Label(b,external?.498:.68,.285,.10,.80));
        if(name=="AI")name="A1";
        if(external&&name!="Ext")name="";
        if(!external&&name=="Ext")name="";
        return new[]{name,material};
    }
    internal static bool LegibleTile(Bitmap b,bool external) {
        int lo=255,hi=0;
        for(int x=(int)(b.Width*.24);x<b.Width*.76;x++)
            for(int y=(int)(b.Height*(external?.23:.40));y<b.Height*(external?.49:.66);y++){
                int lum=Gray(b.GetPixel(x,y));lo=Math.Min(lo,lum);hi=Math.Max(hi,lum);
            }
        return hi-lo>=85;
    }
    static string Side(Node box,List<Node> nodes) {
        var sides=nodes.Where(n=>n.cls=="Static"&&(n.name=="左喷嘴"||n.name=="右喷嘴")&&IsChildOf(box,GetParent(n.parent))).ToArray();
        return sides.Length==0?"single":sides.Length!=1?"unknown":sides[0].name=="左喷嘴"?"left":"right";
    }
    static object Slots(Node dialog,List<Node> nodes,string op) {
        var selector=Selector(nodes);
        var boxes=MaterialBoxes(nodes);
        int index=Num("index");
        if(index<1||index>boxes.Count||selector==null)return Fail("no_material_card");
        Node box=boxes[index-1];
        if(op!="image"&&(Val("printer")!=selector.name||Val("task")!=stem+".gcode"))return Fail("target_changed");
        var popup=OpenMenu(dialog,box);
        if(popup==null)return Fail("no_slot_menu");
        try {
            var menu=Windows(popup.h);
            if(menu.Count<2)return Fail("no_slot_menu");
            using(var image=Paint(popup)) {
                if(op=="image")return ImageResult(image);
                var tiles=menu.Where(x=>x.cls=="wxWindowNR"&&x.name=="panel"&&x.Width>=32&&x.Width<=170&&
                    x.Width>=x.Height*.76&&x.Width<=x.Height*.84&&!menu.Any(y=>y.parent==x.h))
                    .OrderBy(c=>Side(c,menu)=="right"?1:0).ThenBy(c=>c.rect.Y).ThenBy(c=>c.rect.X).ToArray();
                if(tiles.Length==0||tiles.Length>64)return Fail("no_slot_menu");
                var slots=new List<Slot>();
                foreach(var item in tiles)using(var b=Part(image,popup,item)){
                    bool external=menu.Any(x=>(x.name=="左喷嘴"||x.name=="右喷嘴")&&GetParent(x.parent)==item.parent);
                    var pair=SlotLabels(b,external);
                    string side=Side(item,menu);
                    bool selectable=item.enabled&&IsWindowEnabled(item.parent)&&LegibleTile(b,external)&&side!="unknown"&&ValidSlot(pair[0])&&
                        pair[1].Length>1&&!pair[1].Contains("?")&&!pair[1].Contains("...")&&!pair[1].Contains("…");
                    slots.Add(new Slot{slot=slots.Count+1,label=pair[0],material=pair[1],side=side,enabled=selectable});
                }
                if(op=="slots")return new {ok=true,phase="slots",slots=slots};
                int choice=Num("slot");
                if(choice<1||choice>tiles.Length)return Fail("no_match");
                var chosen=slots[choice-1];var tile=tiles[choice-1];
                if(!chosen.enabled||chosen.material!=Val("material")||chosen.label!=Val("slot_label")||
                   slots.Count(x=>x.enabled&&x.label==chosen.label)!=1||!selector.Same()||!box.Same()||!popup.Same())return Fail("stale_mapping");
                using(var now=Paint(popup))using(var piece=Part(now,popup,tile)){
                    var fresh=SlotLabels(piece,chosen.label=="Ext");
                    if(!LegibleTile(piece,chosen.label=="Ext")||fresh[0]!=chosen.label||fresh[1]!=chosen.material||!Click(tile))return Fail("stale_mapping");
                }
                Thread.Sleep(380);
                return new {ok=true,phase="mapped"};
            }
        } finally{CloseMenu(dialog,selector);}
    }
}

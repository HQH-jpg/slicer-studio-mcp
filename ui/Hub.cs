using System;
using System.Collections.Generic;
using System.Globalization;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Markup;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using Microsoft.Win32;
using Map=System.Collections.Generic.Dictionary<string,object>;
[assembly:AssemblyTitle("切片 MCP 工作台")]
[assembly:AssemblyDescription("Slicer Studio · 双品牌官方切片器接入工具")]
[assembly:AssemblyVersion("2.1.1.0")]
[assembly:AssemblyFileVersion("2.1.1.0")]

internal sealed class Hub {
    internal readonly Window window;
    internal const string Guide="给AI的操作指南.md", Management="打印项目管理.md", Template="打印项目台账模板.md";
    const string Navy="#172F4D", Text="#334C6D", Gray="#617693", Blue="#235FE8", Mint="#008768", White="#FFFFFF";
    static readonly string Base=AppDomain.CurrentDomain.BaseDirectory, DocsDir=Base;
    static readonly string Bridge=Path.Combine(Base,"engine","2.1.1","SlicerBridge.exe");
    readonly string[] tabs={"工作台","切片任务","发送记录","项目资料","接入设置"};
    readonly string[] glyphs={"\uE80F","\uE8FD","\uE724","\uE8B7","\uE713"};
    readonly Button[] buttons=new Button[5];
    readonly StackPanel stage,actions;
    int current,token;
    bool busy;
    internal string Filter="";
    string query="";
    Map data=new Map();
    StackPanel table;
    UniformGrid switches;
    const string Hint="仅显示本机记录，设备实时状态以官方客户端为准。";
    static Brush C(string value){
        var b=(Brush)new BrushConverter().ConvertFrom(value);b.Freeze();return b;
    }
    static T Resource<T>(string name) where T:class {
        using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))return (T)XamlReader.Load(s);
    }
    static JavaScriptSerializer Json(){return new JavaScriptSerializer{MaxJsonLength=12*1024*1024,RecursionLimit=45};}
    internal static Map Parse(string json){return Json().Deserialize<Map>(json);}
    static object Get(Map m,string k){object o;return m!=null&&m.TryGetValue(k,out o)?o:null;}
    internal static string Str(Map m,string k,string fallback=""){
        var v=Get(m,k); if(v==null||v is Map||v is System.Collections.IList)return fallback;
        string t=Convert.ToString(v,CultureInfo.InvariantCulture);
        return string.IsNullOrWhiteSpace(t)?fallback:t.Replace('\r',' ').Replace('\n',' ').Replace('\t',' ').Trim();
    }
    static object[] ArrayOf(Map m,string k){
        var values=Get(m,k) as System.Collections.IList;
        return values==null?new object[0]:values.Cast<object>().ToArray();
    }
    internal static Map[] Rows(Map m,string k){return ArrayOf(m,k).OfType<Map>().ToArray();}
    static bool Yes(Map row,string key){return object.Equals(Get(row,key),true);}
    static string Brand(Map row){return Str(row,"brand");}
    static string Short(Map row){return Brand(row)=="anycubic"?"Anycubic":"Bambu";}
    static string Accent(Map row){return Brand(row)=="anycubic"?Blue:Mint;}
    static string Tint(Map row){return Brand(row)=="anycubic"?"#EDF4FF":"#E6F8F2";}
    internal static string Title(Map row){
        var items=ArrayOf(row,"inputs").OfType<string>().ToList();
        return items.Count>0?(items[0]+(items.Count>1?"  +"+(items.Count-1):"")):Str(row,"task_name",Str(row,"request_id","未命名工程"));
    }
    static string Stamp(Map row){
        string raw=Str(row,"created");DateTime dt;double epoch;
        if(double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out epoch)&&epoch>0&&epoch<1E11)
            dt=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(epoch).ToLocalTime();
        else if(!DateTime.TryParse(raw,null,DateTimeStyles.RoundtripKind,out dt))return "—";
        return dt.ToString("MM/dd  HH:mm");
    }
    static string Weight(Map r){return Get(r,"total_weight_g")==null?"—":Str(r,"total_weight_g")+" g";}
    static string TimeOf(Map r){
        int secs;if(!int.TryParse(Str(r,"total_seconds"),out secs)||secs<=0)return "—";
        int min=Math.Max(1,(int)Math.Round(secs/60.0));return (min>=60?((min/60)+" 时 "):"")+(min%60)+" 分";
    }
    static TextBlock T(string s,double size=14,string color=Navy,bool heavy=false){
        return new TextBlock {Text=s,FontSize=size,Foreground=C(color),FontWeight=heavy?FontWeights.SemiBold:FontWeights.Normal,
            VerticalAlignment=VerticalAlignment.Center,TextTrimming=TextTrimming.CharacterEllipsis};
    }
    static TextBlock Para(string s,double size=13,string color=Gray){
        var t=T(s,size,color); t.TextWrapping=TextWrapping.Wrap;t.LineHeight=Math.Round(size*1.65);return t;
    }
    static TextBlock Icon(string code,double size=16,string color=Text){
        var label=T(code,size,color);label.FontFamily=new FontFamily("Segoe MDL2 Assets");return label;
    }
    static StackPanel Row(){return new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};}
    static Grid Columns(params double[] widths){
        var g=new Grid();foreach(double d in widths)g.ColumnDefinitions.Add(new ColumnDefinition{Width=d>0?new GridLength(d):new GridLength(-d,GridUnitType.Star)});return g;
    }
    static void Col(Grid g,UIElement e,int col=0){Grid.SetColumn(e,col);g.Children.Add(e);}
    static Border Chip(string label,string color,string back,bool dot=false){
        var row=Row();
        if(dot)row.Children.Add(new Border{CornerRadius=new CornerRadius(4),Width=7,Height=7,Background=C(color),Margin=new Thickness(0,0,6,0)});
        row.Children.Add(T(label,12,color,true));
        return new Border{CornerRadius=new CornerRadius(6),Padding=new Thickness(9,4,9,4),Child=row,
            Background=C(back),VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Left};
    }
    static Border Rule(){return new Border{Height=1,Background=C("#E9EEF6")};}
    Border Panel(FrameworkElement child,double pad=21){
        return new Border{Style=(Style)window.Resources["Surface"],Padding=new Thickness(pad),Child=child};
    }
    Button Btn(string caption,string icon,Action action,string style=null){
        Button b=new Button{VerticalAlignment=VerticalAlignment.Center};
        if(style!=null)b.Style=(Style)window.Resources[style];
        if(icon=="")b.Content=caption;
        else{
            var row=Row();var i=Icon(icon,15);i.ClearValue(TextBlock.ForegroundProperty);i.Margin=new Thickness(0,0,9,0);
            var text=T(caption);text.ClearValue(TextBlock.ForegroundProperty);row.Children.Add(i);row.Children.Add(text);b.Content=row;
        }
        AutomationProperties.SetName(b,caption);
        b.Click+=(s,e)=>action();return b;
    }
    T Find<T>(string n) where T:class{return (T)window.FindName(n);}
    void Note(string msg,bool error=false){var t=Find<TextBlock>("Note");t.Text=msg;t.Foreground=C(error?"#A1421B":Gray);}
    void Header(string title,string sub){
        Find<TextBlock>("Heading").Text=title;
        Find<TextBlock>("Subheading").Text=sub;
    }
    internal Hub(){
        window=Resource<Window>("Home.xaml");
        var space=SystemParameters.WorkArea;
        window.MinWidth=Math.Min(window.MinWidth,space.Width);window.MinHeight=Math.Min(window.MinHeight,space.Height);
        window.Width=Math.Min(window.Width,space.Width);window.Height=Math.Min(window.Height,space.Height);
        stage=Find<StackPanel>("Stage");actions=Find<StackPanel>("Actions");
        for(int i=0;i<tabs.Length;i++){
            int page=i;
            if(i==3)Find<StackPanel>("Menu").Children.Add(new Border{Height=1,Background=C("#2B405D"),Margin=new Thickness(10,17,10,21)});
            var button=Btn(tabs[i],glyphs[i],delegate{Show(page);});
            button.HorizontalContentAlignment=HorizontalAlignment.Left;button.Height=45;button.Padding=new Thickness(16,0,0,0);
            button.BorderThickness=new Thickness(0);button.Margin=new Thickness(0,0,0,5);
            ((StackPanel)button.Content).Children[0].SetValue(FrameworkElement.MarginProperty,new Thickness(0,0,14,0));
            Find<StackPanel>("Menu").Children.Add(button);buttons[i]=button;
        }
        var refresh=Btn("刷新","\uE72C",Refresh);
        refresh.Height=39;actions.Children.Add(refresh);
        var ai=Btn("复制 AI 指令","\uE8C8",delegate{Copy(Prompt(DocsDir),"AI 指令已复制。请粘贴到使用本机 MCP 的新会话。");},"Primary");
        ai.Margin=new Thickness(10,0,0,0);ai.Height=39;actions.Children.Add(ai);
        window.Loaded+=(s,e)=>Refresh();
        window.Closed+=(s,e)=>{token++;};
        Show(0);
    }
    internal void LoadData(Map state){
        data=state;
        string status=Str(state,"codex");
        Find<TextBlock>("Connection").Text=status=="connected"?"Codex 已配置":status=="absent"?"Codex 未接入":status=="disabled"?"Codex 已停用":"检查配置";
        Find<System.Windows.Shapes.Ellipse>("ConnectionDot").Fill=C(status=="connected"?"#53E1B8":"#FFBE65");
        Show(current);
    }
    internal void Show(int page){
        token++;current=page;Filter="";query="";
        stage.Children.Clear();Find<ScrollViewer>("Scroll").ScrollToTop();
        for(int i=0;i<tabs.Length;i++){
            buttons[i].Background=C(page==i?"#285FE0":"Transparent");
            buttons[i].Foreground=C(page==i?White:"#C3D0E6");
        }
        if(!busy)Note(Hint);
        if(page==0)Home();
        else if(page==1||page==2)History(page==2);
        else if(page==3)Documents();
        else Settings();
    }

    void Home(){
        Header("工作台",data.Count==0?"正在读取本机的切片器和任务…":"slicer_studio   ·   "+Str(data,"tool_count")+" 个工具   ·   项目排期与后台发送");
        var panels=Columns(-1,18,-1);
        var cards=Rows(data,"adapters");
        if(cards.Length==0){
            stage.Children.Add(Panel(Para("读取本机组件后即可查看切片器和任务记录。如果连接失败，请检查安装目录。")));
            return;
        }
        string[] order={"anycubic","bambu"};
        for(int i=0;i<2;i++){
            var brand=order[i];
            var info=cards.FirstOrDefault(x=>Brand(x)==brand);
            if(info!=null)Col(panels,Adapter(info),2*i);
            else {
                var box=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
                box.Children.Add(T(brand=="anycubic"?"Anycubic Slicer Next":"Bambu Studio",18,Navy,true));
                var infoLine=Para("尚未安装该组件。重新运行安装包，勾选所需的品牌即可添加。");
                infoLine.Margin=new Thickness(0,13,0,8);box.Children.Add(infoLine);Col(panels,Panel(box),2*i);
            }
        }
        panels.Margin=new Thickness(0,0,0,19);stage.Children.Add(panels);
        var recent=new StackPanel();var cap=Columns(-1,90);
        cap.Margin=new Thickness(7,0,1,10);Col(cap,T("最近切片",17,Navy,true));
        Col(cap,Btn("查看全部  ›","",delegate{Show(1);},"Link"),1);
        recent.Children.Add(cap);
        var rows=Rows(data,"jobs").Take(4).ToArray();
        Table(recent,rows,false,false);
        var card=Panel(recent);card.Padding=new Thickness(14,14,14,10);
        stage.Children.Add(card);
        if(ArrayOf(data,"jobs_unavailable").Length>0)Note("部分品牌的本机记录无法读取，请检查目录权限。",true);
    }
    Border Adapter(Map info){
        bool ready=Yes(info,"available"),back=Yes(info,"sender_available")&&Yes(info,"background_print");
        var box=new StackPanel();var body=Columns(-1.52,-1);
        var labels=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        labels.Children.Add(Chip(ready?"已识别":"待设置",ready?Mint:"#A55C20",ready?"#E3F8F0":"#FFF2DE",true));
        var title=T(Str(info,"name"),19,Navy,true);
        title.Margin=new Thickness(0,10,0,3);
        var fit=new Viewbox{Stretch=Stretch.Uniform,StretchDirection=StretchDirection.DownOnly,Child=title,HorizontalAlignment=HorizontalAlignment.Left};
        labels.Children.Add(fit);
        labels.Children.Add(T(ready?"v"+Str(info,"version","—"):"请选择官方程序",13,Gray));
        var link=Btn(ready&&back?"后台组件就绪  ›":"检查组件  ›","",delegate{Show(4);},"Link");
        link.Foreground=C(Accent(info));link.HorizontalAlignment=HorizontalAlignment.Left;
        link.Padding=new Thickness(0,6,7,3);link.Margin=new Thickness(0,6,0,0);link.FontSize=13;
        labels.Children.Add(link);Col(body,labels);
        var art=Resource<Canvas>(Brand(info)=="anycubic"?"Gantry.xaml":"Enclosed.xaml");
        var illustration=new Viewbox{Child=art,Stretch=Stretch.Uniform,MaxHeight=139,Margin=new Thickness(-13,-9,-11,-1)};
        Col(body,illustration,1);body.Height=124;box.Children.Add(body);
        var rule=Rule();rule.Margin=new Thickness(0,14,0,12);box.Children.Add(rule);
        var stats=Columns(-1,-1,-1);
        string[] names={"机型预设","工艺预设","耗材预设"},keys={"machine","process","filament"};
        for(int k=0;k<3;k++){
            var group=new StackPanel{HorizontalAlignment=HorizontalAlignment.Center};
            group.Children.Add(T(Str(Get(info,"profiles") as Map,keys[k],"—"),20,Navy,true));
            group.Children.Add(T(names[k],12,Gray));
            foreach(TextBlock cell in group.Children)cell.TextAlignment=TextAlignment.Center;
            Col(stats,group,k);
            if(k>0)Col(stats,new Border{Width=1,Background=C("#ECF0F6"),Height=29,HorizontalAlignment=HorizontalAlignment.Left},k);
        }
        box.Children.Add(stats);
        var card=Panel(box);card.Padding=new Thickness(21,16,21,17);return card;
    }
    static Border State(Map row){
        string s=Str(row,"state");
        switch(s){
            case "completed":return Chip(Str(row,"action")=="arrange"?"已排版":"已切片",Mint,"#E5F8F2");
            case "running":return Chip("处理中",Blue,"#E9F1FF");
            case "preparing":return Chip("准备中",Blue,"#E9F1FF");
            case "ready":return Chip("已预览",Blue,"#E9F1FF");
            case "official_success":return Chip("提交成功",Blue,"#E9F1FF");
            case "cancelled":return Chip("已停止",Gray,"#EEF2FA");
            case "failed":case "error":return Chip("未完成","#BD4844","#FFEBEA");
            case "closed":case "released":case "preview_closed":return Chip("已关闭",Gray,"#EEF2FA");
            case "waiting_for_dialog":case "needs_review":return Chip("待核对","#A35C0B","#FFF1DB");
            case "sending":case "attempting":return Chip("提交中",Blue,"#E9F1FF");
            default:return Chip("待核实","#A35C0B","#FFF1DB");
        }
    }
    void Table(StackPanel host,Map[] rows,bool requests,bool search){
        double[] sizes=requests?new[]{-2.45,-1.25,-1.7,71,92,18}:new[]{-2.5,-1.65,100,107,86,18};
        string[] labels=requests?new[]{"任务 / 记录时间","品牌","目标设备","源盘号","回执"}:new[]{"模型 / 创建时间","机型","预估用料","预估时长","状态"};
        var head=Columns(sizes);
        for(int i=0;i<labels.Length;i++)Col(head,T(labels[i],12,Gray),i);
        host.Children.Add(new Border{CornerRadius=new CornerRadius(7),Background=C("#F4F7FC"),Child=head,Padding=new Thickness(12,9,12,9)});
        if(rows.Length==0){
            var empty=new StackPanel{Margin=new Thickness(15,55,15,60),HorizontalAlignment=HorizontalAlignment.Center};
            var symbol=Icon(requests?"\uE724":"\uE8B7",31,"#859BBC");
            symbol.HorizontalAlignment=HorizontalAlignment.Center;empty.Children.Add(symbol);
            var title=T(search?"没有匹配的记录":requests?"暂无本机发送记录":"从第一次切片开始",16,Text,true);
            title.Margin=new Thickness(0,12,0,5);title.HorizontalAlignment=HorizontalAlignment.Center;empty.Children.Add(title);
            empty.Children.Add(Para(search?"试试其他关键词或切换品牌。":requests?"通过本服务创建后台预览后，原请求会显示在这里。":"复制上方 AI 指令，在新会话中选择模型和机型。"));
            host.Children.Add(empty);
        }
        for(int i=0;i<rows.Length;i++){
            var item=rows[i];var g=Columns(sizes);
            var m=Columns(38,-1);
            var img=new Border{CornerRadius=new CornerRadius(8),Width=31,Height=31,HorizontalAlignment=HorizontalAlignment.Left,
                Background=C(Tint(item)),Child=Icon(requests?"\uE724":"\uE809",16,Accent(item))};
            ((TextBlock)img.Child).TextAlignment=TextAlignment.Center;Col(m,img);
            var model=new StackPanel{Margin=new Thickness(0,0,6,0)};
            model.Children.Add(T(Title(item),13.5,Navy,true));model.Children.Add(T(Stamp(item),11.5,Gray));Col(m,model,1);Col(g,m);
            if(requests){
                Col(g,T(Short(item),13,Accent(item),true),1);
                Col(g,T(Str(item,"printer_name","—"),13,Text),2);Col(g,T(Str(item,"plate","—"),13,Text),3);
            }else{
                string machine=Str(Get(item,"presets") as Map,"machine",Short(item)).Replace("Anycubic ","").Replace("Bambu Lab ","").Replace(" nozzle","");
                var label=T(machine,13,Accent(item),true);label.Margin=new Thickness(0,0,6,0);
                label.ToolTip=Short(item)+"  ·  "+machine;Col(g,label,1);
                Col(g,T(Weight(item),13,Text),2);Col(g,T(TimeOf(item),13,Text),3);
            }
            Col(g,State(item),4);Col(g,Icon("\uE76C",11,"#8396B1"),5);
            var b=Btn(Title(item),"",delegate{if(requests)Receipt(item);else Details(item);});
            b.Content=g;b.Background=Brushes.Transparent;b.BorderThickness=new Thickness(0);
            b.HorizontalContentAlignment=HorizontalAlignment.Stretch;b.Padding=new Thickness(12,0,12,0);b.Height=56;
            b.ToolTip=Title(item)+"   ·   "+Short(item);
            host.Children.Add(b);if(i!=rows.Length-1)host.Children.Add(Rule());
        }
    }

    void History(bool requests){
        Header(tabs[current],requests?"最近 50 条本机回执。提交成功仅表示官方客户端已受理。":"按创建时间排列的最近 50 个任务。选择一行查看原始盘面。");
        string section=requests?"requests":"jobs";
        if(ArrayOf(data,section+"_unavailable").Length>0)Note("部分品牌记录未载入，请检查本机目录权限。",true);
        var all=new StackPanel();
        var bar=Columns(280,-1,238);bar.Margin=new Thickness(4,3,4,16);
        switches=new UniformGrid{Rows=1,Columns=3};
        Col(bar,switches);
        var queryBox=Columns(26,-1,26);
        Col(queryBox,Icon("\uE721",15,Gray));
        var field=new TextBox{BorderThickness=new Thickness(0),Background=Brushes.Transparent,FontSize=13,VerticalContentAlignment=VerticalAlignment.Center,MaxLength=100};
        searchBox=field;AutomationProperties.SetName(field,"搜索记录");
        var hint=T(requests?"按设备、任务或编号查找":"按模型、机型或编号查找",13,"#8194AE");hint.IsHitTestVisible=false;Col(queryBox,hint,1);Col(queryBox,field,1);
        var clear=Btn("×","",delegate{field.Clear();field.Focus();},"Link");
        clear.Visibility=Visibility.Hidden;clear.Padding=new Thickness(2);clear.FontSize=18;Col(queryBox,clear,2);
        field.TextChanged+=(s,e)=>{query=field.Text.Trim();hint.Visibility=query.Length>0?Visibility.Collapsed:Visibility.Visible;
            clear.Visibility=query.Length>0?Visibility.Visible:Visibility.Hidden;ShowRows();};
        Col(bar,new Border{CornerRadius=new CornerRadius(8),BorderBrush=C("#DCE5F1"),BorderThickness=new Thickness(1),
            Padding=new Thickness(10,0,3,0),Height=36,Child=queryBox},2);
        all.Children.Add(bar);table=new StackPanel();all.Children.Add(table);
        var card=Panel(all,15);stage.Children.Add(card);ShowRows();
    }
    internal void ShowRows(){
        switches.Children.Clear();
        foreach(string brand in new[]{"","anycubic","bambu"}){
            var b=Btn(brand==""?"全部":brand=="anycubic"?"Anycubic":"Bambu","",delegate{Filter=brand;ShowRows();},"Link");
            b.Height=34;b.FontSize=13;b.Padding=new Thickness(4);b.Foreground=C(Filter==brand?Blue:Text);
            if(Filter==brand){b.Background=C("#EAF1FF");b.FontWeight=FontWeights.SemiBold;}
            b.Margin=new Thickness(0,0,3,0);switches.Children.Add(b);
        }
        bool r=current==2;
        Map[] rows=Rows(data,r?"requests":"jobs").Where(m=>(Filter==""||Filter==Brand(m)) &&
            (query==""||string.Join(" ",Title(m),Str(m,"printer_name"),Str(m,"job_id"),Str(m,"request_id"),Str(Get(m,"presets") as Map,"machine"),Short(m))
                .IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0)).ToArray();
        table.Children.Clear();Table(table,rows,r,Filter!=""||query!="");
    }
    static Grid Pair(string caption,string value){
        var row=Columns(92,-1);row.Margin=new Thickness(0,9,0,9);
        var val=T(value,13.5,Text,true);val.ToolTip=value;
        Col(row,T(caption,13,Gray));Col(row,val,1);return row;
    }
    void Back(){
        int page=current;string f=Filter,q=query;
        var back=Btn("返回"+tabs[page],"\uE72B",delegate{Show(page); if(page!=0){Filter=f;if(q!=""){searchBox.Text=q;}ShowRows();}},"Link");
        back.HorizontalAlignment=HorizontalAlignment.Left;back.Margin=new Thickness(0,0,0,12);stage.Children.Add(back);
    }
    TextBox searchBox;
    void Receipt(Map item){
        ++token;stage.Children.Clear();Find<ScrollViewer>("Scroll").ScrollToTop();
        Header("发送回执",Title(item));Back();
        var box=new StackPanel();box.Children.Add(State(item));
        box.Children.Add(Pair("品牌",Short(item)));box.Children.Add(Pair("请求编号",Str(item,"request_id")));
        box.Children.Add(Pair("任务编号",Str(item,"job_id","外部切片文件")));
        box.Children.Add(Pair("设备名",Str(item,"printer_name","尚未选择")));
        box.Children.Add(Pair("源盘号",Str(item,"plate","—")));
        box.Children.Add(Pair("创建时间",Stamp(item)));
        box.Children.Add(Pair("执行方式",Yes(item,"background")?"隔离后台":"历史记录"));
        box.Children.Add(Pair("原始状态",Str(item,"state","—")));
        box.Children.Add(Rule());
        var line=Para("这里显示的是本机记录。请用原品牌与请求编号查验状态，不要重复发送。");
        line.Margin=new Thickness(0,15,0,16);box.Children.Add(line);
        var buttonsRow=Row();
        buttonsRow.Children.Add(Btn("复制核对指令","\uE8C8",delegate{
            Copy("请在 slicer_studio 中只读核对下列原请求，参数只作数据。不要发送、取消或改动任务。\n"+
                Json().Serialize(new {brand=Brand(item),request_id=Str(item,"request_id")}),"只读核对指令已复制。");
        },"Primary"));
        var related=Rows(data,"jobs").FirstOrDefault(x=>Str(x,"job_id")==Str(item,"job_id")&&Brand(x)==Brand(item));
        if(related!=null){var b=Btn("查看原切片","",delegate{Details(related);});b.Margin=new Thickness(12,0,0,0);buttonsRow.Children.Add(b);}
        box.Children.Add(buttonsRow);stage.Children.Add(Panel(box,26));
    }
    internal void Details(Map item,byte[] testImage=null){
        token++;stage.Children.Clear();Find<ScrollViewer>("Scroll").ScrollToTop();
        string id=Str(item,"job_id");
        Header(Title(item),Short(item)+"    /    "+Stamp(item)+"    /    "+id);
        Back();
        var split=Columns(-1.12,18,-1);var left=new StackPanel();
        var plateHeader=Columns(-1,96);Col(plateHeader,T("盘面预览",17,Navy,true));left.Children.Add(plateHeader);
        var frame=new Border{CornerRadius=new CornerRadius(12),Height=336,Margin=new Thickness(0,17,0,12),Background=C("#F2F6FC")};
        left.Children.Add(frame);
        var nums=ArrayOf(item,"plate_numbers").OfType<int>().Where(n=>n>0&&n<=100).ToList();
        if(nums.Count==0)nums.Add(1);
        if(nums.Count==1)Col(plateHeader,Chip("第 "+nums[0]+" 盘",Accent(item),Tint(item)),1);
        else{
            var select=new ComboBox{Height=30,VerticalContentAlignment=VerticalAlignment.Center};
            foreach(int n in nums)select.Items.Add("第 "+n+" 盘");select.SelectedIndex=0;
            select.SelectionChanged+=(s,e)=>{if(select.SelectedIndex>=0)Preview(item,nums[select.SelectedIndex],frame,null);};Col(plateHeader,select,1);
        }
        left.Children.Add(Para("官方切片工程中的缩略图。多盘任务的用料和时长为合计值。",12));
        Col(split,Panel(left));
        var box=new StackPanel();var cap=Columns(-1,76);
        Col(cap,T("任务详情",17,Navy,true));Col(cap,State(item),1);box.Children.Add(cap);
        var stats=Columns(-1,-1);stats.Margin=new Thickness(0,16,0,20);
        int index=0;
        foreach(string value in new[]{Weight(item),TimeOf(item)}){
            var stat=new StackPanel();stat.Children.Add(T(index==0?"预估用料":"预估时长",12,Gray));stat.Children.Add(T(value,20,Accent(item),true));
            Col(stats,stat,index++);
        }
        box.Children.Add(stats);box.Children.Add(Rule());
        Map p=Get(item,"presets") as Map,settings=Get(item,"settings") as Map;
        box.Children.Add(Pair("官方切片器",Brand(item)=="bambu"?"Bambu Studio":"Anycubic Slicer Next"));
        box.Children.Add(Pair("机型",Str(p,"machine","沿用工程")));
        box.Children.Add(Pair("耗材",Str(p,"filament","沿用工程").Split('@')[0].Trim()));
        box.Children.Add(Pair("工艺",Str(p,"process","沿用工程").Split('@')[0].Trim()));
        box.Children.Add(Pair("层高",Get(settings,"layer_height")==null?"沿用预设":Str(settings,"layer_height")+" mm"));
        box.Children.Add(Pair("填充",Get(settings,"infill_percent")==null?"沿用预设":Str(settings,"infill_percent")+" %"));
        if(Get(item,"error")!=null)box.Children.Add(Para(Str(item,"error"),12,"#A1421B"));
        var row=Row();row.Margin=new Thickness(0,16,0,0);
        row.Children.Add(Btn("打开任务目录","\uE8B7",delegate{OpenJob(item);},"Primary"));
        var copy=Btn("复制编号","",delegate{Copy(id,"切片任务编号已复制。");});copy.Margin=new Thickness(10,0,0,0);row.Children.Add(copy);
        box.Children.Add(row);Col(split,Panel(box),2);stage.Children.Add(split);
        Preview(item,nums[0],frame,testImage);
    }

    async void Preview(Map item,int number,Border frame,byte[] embedded){
        int generation=++token;
        var label=T("正在从本机工程提取盘面…",14,Gray);label.HorizontalAlignment=HorizontalAlignment.Center;frame.Child=label;
        try{
            byte[] png=embedded;
            if(png==null){
                if(Str(item,"state")!="completed")throw new InvalidOperationException();
                var r=await Task.Run(()=>Run("--preview",Brand(item),Str(item,"job_id"),number.ToString()));
                if(generation!=token)return;
                png=Convert.FromBase64String(Str(r,"png"));
            }
            var image=new BitmapImage();
            using(var s=new MemoryStream(png)){
                image.BeginInit();image.StreamSource=s;image.CacheOption=BitmapCacheOption.OnLoad;image.EndInit();image.Freeze();
            }
            var view=new Image{Source=image,Margin=new Thickness(8),Stretch=Stretch.Uniform};
            RenderOptions.SetBitmapScalingMode(view,BitmapScalingMode.HighQuality);
            frame.Child=view;
        }catch{if(generation==token)label.Text="本盘暂无可用预览";}
    }
    static void OpenItem(string path){
        if(!File.Exists(path)&&!Directory.Exists(path))throw new FileNotFoundException();
        Process.Start(new ProcessStartInfo{FileName=path,UseShellExecute=true});
    }
    void OpenJob(Map item){
        try{
            string id=Str(item,"job_id");
            if(!Regex.IsMatch(id,@"\A[0-9]{8}-[0-9]{6}-[0-9a-f]{10}\z"))throw new IOException();
            var adapter=Rows(data,"adapters").Single(m=>Brand(m)==Brand(item));
            var dir=Str(adapter,"jobs_folder");
            var folder=Path.Combine(dir,id);
            if(!Path.IsPathRooted(dir)||!Directory.Exists(folder)||(File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0)throw new IOException();
            OpenItem(folder);
        }catch{Note("未找到原任务目录，可能已移动。",true);}
    }
    static string FileInDocs(string name){return name==Template?Path.Combine(DocsDir,"模板",name):Path.Combine(DocsDir,name);}
    void OpenDoc(string name){
        try{OpenItem(FileInDocs(name));}catch{Note("文件无法打开，请在安装目录中查看。",true);}
    }
    internal static string Prompt(string dir){
        return "请使用本机的 slicer_studio 服务。先阅读以下两份本地指南，再只读调用 slicer_status 检查已安装品牌和预设。"+
            "如有项目台账，先汇总合格、在制和待验件。指定收菜时间时，用 plan_pickup 倒排每台最晚启动时间、缓冲和换盘计划。不操作实机，不发送或取消任何任务。\r\n"+
            Path.Combine(dir,Guide)+"\r\n"+Path.Combine(dir,Management);
    }
    void Copy(string value,string success){
        try{Clipboard.SetDataObject(value,true);Note(success);}
        catch{Note("剪贴板正在被其他应用占用，请稍后重试。",true);}
    }
    internal static void CopyLedger(string template,string target){
        using(var input=File.OpenRead(template))
        using(var output=new FileStream(target,FileMode.CreateNew,FileAccess.Write,FileShare.None))input.CopyTo(output);
    }
    void NewLedger(){
        var dlg=new SaveFileDialog{Title="为项目新建独立台账",DefaultExt=".md",AddExtension=true,Filter="Markdown 文档 (*.md)|*.md",
            FileName="打印项目台账-"+DateTime.Today.ToString("yyyyMMdd")+".md",OverwritePrompt=false};
        if(dlg.ShowDialog(window)!=true)return;
        if(!string.Equals(Path.GetExtension(dlg.FileName),".md",StringComparison.OrdinalIgnoreCase)){Note("请使用 .md 扩展名。",true);return;}
        try{CopyLedger(FileInDocs(Template),dlg.FileName); Note("台账已保存到 "+dlg.FileName);}
        catch(IOException){Note("无法新建台账。请选择可写目录和未占用的文件名，已有文件将保留。",true);}
        catch{Note("无法创建文件，请检查目录权限。",true);}
    }
    void DocCard(string glyph,string title,string description,string file,string action=null,Action clicked=null){
        var row=Columns(61,-1,action==null?110:212);
        var icon=Icon(glyph,22,Blue);icon.TextAlignment=TextAlignment.Center;
        Col(row,new Border{Width=46,Height=46,CornerRadius=new CornerRadius(12),Background=C("#EAF2FF"),Child=icon,HorizontalAlignment=HorizontalAlignment.Left});
        var words=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,0,18,0)};
        words.Children.Add(T(title,16,Navy,true));var d=Para(description);d.Margin=new Thickness(0,5,0,0);words.Children.Add(d);Col(row,words,1);
        var options=Row();options.HorizontalAlignment=HorizontalAlignment.Right;
        var read=Btn("打开文档","",delegate{OpenDoc(file);},action==null?null:"Link");
        options.Children.Add(read);
        if(action!=null){var extra=Btn(action,"",clicked,"Primary");extra.Margin=new Thickness(10,0,0,0);options.Children.Add(extra);}
        Col(row,options,2);
        var card=Panel(row,23);card.Margin=new Thickness(0,0,0,14);stage.Children.Add(card);
    }
    void Documents(){
        Header("项目资料","指定收菜时间，按台账倒排。两个品牌共用一个项目。");
        DocCard("\uE8A5","快速上手","了解安装选项、官方程序要求和后台处理范围。","使用说明.html");
        DocCard("\uE8BD","给 AI 的操作指南","按品牌选择机型、切片、确认材料，再核对发送与停止回执。",Guide);
        DocCard("\uE8FD","打印项目管理","按收菜时间倒排，核对缺件、在制、待验和补打。",Management);
        DocCard("\uE8A1","项目台账模板","复制为独立的 Markdown 台账，已有文件不会被覆盖。",Template,"新建台账",NewLedger);
        Note("试着说「明早 8 点取件，按项目台账告诉我每台最晚几点开打。」");
    }
    void Settings(){
        Header("接入设置","官方切片器在本机运行。直接使用已登录的 Windows 桌面会话。");
        var card=new StackPanel();var line=Columns(-1,130);
        Col(line,T("Codex 接入",17,Navy,true));string state=Str(data,"codex");
        bool on=state=="connected";
        Col(line,Chip(on?"本机已配置":state=="absent"?"未配置":"请核对配置",on?Mint:"#9B5B18",on?"#E6F8F2":"#FFF3DC",true),1);
        card.Children.Add(line);
        var words=Para("统一服务 slicer_studio 使用标准输入输出，无需开放本地端口。修改后请在新的 Codex 会话中检查工具。");
        words.Margin=new Thickness(0,9,0,17);card.Children.Add(words);
        var opts=Row();
        opts.Children.Add(Btn(on?"恢复原接入":"接入 Codex","",delegate{Manage(on);},on?null:"Primary"));
        var conf=Btn("复制 MCP 配置","\uE8C8",delegate{
            Copy(Json().Serialize(new{mcpServers=new{slicer_studio=new{command=Bridge,args=new[]{"--serve"}}}}),"已复制通用 stdio 配置（JSON），供其他 MCP 客户端使用。");});
        conf.Margin=new Thickness(12,0,0,0);opts.Children.Add(conf);
        card.Children.Add(opts);stage.Children.Add(Panel(card));
        foreach(var app in Rows(data,"adapters")){
            var block=new StackPanel();
            var fields=Columns(-1,120);
            var names=new StackPanel{Margin=new Thickness(0,0,10,0)};names.Children.Add(T(Str(app,"name"),16,Navy,true));
            var path=T(Str(app,"executable","未找到官方程序"),12.5,Gray);path.ToolTip=path.Text;path.Margin=new Thickness(0,7,0,0);names.Children.Add(path);
            Col(fields,names);
            Col(fields,Btn("选择程序","",delegate{Select(app);}),1);
            block.Children.Add(fields);
            var info=Para(Yes(app,"sender_available")&&Yes(app,"background_print")?"后台组件已识别。发送时仍须核对登录状态、设备空闲及本盘材料。":"未识别后台组件，请检查安装或官方程序版本。",12.5,Yes(app,"sender_available")?Mint:Gray);
            info.Margin=new Thickness(0,11,0,0);block.Children.Add(info);var surface=Panel(block);surface.Margin=new Thickness(0,14,0,0);stage.Children.Add(surface);
        }
        Note("本页只配置本机程序，不查询或控制打印机。增装品牌请重新运行安装包。");
    }

    void Select(Map item){
        if(busy)return;
        var dlg=new OpenFileDialog{Title="请选择 "+Str(item,"name")+" 的官方主程序",Filter="Windows 应用程序 (*.exe)|*.exe",Multiselect=false,CheckFileExists=true};
        if(dlg.ShowDialog(window)==true)Update("已保存官方程序路径。","--set-slicer",Brand(item),dlg.FileName);
    }
    void Manage(bool remove){
        if(busy)return;
        string question=remove?"解除本工具在 Codex 的统一接入，并恢复安装时保留的旧配置？已保存的切片工程和记录不受影响。":
            "将本机统一服务写入 Codex 配置？选中品牌的标准旧条目将保留为可还原的注释。";
        if(MessageBox.Show(window,question,"切片 MCP",MessageBoxButton.OKCancel,MessageBoxImage.Information,MessageBoxResult.Cancel)==MessageBoxResult.OK)
            Update("本机配置已更新。请在新的 Codex 会话中检查。",remove?"--unregister-codex":"--register-codex");
    }
    static Map Run(params string[] args){
        if(args.Any(arg=>arg==null||arg.IndexOfAny(new[]{'"','\r','\n','\0'})>=0||arg.EndsWith("\\")))throw new InvalidDataException();
        var info=new ProcessStartInfo{
            FileName=Bridge,Arguments=string.Join(" ",args.Select(a=>"\""+a+"\"")),WorkingDirectory=Base,
            UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true,CreateNoWindow=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
        };
        using(var p=Process.Start(info)){
            var text=p.StandardOutput.ReadToEndAsync();var err=p.StandardError.ReadToEndAsync();
            if(!p.WaitForExit(45000)){try{p.Kill();}catch{}throw new TimeoutException();}
            Task.WaitAll(text,err);var status=Parse(text.Result);
            if(p.ExitCode!=0)throw new ApplicationException(Str(status,"message","操作未完成，请检查完整安装。"));
            return status;
        }
    }
    void Refresh(){Update(null);}
    async void Update(string success,params string[] args){
        if(busy)return;
        busy=true;actions.Children[0].IsEnabled=false;
        Note(args.Length==0?"正在读取本机状态…":"正在应用配置…");
        try{
            var state=await Task.Run(delegate{
                if(args.Length>0)Run(args);
                return Run("--snapshot");
            });
            busy=false;LoadData(state);if(success!=null)Note(success);
        }catch(ApplicationException ex){Note(ex.Message,true);}
        catch{Note("无法读取本机服务，请核对组件是否完整后刷新。",true);}
        finally{busy=false;actions.Children[0].IsEnabled=true;}
    }
    [STAThread] public static int Main(string[] args){
        if(args.Length!=0){
            if(args.Length!=1||args[0]!="--status")return 2;
            try{
                var output=Encoding.UTF8.GetBytes(Json().Serialize(Run("--diagnose"))+"\n");
                using(var stream=Console.OpenStandardOutput())stream.Write(output,0,output.Length);
                return 0;
            }catch(Exception e){Console.Error.WriteLine(e.GetType().Name);return 1;}
        }
        try{
            var app=new Application();
            var hub=new Hub();
            return app.Run(hub.window);
        }catch{MessageBox.Show("工作台无法启动，请重新安装或检查 Windows 桌面组件。","切片 MCP");return 1;}
    }
}

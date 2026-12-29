using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;

internal static partial class Studio {
    internal static bool IsTask(string actual,string job) {
        return Regex.IsMatch(job,@"\ABS[0-9A-F]{12}\z")&&
            (actual==job||actual==job+".gcode"||actual==job+".gcode.3mf");
    }
    static bool OnlineIndicator(Bitmap header){
        int green=0;
        for(int x=(int)(header.Width*.79);x<header.Width;x++)for(int y=(int)(header.Height*.20);y<header.Height*.79;y++){
            var c=header.GetPixel(x,y);
            if(c.G-c.R>42&&c.G-c.B>23)green++;
        }
        return green>=5;
    }
    static bool ExactStopPrompt(Node prompt,out Node affirmative){
        affirmative=null;
        if(prompt==null||!prompt.enabled||prompt.name!="取消打印"||!prompt.Same())return false;
        var items=Windows(prompt.h);
        var yes=One(items.Where(x=>x.name=="是"&&(x.cls=="wxWindow"||x.cls=="wxWindowNR"||x.cls=="Button")));
        var no=One(items.Where(x=>x.name=="否"&&(x.cls=="wxWindow"||x.cls=="wxWindowNR"||x.cls=="Button")));
        bool question=items.Count(x=>x.name=="您确定要停止打印吗？")==1;
        if(!question||yes==null||no==null||yes.h==no.h||!yes.enabled||!no.enabled)return false;
        affirmative=yes;
        return true;
    }
    static bool SplitHundred(List<Node> rows,Node title) {
        var parts=rows.Where(x=>x.h!=title.h&&x.cls=="Static").ToArray();
        var suffix=One(parts.Where(x=>x.name.Trim()=="%"||x.name.Trim()=="％"));
        if(suffix==null||suffix.parent==IntPtr.Zero||suffix.Width<1||suffix.Height<1)return false;
        var numbers=parts.Where(x=>x.parent==suffix.parent&&Regex.IsMatch(x.name.Trim(),@"\A[0-9]+\z")).ToArray();
        if(numbers.Length!=1||numbers[0].name.Trim()!="100"||numbers[0].Width<1||numbers[0].Height<1)return false;
        var a=numbers[0].rect;var b=suffix.rect;
        var gap=b.Left-a.Right;
        if(gap< -2||gap>Math.Max(6,b.Height/2)||Math.Min(a.Bottom,b.Bottom)-Math.Max(a.Top,b.Top)<Math.Min(a.Height,b.Height)/2)return false;
        return !parts.Any(x=>x.h!=numbers[0].h&&x.h!=suffix.h&&x.parent==suffix.parent&&
            x.rect.Left>=a.Right&&x.rect.Left<b.Left&&x.name.Trim()!="");
    }
    static object Monitor(Node root,List<Node> tops,string op) {
        if(!background || !IsTask(Val("task"),Val("job_stem"))||Val("task")!=Val("job_stem")+".gcode"||
            Val("job_stem")==stem||String.IsNullOrWhiteSpace(Val("printer"))||!Val("machine").StartsWith("Bambu Lab "))return Fail("not_background");
        if(!new[]{"workbench_open","workbench_choose","workbench_read","workbench_stop","workbench_confirm"}.Contains(op))return Fail("unsupported");
        var nodes=Windows(root.h);
        Node status=Named(nodes,"设备状态","wxWindow"),progress=Named(nodes,"打印进度","Static");
        if(status==null||progress==null) {
            if(op=="workbench_open"&&root.enabled&&status==null){
                var button=Named(nodes,"设备","wxWindow");
                if(button!=null&&button.enabled&&button.Width<420&&button.Height<132&&Click(button))return new {ok=true,phase="opening"};
            }
            return Fail("waiting_for_device");
        }
        var header=One(nodes.Where(x=>x.parent==status.parent&&x.name=="panel"&&x.cls=="wxWindowNR"));
        if(header==null||header.Width>650||header.Height>160||header.Width<130)return Fail("header_missing");
        string printer;bool online;
        using(var b=Paint(header)){printer=HeaderName(b);online=OnlineIndicator(b);}
        if(String.IsNullOrEmpty(printer))return Fail("waiting_for_name");
        if(Compact(printer)!=Compact(Val("printer")))return Fail("different_printer");
        if(!online||nodes.Any(n=>n.name=="离线"||n.name=="未连接"||n.name=="连接中"||n.name=="连接失败"))return Fail("connection_unknown");
        IntPtr section=GetParent(progress.parent);
        if(section==IntPtr.Zero)return Fail("waiting_for_progress");
        var rows=nodes.Where(x=>IsChildOf(x,section)).ToList();
        var pair=rows.Where(x=>x.cls=="Button"&&GetParent(x.parent)==section).OrderBy(x=>x.rect.X).ToArray();
        if(pair.Length!=2||pair[0].parent!=pair[1].parent||pair[0].rect.Y!=pair[1].rect.Y||pair[1].Width>75||pair[1].Height>100)
            return Fail("stop_unavailable");
        var titles=rows.Where(x=>x.cls=="Static"&&GetParent(x.parent)==section&&x.parent!=progress.parent&&x.parent!=pair[0].parent&&x.name!="")
            .OrderBy(x=>x.rect.Y).ThenBy(x=>x.rect.X).ToArray();
        if(titles.Length==0)return Fail("cannot_read_title");
        var name=titles[0];
        bool match=IsTask(name.name,Val("job_stem"));
        bool placeholder=name.name=="N/A"||name.name=="--";
        bool inProgress=rows.Any(x=>x.name=="打印中"||x.name=="正在打印"||x.name.StartsWith("正在下载")||
            x.name=="已暂停"||x.name=="暂停中"||x.name=="准备中"||x.name=="预热中"||x.name=="正在停止"||x.name=="取消中");
        bool busy=!placeholder && (pair[1].enabled||pair[0].enabled||inProgress);
        bool supported=false;
        if(pair[1].enabled)using(var button=Paint(pair[1]))supported=StopShape(button);
        var prompts=tops.Where(x=>x.cls=="#32770").ToList();
        var prompt=One(prompts.Where(x=>x.name=="取消打印"&&IsChildOf(x,root.h)));
        Node yes;bool ask=ExactStopPrompt(prompt,out yes);
        bool calibration=nodes.Any(x=>x.name=="校准"&&x.enabled);
        bool noProblem=!nodes.Any(x=>x.cls=="Static"&&Regex.IsMatch(x.name,@"异常|故障|报错|错误|报警|耗材用尽|断料|卡料|急停|等待处理|请退料|正在校准"));
        bool clear=!pair[0].enabled&&!pair[1].enabled&&root.enabled&&prompts.Count==0&&!inProgress&&calibration&&noProblem;
        bool empty=placeholder&&rows.Count(x=>x.cls=="Static"&&x.name=="N/A")>=2;
        // A previous job may remain visible after finishing. Demand both an
        // explicit terminal label and 100% within this exact progress section.
        var values=rows.Where(x=>x.cls=="Static"&&x.h!=name.h).Select(x=>x.name.Trim()).ToArray();
        var done=@"(?:打印完成|已完成|打印已完成|已打印完成|完成|Finished)";
        bool split=SplitHundred(rows,name);
        bool hasSuffix=values.Any(s=>s=="%"||s=="％");
        bool finishedText=rows.Count(x=>x.h!=name.h&&(x.cls=="Static"||x.cls=="wxWindowNR"||x.cls=="wxWindow")&&
            Regex.IsMatch(x.name.Trim(),@"\A"+done+@"\z",RegexOptions.IgnoreCase))==1;
        bool full=values.Count(s=>Regex.IsMatch(s,@"\A100\s*[%％]\z"))==1;
        bool joined=values.Count(s=>Regex.IsMatch(s,@"\A"+done+@"\s+100\s*[%％]\z",RegexOptions.IgnoreCase))==1;
        bool completed=!placeholder&&!match&&!name.name.Contains(Val("job_stem"))&&
            ((finishedText&&((split&&!full&&!joined)||(!hasSuffix&&full&&!joined)))||
             (!hasSuffix&&!full&&joined))&&
            !values.Any(s=>Regex.IsMatch(s,@"\A(?:[0-9]{1,2}|0[0-9]{2})(?:\.[0-9]+)?\s*[%％]\z"));
        bool idle=clear&&(empty||completed);
        if(op=="workbench_stop"||op=="workbench_confirm") {
            if(Val("ack")!="stop-only-this-task"||!busy||!match||!supported||!name.Same()||!root.Same()||!header.Same())return Fail("unmatched_job");
            if(op=="workbench_stop"){
                if(!root.enabled||prompts.Count!=0||!IsWindowEnabled(root.h)||!Click(pair[1]))return Fail("stop_unavailable");
                return new {ok=true,phase="stop_dialog",task_matches=true};
            }
            if(!ask||prompts.Count!=1||yes==null||!name.Same())return Fail("stop_identity_changed");
            if(!Click(yes))return new {ok=false,phase="confirmation_unknown"};
            return new {ok=true,phase="stop_confirmed",task_matches=true,invoked=true};
        }
        Func<string,bool> finished=s=>Regex.IsMatch(s,@"\A"+done+@"\z",RegexOptions.IgnoreCase);
        Func<string,bool> hundred=s=>Regex.IsMatch(s,@"\A100\s*[%％]\z");
        var checks=new {
            online=online, pause_disabled=!pair[0].enabled, stop_disabled=!pair[1].enabled,
            root_enabled=root.enabled, no_dialog=prompts.Count==0,no_active_label=!inProgress,
            calibration_available=calibration,no_problem_text=noProblem,empty_title=placeholder,
            multiple_placeholders=rows.Count(x=>x.cls=="Static"&&x.name=="N/A")>=2,
            distinct_previous=!placeholder&&!match&&!name.name.Contains(Val("job_stem")),
            finished_label=finishedText,progress_100=full||split,split_progress=split,
            combined_finish=values.Any(s=>Regex.IsMatch(s,@"\A"+done+@"\s+100\s*[%％]\z",RegexOptions.IgnoreCase)),
            progress_number=values.Contains("100"),percent_unit=values.Any(s=>s=="%"||s=="％"),
            other_percent=values.Any(s=>Regex.IsMatch(s,@"\A[0-9]{1,2}\s*[%％]\z")),
            zero_remaining=values.Any(s=>Regex.IsMatch(s,@"\A(?:0+m|0+分|0+:0+(?::0+)?|0+h\s*0+m)\z")),
            no_remaining=values.Any(s=>s=="N/A"||s=="--"),
            any_finished_in_section=rows.Any(x=>finished(x.name.Trim())),
            any_100_in_section=rows.Any(x=>hundred(x.name.Trim())),
            other_finished_label=nodes.Any(x=>finished(x.name.Trim())),
            other_100_label=nodes.Any(x=>hundred(x.name.Trim())),
            title_is_job=Regex.IsMatch(name.name,@"\.(?:gcode|3mf)\z",RegexOptions.IgnoreCase),
            title_is_status=finished(name.name.Trim()),title_is_100=hundred(name.name.Trim()),
            condition_clear=clear,explicit_empty=empty,explicit_completed=completed
        };
        return new {ok=true,matched=true,phase="workbench",task_matches=match,printing=busy,idle=idle,idle_checks=checks,
            idle_basis=idle?(completed?"previous_completed":"empty"):"unverified",stop_prompt=ask,cancel_supported=supported};
    }
}

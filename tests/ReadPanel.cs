using System;
using System.Windows.Automation;
using System.Collections.Generic;
using System.Threading;

public class Inspect {
    static AutomationElement panel;
    static List<string> Names() {
        var nodes=panel.FindAll(TreeScope.Descendants,Condition.TrueCondition);
        var names=new List<string>();
        foreach(AutomationElement a in nodes) names.Add(a.Current.Name);
        return names;
    }
    static bool Wait(string label,int polls=32){
        for(int i=0;i<polls;i++){
            try{if(Names().Exists(s=>s.Contains(label)))return true;}catch(ElementNotAvailableException){}
            Thread.Sleep(250);
        }
        return false;
    }
    static void Check(string label){
        if(!Wait(label))throw new Exception("Missing expected local element "+label);
    }
    static void Visit(string label,string check){
        var node=panel.FindFirst(TreeScope.Descendants,new AndCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button),
            new PropertyCondition(AutomationElement.NameProperty,label)));
        if(node==null||!node.Current.IsEnabled)throw new Exception("Unavailable local button "+label);
        ((InvokePattern)node.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        Check(check);
    }
    [STAThread] public static int Main(string[] args){
        try{
            panel=AutomationElement.FromHandle(new IntPtr(Int64.Parse(args[0])));
            if(panel.Current.ProcessId!=Int32.Parse(args[1])||panel.Current.Name!="切片 MCP 工作台")return 4;
            Check("Codex 已配置");Check("24 个工具");Check("Anycubic Slicer Next");Check("Bambu Studio");Check("复制 AI 指令");Check("Spiral_Pen_Cup.stl");
            Visit("切片任务","按模型、机型或编号查找");
            Visit("Spiral_Pen_Cup.stl","任务详情");Check("打开任务目录");
            Visit("发送记录","暂无本机发送记录");
            Visit("项目资料","新建台账");Check("打印项目管理");
            Visit("接入设置","复制 MCP 配置");Check("恢复原接入");
            Visit("工作台","最近切片");
            return 0;
        }catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}
    }
}

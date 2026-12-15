using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Windows;
using System.Windows.Markup;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using System.Threading;
using Forms=System.Windows.Forms;
class Neo{
 static Window w;
 static Process child;
 static bool closing,stopping,active;
 static string op;
 static bool Wifi {get{return Find<CheckBox>("Wifi").IsChecked==true;}}
 static DispatcherTimer timer;
 static DateTime retry=DateTime.MaxValue;
 static T Find<T>(string n) where T:class{return w.FindName(n) as T;}
 static Button B(string n){return Find<Button>(n);}
 static void Text(string n,string s){Find<TextBlock>(n).Text=s;}
 static Brush Color(string s){return (Brush)new BrushConverter().ConvertFromString(s);}
 static void Check(string n,string s,bool ok){Text(n,s);Find<System.Windows.Shapes.Ellipse>(n+"Dot").Fill=Color(ok?"#00A58A":"#E6A23B");}
 static void say(string msg){Text("Status",msg);Find<TextBlock>("Status").ToolTip=msg;}
 static void Busy(bool busy){
   foreach(string key in new[]{"Refresh","Browse","Test","Install","Update","General","Chat","Wifi","Hotspot","Address"})Find<Control>(key).IsEnabled=!busy;
   B("Go").IsEnabled=!busy||active;
   B("Go").Content=active?"停止串流":"开始串流";
   B("Go").Background=Color(active?"#B23A48":"#007C6B");
   B("Center").IsEnabled=active&&op!="test";
 }
 static void stop(){
   if(child==null||stopping)return;
   stopping=true;B("Go").IsEnabled=false;B("Center").IsEnabled=false;say("正在结束连接，请稍候…");
   try{child.StandardInput.WriteLine("stop");child.StandardInput.Flush();}catch{}
 }
 static void line(string s){
   if(s==null)return;
   try{File.AppendAllText(@"out\launcher.log",DateTime.Now.ToString("HH:mm:ss")+" "+s+Environment.NewLine);}catch{}
   if(stopping)return;
   int k=s.IndexOf('@');if(k<0)return;
   int j=s.IndexOf(' ',k);if(j<0)return;
   string key=s.Substring(k+1,j-k-1),msg=s.Substring(j+1);
   switch(key){
    case "updated":
        Text("TitleText",msg);Text("Hint","已通过 USB 核对版本。已有配对无需重配。");
        say(Wifi?(File.Exists(@"out\wifi.json")?"请打开头显应用，点击重新检测验证无线连接。":"首次无线使用请保持插线，点 USB 配对。"):"可以开始串流。");break;
    case "hotspot":Text("TitleText","电脑热点已开启");Text("Hint","请在头显 Wi-Fi 设置中连接 "+msg+"，然后打开 Neo Link。");say("已配对请点重新检测，首次使用请插线点 USB 配对。");Check("Usb","等待重新检测",false);Check("Apk","等待验证",false);break;
    case "offline":Check("Usb",msg,false);retry=DateTime.Now.AddSeconds(6);break;
    case "usb":Check("Usb",msg,true);break;
    case "apk":Check("Apk",msg,msg.StartsWith("已安装")||msg.StartsWith("已验证"));break;
    case "vr":Check("Vr",msg,msg.StartsWith("已找到"));break;
    case "status":say(msg);Text("TitleText",op=="update"?"更新头显应用":"正在连接");break;
    case "fps":Text("TitleText","串流中    "+msg+" FPS");Text("Hint",Wifi?"Wi-Fi 已连接，可拔掉 USB。长按扳机 2 秒校准。":"水平前指，长按任意扳机 2 秒，校准视角和手柄。");say(op=="test"?"请检查两眼是否显示网格，测试将自动结束。":"串流已连接。现在可以从 Steam 启动"+(op=="vrchat"?" VRChat 的 VR 模式。":" VR 游戏。"));break;
    case "ready":
        string version=Find<TextBlock>("Apk").Text;
        if(op=="check"&&(version.Contains("→")||version.StartsWith("旧版"))){
            Text("TitleText",version.Contains("→")?"头显应用可更新":"检查头显应用版本");
            Text("Hint","插 USB 数据线，点击「USB 更新」。已有无线配对会保留。");
            say("更新前请先停止串流。无需重新配对。");break;
        }
        say(msg);Text("TitleText",op=="check"||op=="install"?(Wifi?"无线串流":"头显已连接"):"串流已结束");Text("Hint",Wifi?"首次使用请插线配对。已配对时，打开头显应用即可。":"首次开始时自动安装头显应用。请保持 USB 连接。");break;
    case "error":say(msg);if(op=="update"){Text("TitleText","未完成更新");if(Find<TextBlock>("Usb").Text=="检测中")Check("Usb","请连接并授权 USB",false);break;}Text("TitleText","需要检查连接");if(Find<TextBlock>("Usb").Text=="检测中"){Check("Usb","尚未连接或授权",false);retry=DateTime.Now.AddSeconds(6);}break;
   }
 }
 static void run(string action){
   if(child!=null)return;
   retry=DateTime.MaxValue;
   op=action;stopping=false;active=op=="test"||op=="vrchat"||op=="live";
   Busy(true);B("Install").Visibility=B("Address").Visibility=B("Hotspot").Visibility=Wifi?Visibility.Visible:Visibility.Collapsed;
   Text("TitleText","正在检查连接");Text("DeviceLabel",Wifi?"无线头显":"USB 头显");Text("Hint",Wifi?"请在头显打开 Neo Link。已配对设备自动发现，首次使用请插线。":"用 USB 数据线连接头显，在头显内允许 USB 调试。");
   if(op=="update"){
       Text("TitleText","更新头显应用");Text("DeviceLabel","USB 头显");
       Text("Hint","连接 USB 并允许调试。保留应用数据和已有无线配对。");
   }
   Check("Usb","检测中",false);Check("Apk","等待头显",false);say("正在检测设备…");
   try{
     var info=new ProcessStartInfo(Path.GetFullPath(@"runtime\python.exe"),"-B -u -X utf8 link.py "+(Wifi?"wifi-":"")+op);
     info.WorkingDirectory=Environment.CurrentDirectory;
     info.UseShellExecute=false;info.CreateNoWindow=true;
     info.RedirectStandardInput=true;info.RedirectStandardError=true;info.RedirectStandardOutput=true;
     info.StandardOutputEncoding=Encoding.UTF8;info.StandardErrorEncoding=Encoding.UTF8;
     var p=new Process();p.StartInfo=info;
     DataReceivedEventHandler recv=(o,e)=>{if(e.Data!=null)w.Dispatcher.BeginInvoke(new Action(()=>{if(child==p)line(e.Data);}));};
     p.OutputDataReceived+=recv;p.ErrorDataReceived+=recv;
     p.Start();child=p;p.BeginOutputReadLine();p.BeginErrorReadLine();
   }catch(Exception e){child=null;active=false;Busy(false);say("请先完整解压到可写目录。"+e.Message);}
 }
 static void tick(object o,EventArgs e){
    if(child==null){if(DateTime.Now>=retry)run("check");return;}
    if(!child.HasExited)return;
    if(stopping){say("已停止。如 SteamVR 仍在运行，请先退出再重新开始。");Text("TitleText","已停止串流");}
    else if(child.ExitCode!=0)say("程序异常退出，请打开日志查看原因。");
    child.Dispose();child=null;active=false;stopping=false;Busy(false);
    if(closing)w.Close();
 }
 static void open(string f){
  try{Process.Start("notepad.exe","\""+Path.GetFullPath(f)+"\"");}catch(Exception e){say(e.Message);}
 }
 [STAThread] public static void Main(string[] args){
   Directory.SetCurrentDirectory(AppDomain.CurrentDomain.BaseDirectory);
   if(File.Exists(@"data\link.py"))Directory.SetCurrentDirectory("data");
   else if(args.Length==0&&File.Exists(@"release\v05\NeoLink\data\link.py")){Process.Start(@"release\v05\NeoLink\NeoLink.exe");return;}
   bool first;
   using(var guard=new Mutex(true,@"Local\NeoLinkUI04",out first)){
    if(!first){MessageBox.Show("Neo Link 已经打开，请查看任务栏。");return;}
    try{
     using(var s=typeof(Neo).Assembly.GetManifestResourceStream("main.xaml"))w=(Window)XamlReader.Load(s);
     Directory.CreateDirectory("out");
     if(File.Exists(@"out\launcher.log")&&new FileInfo(@"out\launcher.log").Length>2000000)File.WriteAllText(@"out\launcher.log","");
     var eye=Find<Slider>("Eye");
     const string eyeFile=@"out\eye_cm.txt";
     int cm;
     if(File.Exists(eyeFile)&&int.TryParse(File.ReadAllText(eyeFile),out cm)&&cm>=100&&cm<=220)eye.Value=cm;
     Text("EyeLabel",eye.Value.ToString("0")+" cm");
     eye.ValueChanged+=(o,e)=>{
        string value=eye.Value.ToString("0");
        Text("EyeLabel",value+" cm");
        try{
            File.WriteAllText(eyeFile+".tmp",value);
            if(File.Exists(eyeFile))File.Replace(eyeFile+".tmp",eyeFile,null);
            else File.Move(eyeFile+".tmp",eyeFile);
        }catch(Exception){say("无法保存眼高，请确认目录可写。");}
     };
     B("ResetHeight").Click+=(o,e)=>eye.Value=165;
     Find<CheckBox>("Wifi").IsChecked=File.Exists(@"out\wifi.json");
     Find<CheckBox>("Wifi").Click+=(o,e)=>run("check");
     B("Address").Click+=(o,e)=>{
       retry=DateTime.MaxValue;
       string ip=Microsoft.VisualBasic.Interaction.InputBox("输入头显 Neo Link 等待页显示的 IPv4 地址。验证成功后自动保存，无需重新配对。","已配对头显地址","").Trim();
       if(ip.Length==0){run("check");return;}
       if(!System.Text.RegularExpressions.Regex.IsMatch(ip,@"^([0-9]{1,3}\.){3}[0-9]{1,3}$")){say("请输入完整的 IPv4 地址");return;}
       run("address-"+ip);
     };
     B("Hotspot").Click+=(o,e)=>run("hotspot");
     B("Refresh").Click+=(o,e)=>run("check");
     B("Go").Click+=(o,e)=>{if(active)stop();else run(Find<RadioButton>("Chat").IsChecked==true?"vrchat":"live");};
     B("Update").Click+=(o,e)=>run("update");
     B("Install").Click+=(o,e)=>run("install");
     B("Test").Click+=(o,e)=>run("test");
     B("Center").Click+=(o,e)=>{try{child.StandardInput.WriteLine("center");child.StandardInput.Flush();say("已请求视角归中");}catch{}};
     B("Log").Click+=(o,e)=>open(@"out\launcher.log");
     B("Help").Click+=(o,e)=>open(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"使用说明.txt"));
     B("Browse").Click+=(o,e)=>{using(var d=new Forms.FolderBrowserDialog()){
       d.Description="选择 SteamVR 文件夹（里面有 bin 文件夹）";d.ShowNewFolderButton=false;
       if(d.ShowDialog()==Forms.DialogResult.OK){
         if(!File.Exists(Path.Combine(d.SelectedPath,@"bin\win64\vrstartup.exe"))){say("此文件夹没有 SteamVR。请选择 steamapps 下的 common\\SteamVR。");return;}
         File.WriteAllText(@"out\steam.txt",d.SelectedPath);run("check");
       }
     }};
     timer=new DispatcherTimer();timer.Interval=TimeSpan.FromMilliseconds(350);timer.Tick+=tick;
     w.Closing+=(o,e)=>{if(child!=null){e.Cancel=true;closing=true;if(op!="update")stop();else say("正在等待更新完成，完成后自动关闭。");}};
     if(args.Length>0&&args[0]=="--preview"){
        if(Wifi){
            B("Install").Visibility=B("Address").Visibility=B("Hotspot").Visibility=Visibility.Visible;
            Text("DeviceLabel","无线头显");
        }
        var panel=(FrameworkElement)w.Content;panel.Measure(new Size(778,634));panel.Arrange(new Rect(0,0,778,634));panel.UpdateLayout();
        var bmp=new RenderTargetBitmap(778,634,96,96,PixelFormats.Pbgra32);
        bmp.Render((Visual)w.Content);var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using(var f=File.Create(@"out\preview.png"))enc.Save(f);return;
     }
     w.Loaded+=(o,e)=>{timer.Start();run("check");};
     new Application().Run(w);
    }catch(Exception e){if(args.Length>0)File.WriteAllText("preview-error.txt",e.ToString());else MessageBox.Show("无法启动 Neo Link，请完整解压到可写文件夹。\n"+e.Message);}
   }
 }
}

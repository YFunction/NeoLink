"""Portable Neo Link environment and device detection. Only A7110 may be installed."""
from pathlib import Path
import os,sys,re,subprocess as sp,json,winreg,shutil,threading,time,ctypes
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
OUT=ROOT/'out'
ADB=str(ROOT/'tools/adb.exe') if (ROOT/'tools/adb.exe').exists() else 'adb.exe'
FF=str(ROOT/'tools/ffmpeg.exe') if (ROOT/'tools/ffmpeg.exe').exists() else shutil.which('ffmpeg')
PKG='local.neo1.usb'
VERSION=6
def run(*cmd,timeout=10):
    r=sp.run(cmd,timeout=timeout,stdout=sp.PIPE,stderr=sp.STDOUT,creationflags=sp.CREATE_NO_WINDOW)
    s=r.stdout.decode('utf8','replace').strip()
    if r.returncode:raise RuntimeError(s[-500:])
    return s
def devices():
    lines=run(ADB,'devices','-l').splitlines()
    good=[];state='请连接 USB 数据线，唤醒头显并开启 USB 调试'
    for line in lines:
        cols=line.split()
        if len(cols)<2:continue
        if cols[1]=='unauthorized':state='请戴上头显，允许这台电脑进行 USB 调试'
        if cols[1]=='offline':state='设备离线，请唤醒头显并重新插线'
        if cols[1]=='device' and any(c in cols for c in ['product:A7110','device:PICOA7110','model:Pico_Neo']):
            good.append(cols[0])
    if len(good)>1:raise RuntimeError('检测到多台 Neo，请只保留一台连接')
    if not good:raise RuntimeError(state)
    sn=good[0]
    if run(ADB,'-s',sn,'shell','getprop','ro.product.device',timeout=6).upper() not in ('PICOA7110','A7110'):
        raise RuntimeError('型号不匹配，仅支持初代 Pico Neo A7110')
    return sn

def registry():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as k:
            return Path(winreg.QueryValueEx(k,'SteamPath')[0])
    except OSError:return Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam'
def steamvr():
    candidates=[]
    if (OUT/'steam.txt').exists():candidates.append(Path((OUT/'steam.txt').read_text(encoding='utf-8-sig').strip()))
    libs=[registry()]
    vdf=libs[0]/'steamapps/libraryfolders.vdf'
    if vdf.exists():
        libs.extend(Path(x.replace('\\\\','\\')) for x in re.findall(r'"path"\s*"([^"]+)"',vdf.read_text(encoding='utf8',errors='replace')))
    candidates.extend(l/'steamapps/common/SteamVR' for l in libs)
    try:candidates.extend(Path(r) for r in json.loads((Path(os.environ['LOCALAPPDATA'])/'openvr/openvrpaths.vrpath').read_text(encoding='utf8'))['runtime'])
    except Exception:pass
    return next((p.resolve() for p in candidates if (p/'bin/win64/vrstartup.exe').is_file() and (p/'bin/win64/openvr_api.dll').is_file()),None)
def prepare(vr):
    base=OUT
    driver=ROOT/'driver'
    if not str(ROOT).isascii():
        # SteamVR reads VR_PATHREG_OVERRIDE through an ANSI code path.
        # Keep only its own driver and isolated runtime settings under LocalAppData.
        import hashlib
        local=Path(os.environ['LOCALAPPDATA'])
        if not str(local).isascii():
            buf=ctypes.create_unicode_buffer(4096)
            if ctypes.windll.kernel32.GetShortPathNameW(str(local),buf,len(buf)):local=Path(buf.value)
        if not str(local).isascii():raise RuntimeError('SteamVR 无法读取中文路径，请将整个 NeoLink 文件夹移至英文路径')
        base=local/'NeoLink'/hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
        target=base/'driver'
        for f in ('driver.vrdrivermanifest','bin/win64/driver_neo1usb.dll'):
            (target/f).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(driver/f,target/f)
        driver=target
    cfg=base/'config'
    log=base/'log' 
    for d in (cfg,log):d.mkdir(exist_ok=True,parents=True)
    def write(p,obj):
        p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
    os.environ['VR_PATHREG_OVERRIDE']=str(base/'test.vrpath')
    write(base/'test.vrpath',dict(jsonid='vrpathreg',version=1,config=[str(cfg)],log=[str(log)],runtime=[str(vr)],external_drivers=[str(driver)]))
    # Seated-only virtual coordinate system. No physical room tracking.
    seat=cfg/'chaperone_info.vrchap'
    if not seat.exists():
        corners=[(-.5,-.5),(-.5,.5),(.5,.5),(.5,-.5)]
        walls=[[[x,0,z],[x,2.4,z],[u,2.4,v],[u,0,v]] for (x,z),(u,v) in zip(corners,corners[1:]+corners[:1])]
        write(seat,dict(jsonid='chaperone_info',version=5,universes=[dict(collision_bounds=walls,play_area=[1,1],standing=dict(translation=[0,-1.55,0],yaw=0),universeID='65421',time=time.ctime())]))
    settings=cfg/'steamvr.vrsettings' 
    if not settings.exists():
        write(settings,dict(steamvr=dict(enableHomeApp=False,forcedDriver='neo1usb',requireHmd=True),driver_vmt=dict(enable=False),driver_vrto3d=dict(enable=False)))
    # Avoid SteamVR's mismatched sky texture on the virtual display.
    # Only the isolated Neo Link compositor is affected, never a game's textures.
    prefs=json.loads(settings.read_text(encoding='utf-8-sig'))
    section=prefs.setdefault('steamvr',{})
    if section.get('showSkydome') is not False:
        section['showSkydome']=False
        write(settings,prefs)
    manifest=registry()/'config/steamapps.vrmanifest'
    if manifest.exists() and not (cfg/'appconfig.json').exists():write(cfg/'appconfig.json',dict(manifest_paths=[str(manifest.resolve())]))
def signal(key,text):
    print('@'+key+' '+str(text).replace('\r',' ').replace('\n',' '),flush=True)
def main(op):
    OUT.mkdir(exist_ok=True)
    vr=steamvr()
    signal('vr','已找到 SteamVR' if vr else '未找到 SteamVR')
    import wireless
    wifi=op.startswith('wifi-')
    op=op.removeprefix('wifi-')
    if op=='hotspot':
        signal('status','正在开启 Windows 移动热点')
        try:
            name=run('powershell.exe','-NoProfile','-NonInteractive','-File',str(ROOT/'hotspot.ps1'),timeout=22)
        except Exception as e:
            print(e,flush=True)
            raise RuntimeError('请在 Windows 设置中手动开启移动热点，再让头显连接该热点') from e
        signal('hotspot',name)
        return
    def verify(cfg,save=False):
        signal('status','正在验证无线连接  ·  '+cfg['host'])
        try:
            if save:wireless.save_verified(cfg)
            else:wireless.verify(cfg)
        except OSError as e:
            print('Wi-Fi:',e,flush=True)
            signal('offline','未连接  ·  '+cfg['host'])
            signal('apk','无线验证失败')
            if '证书' in str(e) or '配对失效' in str(e):raise RuntimeError(str(e)) from e
            if save:raise RuntimeError('无线验证失败，未覆盖旧配对。请让头显连接电脑热点后再配对') from e
            raise RuntimeError('请打开头显 Neo Link，确认已连电脑热点。若地址变更，请插线配对') from e
        signal('usb','已连接  ·  '+cfg['host'])
        signal('apk','已验证无线接收端')
    pairing=wifi and (op=='install' or not wireless.STATE.exists())
    if wifi and not pairing:
        cfg=json.loads(wireless.STATE.read_text())
        verify(cfg)
        if op=='check':
            signal('ready','已验证无线连接，可以开始串流')
            return
    else:
        if wifi:
            signal('status','首次配对请连接 USB，头显和电脑需在同一局域网')
        sn=devices()
        signal('usb','Pico Neo  ·  A7110')
        def adb(*args,timeout=10):return run(ADB,'-s',sn,*args,timeout=timeout)
        def version():
            m=re.search(r'versionCode=(\d+)',adb('shell','dumpsys','package',PKG))
            return int(m[1]) if m else 0
        old=version()
        signal('apk','已安装  0.5.1' if old==VERSION else ('可更新' if old else '首次使用将自动安装'))
        if op=='check':
            signal('ready','请连接同一 Wi-Fi，点 USB 配对' if wifi else ('可以开始串流' if vr else '可先用 USB 测试，串流游戏需要安装 SteamVR'))
            return
        if old>VERSION:raise RuntimeError('头显应用版本较新，请更新电脑端')
    if op in ('vrchat','live') and not vr:raise RuntimeError('请在 Steam 中安装 SteamVR，或选择它的安装文件夹')
    if not FF and op!='install':raise RuntimeError('缺少视频编码器，请完整解压安装包')
    if op!='install':
        kernel=ctypes.windll.kernel32
        kernel.OpenFileMappingW.restype=ctypes.c_void_p
        handle=kernel.OpenFileMappingW(4,False,'Local\\NeoUSBv1')
        if handle:kernel.CloseHandle(ctypes.c_void_p(handle))
        if handle or any(exe in run('tasklist.exe','/FI','IMAGENAME eq '+exe,'/NH').lower() for exe in ('vrserver.exe','vrmonitor.exe')):
            raise RuntimeError('请先退出旧串流和 SteamVR，再点击开始。启动器会自动打开 SteamVR')
    if (pairing or not wifi) and (old<VERSION or (not wifi and op=='install')):
        signal('status','正在安装头显应用，请保持 USB 连接')
        result=adb('install','-r',str(ROOT/'Neo1USB.apk'),timeout=90)
        if 'Success' not in result or version()!=VERSION:raise RuntimeError('安装未完成 '+result[-180:])
        signal('apk','已安装  0.5.1')
    if pairing:
        signal('status','正在通过 USB 配对，请保持头显唤醒')
        cfg=wireless.pair(adb)
        verify(cfg,save=True)
        if op=='install':
            signal('ready','无线配对已验证，请点击测试画面，出现 FPS 后即可拔线')
            return
    if op=='install':
        signal('ready','头显应用已安装，可以开始串流')
        return
    if not wifi:os.environ['NEO_SERIAL']=sn
    import stream
    if wifi:stream.WIFI=cfg
    if op=='vrchat':sys.argv.append('--vrchat')
    if op!='test':sys.argv.append('--launch')
    signal('status','正在启动 SteamVR，请稍候' if op!='test' else '正在发送双眼测试网格')
    def controls():
        try:
            while True:
                line=os.read(sys.stdin.fileno(),128).decode('ascii','ignore')
                if not line:break
                if line.strip()=='center':Path('center.flag').write_text('1')
                if line.strip()=='stop':break
        finally:stream.stop()
    threading.Thread(target=controls,daemon=True).start()
    try:stream.start('test' if op=='test' else 'live',30 if op=='test' else 36000)
    finally:
        try:
            if not wifi:adb('shell','am','force-stop',PKG,timeout=5)
        except Exception:pass
        if op!='test' and stream.LAUNCHED:
            # Ask only the monitor this session started to exit normally.
            try:
                monitor=str(vr/'bin/win64/vrmonitor.exe').replace("'","''")
                cmd="Get-Process vrmonitor -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq '"+monitor+"'} | ForEach-Object {if($_.CloseMainWindow()){$_.WaitForExit(6500)}}"
                run('powershell.exe','-NoProfile','-NonInteractive','-Command',cmd,timeout=9)
            except Exception:pass
    signal('ready','测试结束' if op=='test' else '已停止串流')
if __name__=='__main__':
    sys.modules['link']=sys.modules[__name__]
    try:main(sys.argv[1])
    except sp.TimeoutExpired:signal('error','连接超时，请唤醒头显，检查调试授权后重试')
    except Exception as e:
        msg=str(e)
        if 'UPDATE_INCOMPATIBLE' in msg:msg='签名不一致，请先备份并手动卸载旧版 Neo Link'
        signal('error',msg or '操作未完成，请检查日志')

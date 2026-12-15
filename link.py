"""Portable Neo Link environment and device detection. Only A7110 may be installed."""
from pathlib import Path
import os,sys,re,subprocess as sp,json,winreg,shutil,threading,time,ctypes
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
OUT=ROOT/'out'
ADB=str(ROOT/'tools/adb.exe') if (ROOT/'tools/adb.exe').exists() else 'adb.exe'
FF=str(ROOT/'tools/ffmpeg.exe') if (ROOT/'tools/ffmpeg.exe').exists() else shutil.which('ffmpeg')
PKG='local.neo1.usb'
def bundled():
    try:
        data=json.loads((ROOT/'receiver.json').read_text(encoding='ascii'))
        if int(data['code'])>0 and data['name'] and len(data['sha256'])==64:
            return int(data['code']),data['name'],data['sha256']
    except (OSError,ValueError,KeyError,TypeError):pass
    raise RuntimeError('缺少有效的应用版本信息，请重新完整解压电脑端')

def installed(adb):
    info=adb('shell','dumpsys','package',PKG)
    code=re.search(r'\bversionCode=(\d+)',info)
    name=re.search(r'\bversionName=([0-9A-Za-z.+-]+)',info)
    if code:return int(code[1]),name[1] if name else '#'+code[1]
    if 'package:'+PKG in adb('shell','pm','list','packages',PKG).splitlines():raise RuntimeError('无法确认头显应用版本，请重新检测')
    return 0,'未安装'

def describe(current,target):
    if not current:return '旧版 · 插线检查更新'
    code,name=current
    if not code:return '未安装 · '+target[1]
    if code>target[0]:return '头显较新 '+name
    if code==target[0]:return '已安装 '+name
    return name+' → '+target[1]

def upgrade(adb,current,target):
    import hashlib
    code,name,digest=target
    if current[0]>code:raise RuntimeError('头显应用版本较新，请更新电脑端')
    if current[0]==code:return False
    apk=ROOT/'Neo1USB.apk'
    if not apk.is_file() or hashlib.sha256(apk.read_bytes()).hexdigest()!=digest:
        raise RuntimeError('内置 APK 缺失或校验失败，请重新完整解压电脑端')
    signal('status','正在安装 '+name+'，请勿拔线或关闭程序')
    try:
        result=adb('install','-r',str(apk),timeout=120)
    except RuntimeError as exc:
        if 'INSUFFICIENT_STORAGE' in str(exc):raise RuntimeError('头显空间不足，请清理空间后重试') from exc
        if 'UPDATE_INCOMPATIBLE' in str(exc):raise RuntimeError('签名不一致，已保留旧版。请使用原发布者的安装包') from exc
        raise
    if 'Success' not in result or installed(adb)!=(code,name):
        raise RuntimeError('未能确认安装结果，请保持连接并重新检测')
    signal('apk','已安装 '+name)
    return True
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
def migrate_floor(seat):
    # SteamVR rounds the old -1.55 offset and may copy it to seated.
    doc=json.loads(seat.read_text(encoding='utf-8-sig'))
    changed=False
    for u in doc.get('universes',[]):
        if str(u.get('universeID'))!='65421':continue
        for key in ('standing','seated'):
            pos=u.get(key,{}).get('translation')
            if isinstance(pos,list) and len(pos)==3 and isinstance(pos[1],(int,float)) and abs(pos[1]+1.55)<.0001:
                pos[1]=0
                changed=True
    if changed:
        tmp=seat.with_suffix('.tmp')
        tmp.write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf8')
        tmp.replace(seat)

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
        write(seat,dict(jsonid='chaperone_info',version=5,universes=[dict(collision_bounds=walls,play_area=[1,1],standing=dict(translation=[0,0,0],yaw=0),seated=dict(translation=[0,0,0],yaw=0),universeID='65421',time=time.ctime())]))
    else:migrate_floor(seat)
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
    target=bundled()
    if op=='update':
        signal('status','请插入 USB 数据线，正在检查头显应用')
        sn=devices()
        signal('usb','Pico Neo  ·  A7110')
        def usb(*args,timeout=10):return run(ADB,'-s',sn,*args,timeout=timeout)
        current=installed(usb)
        signal('apk',describe(current,target))
        kernel=ctypes.windll.kernel32
        kernel.OpenFileMappingW.restype=ctypes.c_void_p
        handle=kernel.OpenFileMappingW(4,False,'Local\\NeoUSBv1')
        if handle:
            kernel.CloseHandle(ctypes.c_void_p(handle))
            raise RuntimeError('请先停止串流再更新头显应用')
        changed=upgrade(usb,current,target)
        msg=('已更新至 ' if current[0] else '已安装 ')+target[1] if changed else '已是最新版本 '+target[1]
        if changed and wifi and wireless.STATE.exists():
            try:usb('shell','am','start','-n',PKG+'/.Main','--ez','wifi','true')
            except (RuntimeError,sp.TimeoutExpired):msg+='，请手动打开头显应用'
        signal('updated',msg)
        return
    manual=op.removeprefix('address-') if wifi and op.startswith('address-') else None
    if manual is not None:
        if not wireless.STATE.exists():raise RuntimeError('首次使用请先通过 USB 配对')
        op='check'
    def verify(cfg,save=False):
        signal('status','正在验证地址' if manual else '正在查找已配对头显并验证连接')
        try:
            version=wireless.save_verified(cfg) if save else wireless.resolve(cfg,manual)
        except OSError as e:
            print('Wi-Fi:',e,flush=True)
            signal('offline','未找到头显' if not manual else '地址未通过验证')
            signal('apk','无线验证失败')
            if manual:raise RuntimeError('地址验证失败，已保留原配对。请核对头显 IP 和网络') from e
            if save:raise RuntimeError('无线验证失败，未覆盖旧配对。请让头显连接电脑热点后再配对') from e
            raise RuntimeError('未找到已配对头显。请打开头显应用并连接同一局域网，或点输入 IP') from e
        signal('usb','已连接  ·  '+cfg['host'])
        signal('apk',describe(version,target))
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
        current=installed(adb)
        signal('apk',describe(current,target))
        if op=='check':
            signal('ready','请连接同一 Wi-Fi，点 USB 配对' if wifi else ('可以开始串流' if vr else '可先用 USB 测试，串流游戏需要安装 SteamVR'))
            return
        if current[0]>target[0]:raise RuntimeError('头显应用版本较新，请更新电脑端')
    if op in ('vrchat','live') and not vr:raise RuntimeError('请在 Steam 中安装 SteamVR，或选择它的安装文件夹')
    if not FF and op!='install':raise RuntimeError('缺少视频编码器，请完整解压安装包')
    if op!='install':
        kernel=ctypes.windll.kernel32
        kernel.OpenFileMappingW.restype=ctypes.c_void_p
        handle=kernel.OpenFileMappingW(4,False,'Local\\NeoUSBv1')
        if handle:kernel.CloseHandle(ctypes.c_void_p(handle))
        if handle or any(exe in run('tasklist.exe','/FI','IMAGENAME eq '+exe,'/NH').lower() for exe in ('vrserver.exe','vrmonitor.exe')):
            raise RuntimeError('请先退出旧串流和 SteamVR，再点击开始。启动器会自动打开 SteamVR')
    if pairing or not wifi:upgrade(adb,current,target)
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

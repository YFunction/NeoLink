import struct,socket,subprocess as sp,threading,time,mmap,sys,re,math,os,pathlib,ctypes
os.chdir(pathlib.Path(__file__).parent)
import link,wireless
WIFI=None
ff=link.FF
vr=(link.steamvr() or pathlib.Path('.'))/'bin/win64'
serial=os.environ.get('NEO_SERIAL')
STOP=threading.Event()
LAUNCHED=False
ENCODER=None
VIDEO=None
def stop():
    STOP.set()
    try:
        if VIDEO:VIDEO.shutdown(socket.SHUT_RDWR)
    except OSError:pass
    if ENCODER and ENCODER.poll() is None:ENCODER.terminate()

W,H=1728,960
size=W*H*4
name='Local\\NeoUSBv1'
CTRL_BYTES=256
CTRL_OFF=64+size
HEAD_Y=1.65
def read_height():
    try:
        cm=int(pathlib.Path('out/eye_cm.txt').read_text(encoding='utf-8-sig'))
        if 100<=cm<=220:return cm
    except (ValueError,OSError):pass
    return 165

def set_height(mm,cm):
    global HEAD_Y
    HEAD_Y=cm/100.
    viz.S['eye']=HEAD_Y
    struct.pack_into('<I',mm,36,cm)
BASE=[None]
HMD_RAW=[None]
import viz
import optical
from vrchat_pad import VivePad
LOG=[None]
T0=time.monotonic()
def log_row(i,qr,q,p,k7,conn,pr):
    f=LOG[0]
    if f is None:return
    try:
        f.write('%.3f,%d,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.4f,%.4f,%.4f,%d,%d,%.5f,%.5f,%.5f\n'
                %(time.monotonic()-T0,i,*qr,*q,p[0],p[1],p[2],k7,conn,*pr))
    except Exception:pass
def qconj(q):return (q[0],-q[1],-q[2],-q[3])
def qnorm(q):
    n=math.sqrt(sum(x*x for x in q))
    return tuple(x/n for x in q) if n>1e-9 else (1.0,0.0,0.0,0.0)
def qaxis(q):
    v=q[:3];n=math.sqrt(sum(x*x for x in v))
    return tuple(x/n for x in v) if n>1e-9 else (0.0,0.0,1.0)
def q_from_mat(M):
    t=M[0][0]+M[1][1]+M[2][2]
    if t>0:
        s=math.sqrt(t+1)*2;w=.25*s;x=(M[2][1]-M[1][2])/s;y=(M[0][2]-M[2][0])/s;z=(M[1][0]-M[0][1])/s
    elif M[0][0]>M[1][1] and M[0][0]>M[2][2]:
        s=math.sqrt(1+M[0][0]-M[1][1]-M[2][2])*2;w=(M[2][1]-M[1][2])/s;x=.25*s;y=(M[0][1]+M[1][0])/s;z=(M[0][2]+M[2][0])/s
    elif M[1][1]>M[2][2]:
        s=math.sqrt(1+M[1][1]-M[0][0]-M[2][2])*2;w=(M[0][2]-M[2][0])/s;x=(M[0][1]+M[1][0])/s;y=.25*s;z=(M[1][2]+M[2][1])/s
    else:
        s=math.sqrt(1+M[2][2]-M[0][0]-M[1][1])*2;w=(M[1][0]-M[0][1])/s;x=(M[0][2]+M[2][0])/s;y=(M[1][2]+M[2][1])/s;z=.25*s
    return qnorm((x,y,z,w))
def adb(*args):
    return sp.check_output([link.ADB,'-s',serial,*args],timeout=8,creationflags=sp.CREATE_NO_WINDOW,
                           stderr=sp.DEVNULL).decode(errors='replace').strip()
def qmul(a,b):
    aw,ax,ay,az=a;bw,bx,by,bz=b
    return (aw*bw-ax*bx-ay*by-az*bz,
            aw*bx+ax*bw+ay*bz-az*by,
            aw*by-ax*bz+ay*bw+az*bx,
            aw*bz+ax*by-ay*bx+az*bw)
def qrot(q,v):
    w,x,y,z=q
    tx=2*(y*v[2]-z*v[1]);ty=2*(z*v[0]-x*v[2]);tz=2*(x*v[1]-y*v[0])
    return (v[0]+w*tx+(y*tz-z*ty),v[1]+w*ty+(z*tx-x*tz),v[2]+w*tz+(x*ty-y*tx))
def put_ctrl(mm,i,conn,q,pos,keys,grip):
    o=CTRL_OFF+128*i
    s=(struct.unpack_from('<I',mm,o)[0]+1)|1
    struct.pack_into('<I',mm,o,s)
    struct.pack_into('<i4f3f10iiI',mm,o+4,conn,*q,*pos,*keys,grip,
                     ctypes.windll.kernel32.GetTickCount()&0xffffffff)
    struct.pack_into('<I',mm,o,s+1)
class HandPosition:
    """Bounded relative SDK motion in metres. Never rotate hands with the HMD."""
    def __init__(self,i):
        self.i=i
        self.reset()

    @property
    def home(self):
        return (-.24 if self.i==0 else .24,HEAD_Y-.38,-.32)

    def reset(self):
        self.origin=self.reference=None
        self.moved_at=None
        self.delta=(0.,0.,0.)

    def update(self,raw,q=None,now=None):
        # The service may move a resting wand by >0.7 m. Freeze it when
        # orientation noise stays below 0.25 deg for 250 ms.
        if q is not None:
            if self.reference is None or abs(sum(a*b for a,b in zip(q,self.reference)))<.99999762:
                self.reference=q
                self.moved_at=now
            if now-self.moved_at>.25:
                return self.position()
        if not .035<math.hypot(*raw)<1.5:
            return self.position()
        if self.origin is None:
            self.origin=raw
        target=tuple(r-o for r,o in zip(raw,self.origin))
        distance=math.dist(target,self.delta)
        # Never accumulate rejected steps into the calibration origin.
        if .006<distance<=.20 and math.hypot(*target)<.48:
            gain=min(1.,.22+distance*12.,.105/distance)
            self.delta=tuple(d+gain*(t-d) for d,t in zip(self.delta,target))
        return self.position()

    def position(self):
        return tuple(h+d for h,d in zip(self.home,self.delta))


def arm_position(home,q):
    # Stable seated elbow, with a short effective lever for wrist motion.
    # Neutral grip is at home. Rolling around the pointing axis has no effect.
    x,y,z=qrot(q,(0.,0.,-.18))
    return (home[0]+x,home[1]+y,home[2]+z+.18)


class Controllers:
    def __init__(self,sdk_position=False,bus=None):
        self.bus=bus
        self.optics=[optical.Optical(), optical.Optical()]
        self.sdk_position=sdk_position
        self.pads=[VivePad(),VivePad()] if "--vrchat" in sys.argv else None
        self.hands=[HandPosition(i) for i in range(2)]
        self.hold=[None,None]
        self.armed=[True,True]
        self.connected=[False,False]

    def frame(self,pkt,now):
        data=[]
        calibrate=False
        for i in range(2):
            v=struct.unpack_from('!i4f3f10ii',pkt,4+76*i)
            conn,x,y,z,w=v[:5]
            pr,keys,grip=v[5:8],v[8:18],v[18]
            # Pico wire order XYZW -> internal and OpenVR WXYZ.
            # The service reports a placeholder before the first tracked pose.
            placeholder=abs(w)==1 and x==y==z==0 and math.hypot(*pr)<.035
            ok=conn==1 and not placeholder and .7<math.hypot(w,x,y,z)<1.3
            qr=qnorm((w,x,y,z)) if ok else (1.,0.,0.,0.)
            if not ok:
                keys=(128,128)+(0,)*8
                grip=0
            if not ok or not self.connected[i]:
                self.hands[i].reset()
                self.optics[i].reset()
            self.connected[i]=ok
            viz.S['conn'][i]=int(ok)
            viz.S['raw'][i]=list(qr)
            data.append((int(ok),qr,pr,keys,grip))
            if ok and keys[7]>170:
                if self.hold[i] is None:self.hold[i]=now
                elif self.armed[i] and now-self.hold[i]>=2.0:
                    calibrate=True
                    self.armed[i]=False
            else:
                self.hold[i]=None
                self.armed[i]=True
        if calibrate:
            pathlib.Path('center.flag').write_text('1')
            n=viz.zero_body_all()
            for hand in self.hands:hand.reset()
            for tracker in self.optics:tracker.reset()
            print('calibrated view + %d controller(s)'%n,flush=True)
        result=[]
        for i,(conn,qr,pr,keys,grip) in enumerate(data):
            q=viz.map_ctrl(i,qr) if conn else (1.,0.,0.,0.)
            hand=self.hands[i]
            pos=hand.home
            if conn:
                pos=hand.update(pr,qr,now) if self.sdk_position else arm_position(hand.home,q)
                if self.bus is not None and not self.sdk_position:
                    pos=self.optics[i].step(pos,hand.home,optical.read(self.bus,i,now),now)
            p=viz.map_pos(i,pos)
            if self.pads:
                if conn:
                    keys,grip=self.pads[i].map(i,keys,grip,now,sum(self.connected)==1)
                else:self.pads[i].reset()
            viz.set_state(i,conn,qr,pr,keys,grip,q,p)
            log_row(i,qr,q,p,keys[7],conn,pr)
            result.append((i,conn,q,p,keys,grip))
        return result


def ctrl(sock,mm,gen):
    buf=b''
    try:bus=optical.shared()
    except OSError:bus=None
    tracker=Controllers(sdk_position='--sdk-position' in sys.argv,bus=bus)
    try:
        sock.settimeout(1.0)
        while GEN[0]==gen:
            d=sock.recv(4096)
            if not d or GEN[0]!=gen:return
            buf+=d
            while len(buf)>=156:
                pkt,buf=buf[:156],buf[156:]
                if struct.unpack_from('!I',pkt)[0]!=0x4e43544c:continue
                for state in tracker.frame(pkt,time.monotonic()):
                    put_ctrl(mm,*state)
    except Exception as e:
        if not STOP.is_set():print('ctrl link ended:',e,flush=True)
    finally:
        if bus is not None:bus.close()
        if GEN[0]==gen:
            for i,h in enumerate(tracker.hands):
                put_ctrl(mm,i,0,(1.,0.,0.,0.),h.home,(128,128)+(0,)*8,0)
GEN=[0]
MIRROR=[None]
def ctrl_loop(cport,mm,gen):
    """Keep a controller link alive across adb/USB hiccups.

    The app's LocalServerSocket accepts one client at a time and goes back to
    accept() when a client disappears, so we can simply reconnect to the same
    forwarded port instead of tearing the whole stream down.
    """
    while GEN[0]==gen:
        s=None
        for _ in range(50):
            if GEN[0]!=gen:return
            try:
                s=socket.create_connection(('127.0.0.1',int(cport)),timeout=6);break
            except OSError:
                time.sleep(.2)
        if s is None:
            print('controller socket unavailable, retrying',flush=True)
            time.sleep(1.0);continue
        try:
            s.settimeout(None);s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            ctrl(s,mm,gen)
        except Exception as e:
            print('ctrl loop:',e,flush=True)
        try:s.close()
        except Exception:pass
        if GEN[0]!=gen:return
        if STOP.is_set():return
        print('controller link lost, reconnecting',flush=True)
        time.sleep(1.0)
def pose(sock,mm):
    next_height=0.
    f=sock.makefile('rb')
    last=time.monotonic()
    prev=0;q=(0,0,0,0)
    while True:
        try:data=f.read(32)
        except OSError:return
        if len(data)!=32:return
        tag,sensor,n,rot,w,x,y,z=struct.unpack('!4I4f',data)
        if tag!=0x504f5345:return
        if sensor and math.isfinite(w+x+y+z):
            HMD_RAW[0]=(w,x,y,z)
            viz.set_hmd((w,x,y,z))
            if BASE[0] is None or os.path.exists('center.flag'):
                BASE[0]=(w,-x,-y,-z)
                if os.path.exists('center.flag'):os.unlink('center.flag')
            a,b,c,d=BASE[0]
            q=(a*w-b*x-c*y-d*z,a*x+b*w+c*z-d*y,a*y-b*z+c*w+d*x,a*z+b*y-c*x+d*w)
            if rot==2:q=(q[0],-q[1],-q[2],q[3])
            mm[16:32]=struct.pack('<4f',*q)
            mm[32:36]=struct.pack('<I',ctypes.windll.kernel32.GetTickCount()&0xffffffff)
        t=time.monotonic()
        if t>=next_height:
            next_height=t+.2
            cm=read_height()
            if cm!=round(HEAD_Y*100):set_height(mm,cm)
        if t-last>=2:
            print('displayed',n,'fps',round((n-prev)/(t-last),1),'sensor',sensor,'q',tuple(round(i,3) for i in q), 'VR',struct.unpack_from('<4I',mm),flush=True)
            if n>prev:link.signal('fps','%.1f'%((n-prev)/(t-last)))
            else:link.signal('status','等待头显显示视频，请保持佩戴')
            prev=n;last=t
def feed(proc,mm):
    seq=0;sent=0;t0=time.monotonic();deadline=t0
    try:
        while proc.poll() is None:
            n=struct.unpack_from('<I',mm)[0]
            if not n or n==seq or n&1:
                time.sleep(.001);continue
            now=time.monotonic()
            if now<deadline:
                time.sleep(min(deadline-now,.002));continue
            frame=mm[64:64+size]
            if struct.unpack_from('<I',mm)[0]!=n:continue
            seq=n
            mv=memoryview(frame)
            while mv:
                if proc.poll() is not None:return
                mv=mv[proc.stdin.write(mv):]
            sent+=1
            deadline=max(deadline+1/60,now)
            if now-t0>=2:
                print('feed %.1f fps'%(sent/(now-t0)),flush=True)
                sent=0;t0=now
    except (OSError,ValueError) as e:
        if not STOP.is_set():print('feed stopped:',e,flush=True)
def ff_cmd(mode,pattern):
    if mode=='test':
        src=['-re','-f','lavfi','-i','color=c=0x092236:s=864x960:r=60,drawgrid=w=96:h=96:t=2:c=0x246176,drawbox=x=390:y=438:w=84:h=84:color=0x62f4d1:t=5,split[l][r];[l]drawbox=x=295:y=318:w=100:h=9:color=cyan:t=fill[a];[r]drawbox=x=469:y=318:w=100:h=9:color=orange:t=fill[b];[a][b]hstack']
    elif mode=='pattern':
        src=['-re','-loop','1','-framerate','60','-i',pattern]
    else:
        src=['-f','rawvideo','-pix_fmt','bgra','-s','1728x960','-r','60','-i','-']
    # Pico Neo 1 panel is mounted upside down: rotate 180 before encoding.
    vf=[] if '--noflip' in sys.argv else ['-vf','hflip,vflip']
    return [ff,'-loglevel','error']+src+vf+['-pix_fmt','yuv420p','-c:v','libx264','-preset',
            'ultrafast','-tune','zerolatency','-b:v',('9M' if WIFI else '14M'),'-g','60','-x264-params',
            'aud=1:repeat-headers=1','-f','h264','-']
def adb_dev():
    try:return adb('get-state')=='device'
    except Exception:return False
def wait_device(deadline):
    if WIFI:return True
    while not STOP.is_set() and time.monotonic()<deadline:
        if adb_dev():return True
        link.signal('status','连接中断，请唤醒头显或重新插线')
        STOP.wait(2)
    return False
def launch_app():
    # No -W: waiting for the activity to become visible hangs forever while the
    # headset screen is off (its adbd suspends with the display).
    try:adb('shell','am','force-stop','local.neo1.usb')
    except Exception as e:print('force-stop slow: %s'%e,flush=True)
    try:adb('shell','am','start','-n','local.neo1.usb/.Main','--ez','wifi','false','--ez','vrchat','true' if '--vrchat' in sys.argv else 'false')
    except Exception as e:print('am start slow: %s'%e,flush=True)
    time.sleep(1.0)
def ensure_steamvr(mm,deadline,tries=150):
    """Start SteamVR once; no-op when the compositor is already feeding frames."""
    os.environ['PATH']=str(vr)+';'+os.environ.get('PATH','')
    global LAUNCHED
    for _ in range(tries):
        if STOP.is_set():return False
        if struct.unpack_from('<I',mm,8)[0]>0:return True
        if _==0:
            sp.Popen([str(vr/'vrstartup.exe')],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            LAUNCHED=True
        time.sleep(0.1)
    return struct.unpack_from('<I',mm,8)[0]>0
def ensure_mirror():
    m=MIRROR[0]
    if m is None or m.poll() is not None:
        MIRROR[0]=sp.Popen(['out/mirror.exe'],creationflags=sp.CREATE_NO_WINDOW)
    return MIRROR[0]
def pump(sock,proc,deadline):
    buf=b'';tx=0;chunks=0;t0=time.monotonic()
    while time.monotonic()<deadline:
        chunk=proc.stdout.read(16384)
        if not chunk:raise RuntimeError('encoder stopped')
        buf+=chunk
        while (i:=buf.find(b'\0\0\0\1\x09',5))>0:
            d=struct.pack('!I',i)+buf[:i]
            sock.sendall(d);tx+=len(d);chunks+=1;buf=buf[i:]
        if len(buf)>1048576:raise ValueError('invalid H264')
        t=time.monotonic()
        if t-t0>=2:
            print('tx %.0f KB/s  %.1f frames/s  avg %d B'%(tx/1024/(t-t0),chunks/(t-t0),tx/max(chunks,1)),flush=True)
            tx=0;chunks=0;t0=t
def link_session(mm,deadline,mode,pattern):
    """One connected session: app -> forwards -> sockets -> encoder -> pump.

    Returns when the deadline passes. Raises when the link breaks so the
    supervisor can tear down and try again.
    """
    global VIDEO,ENCODER
    if STOP.is_set():return
    gen=GEN[0]
    sock=proc=port=cport=pad=poses=rx=pad_rx=None
    try:
        if WIFI:
            link.signal('status','正在连接 Wi-Fi  ·  '+WIFI['host'])
            try:
                try:sock=wireless.connect(WIFI,1)
                except OSError:
                    if STOP.is_set():return
                    link.signal('status','正在重新查找已配对头显')
                    wireless.resolve(WIFI,stale=True)
                    link.signal('usb','已连接  ·  '+WIFI['host'])
                    sock=wireless.connect(WIFI,1)
                poses=wireless.connect(WIFI,2)
                pad=wireless.connect(WIFI,3)
            except OSError as e:
                print('Wi-Fi:',e,flush=True)
                raise RuntimeError('无线连接失败，请打开头显端。若网络隔离，请改用电脑热点后插线配对') from e
        else:
            launch_app()
            if STOP.is_set():return
            port=adb('forward','tcp:0','localabstract:neo1usb.v1')
            cport=adb('forward','tcp:0','localabstract:neo1usb.ctrl')
            sock=socket.create_connection(('127.0.0.1',int(port)),timeout=6)
        VIDEO=sock
        sock.settimeout(6);sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        sock.sendall(struct.pack('!4sII',b'NEO1',W,H))
        rx=threading.Thread(target=pose,args=(poses or sock,mm),daemon=True);rx.start()
        if WIFI:
            pad_rx=threading.Thread(target=ctrl,args=(pad,mm,gen),daemon=True);pad_rx.start()
        else:
            ok=False
            for _ in range(50):
                try:
                    t=socket.create_connection(('127.0.0.1',int(cport)),timeout=6);t.close();ok=True;break
                except OSError:
                    if not rx.is_alive():break
                    time.sleep(.1)
            if ok:
                threading.Thread(target=ctrl_loop,args=(cport,mm,gen),daemon=True).start()
            else:
                print('controller socket not available',flush=True)
        proc=ENCODER=sp.Popen(ff_cmd(mode,pattern),creationflags=sp.CREATE_NO_WINDOW,stdin=sp.PIPE,stdout=sp.PIPE,bufsize=0)
        if mode=='live':
            threading.Thread(target=feed,args=(proc,mm),daemon=True).start()
        # Watchdog: a dead video link leaves ffmpeg with nothing to encode, so
        # pump() would block in read() forever and the supervisor would never
        # retry.  Killing the encoder unblocks it.
        def watch():
            while time.monotonic()<deadline:
                if proc.poll() is not None:return
                if STOP.is_set() or not rx.is_alive() or (pad_rx and not pad_rx.is_alive()) or (mode=="live" and MIRROR[0] and MIRROR[0].poll() is not None):break
                time.sleep(0.25)
            if proc.poll() is None:
                print('watchdog: stopping encoder',flush=True)
                proc.terminate()
        threading.Thread(target=watch,daemon=True).start()
        pump(sock,proc,deadline)
    finally:
        VIDEO=ENCODER=None
        if proc and proc.poll() is None:proc.terminate()
        for ch in (sock,poses,pad):
            if ch:
                try:ch.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                ch.close()
        if WIFI:
            if pad_rx:pad_rx.join(1.2)
            if rx:rx.join(1)

        for p in (port,cport):
            if not p:continue
            try:adb('forward','--remove','tcp:'+p)
            except Exception:pass
def start(mode,seconds,pattern=None):
    global serial
    if not WIFI and not serial:serial=link.devices()
    if '--launch' in sys.argv:
        if not (vr/'vrstartup.exe').exists():raise RuntimeError('SteamVR not found')
        link.prepare(vr.parent.parent)
    viz.load_cfg()
    if '--viz' in sys.argv:
        viz.start()
        if "--vrchat" in sys.argv: print("VRChat Vive mapping active",flush=True)
        try:
            LOG[0]=open('out/vrchat_motion.csv' if '--vrchat' in sys.argv else 'out/ctrl_motion_v3.csv','w',buffering=1)
            LOG[0].write('t,hand,rw,rx,ry,rz,mw,mx,my,mz,px,py,pz,trig,conn,sdk_x,sdk_y,sdk_z\n')
        except Exception as e:
            print('log unavailable:',e,flush=True)
    deadline=time.monotonic()+seconds
    try:
        mm=mmap.mmap(-1,64+size+CTRL_BYTES,tagname=name)
        mm[:64]=bytes(64);mm[16:20]=struct.pack('<f',1)
        mm[CTRL_OFF:CTRL_OFF+CTRL_BYTES]=bytes(CTRL_BYTES)
        set_height(mm,read_height())
        if mode!='live':
            # Test/pattern runs never need reconnection: one shot is enough.
            if not wait_device(deadline):
                print('no headset',flush=True);return
            if '--launch' in sys.argv:
                if not ensure_steamvr(mm,deadline):
                    print('SteamVR did not start',flush=True);return
                ensure_mirror()
            try:link_session(mm,deadline,mode,pattern)
            except Exception:
                if not STOP.is_set() and time.monotonic()<deadline:raise
            return
        backoff=1.0
        while not STOP.is_set() and time.monotonic()<deadline:
            if not wait_device(deadline):
                print('gave up waiting for the headset',flush=True);break
            GEN[0]+=1
            try:
                if '--launch' in sys.argv:
                    if not ensure_steamvr(mm,deadline):
                        raise RuntimeError('SteamVR did not start; check out/log/vrserver.txt')
                    ensure_mirror()
                link_session(mm,deadline,mode,pattern)
                print('link closed, reconnecting',flush=True)
                backoff=1.0
            except Exception as e:
                if STOP.is_set():break
                print('session failed: %s'%e,flush=True)
                if 'SteamVR did not start' in str(e):raise RuntimeError('SteamVR 启动失败，请退出 SteamVR，检查驱动或换英文目录后重试')
                if not STOP.is_set():link.signal('status','无线中断，正在重试。请检查网络和头显应用' if WIFI else '串流中断，正在重试。请检查 USB 和 SteamVR')
                STOP.wait(backoff)
                backoff=min(backoff*2,10.0)
    except KeyboardInterrupt:
        print('interrupted',flush=True)
    finally:
        stop()
        if LOG[0]:
            try:LOG[0].close()
            except Exception:pass
            LOG[0]=None
        if MIRROR[0] and MIRROR[0].poll() is None:MIRROR[0].terminate()
if __name__=='__main__':
    a=sys.argv
    pattern=a[a.index('--pattern')+1] if '--pattern' in a else None
    mode='pattern' if pattern else ('test' if '--test' in a else 'live')
    start(mode,int(next((x for x in a if x.isdigit()),'36000')),pattern)


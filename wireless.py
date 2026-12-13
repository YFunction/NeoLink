"""USB bootstrap, then direct TLS connections to the paired headset."""
import ctypes, ipaddress, secrets, select
import socket, ssl, hashlib, hmac, json, re, time, sys
from pathlib import Path

STATE=Path('out/wifi.json')

def pair(adb):
    route=adb('shell','ip','-4','addr','show','wlan0')
    ip=re.search(r'inet ([\d.]+)/',route)
    if not ip:raise RuntimeError('请先让头显和电脑连接同一 Wi-Fi，再重新配对')
    adb('shell','am','force-stop','local.neo1.usb')
    adb('shell','am','start','-n','local.neo1.usb/.Main','--ez','wifi','true','--ez','pair','true')
    port=adb('forward','tcp:0','localabstract:neo1usb.pair')
    try:
        for _ in range(50):
            try:
                with socket.create_connection(('127.0.0.1',int(port)),2) as s, s.makefile('rb') as f:
                    data=f.read(64)
                if len(data)==64:
                    cfg=dict(host=ip[1],pin=data[:32].hex(),token=data[32:].hex())
                    return cfg
            except OSError:pass
            time.sleep(.25)
        raise RuntimeError('USB 配对失败，请唤醒头显后重试')
    finally:adb('forward','--remove','tcp:'+port)

def connect(cfg,role):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # Trust only the exact certificate obtained via physical USB.
    ctx.check_hostname=False
    ctx.verify_mode=ssl.CERT_NONE
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    raw=socket.create_connection((cfg['host'],48471),3)
    try:
        s=ctx.wrap_socket(raw)
        if not hmac.compare_digest(hashlib.sha256(s.getpeercert(True)).hexdigest(),cfg['pin']):
            raise OSError('头显证书不匹配，请通过 USB 重新配对')
        s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        s.sendall(bytes.fromhex(cfg['token'])+bytes([role])+ (bytes(['--vrchat' in sys.argv]) if role==1 else b''))
        if s.recv(1)!=bytes([role]):raise OSError('配对失效，请重新配对')
        s.settimeout(6)
        return s
    except Exception:
        raw.close()
        if 's' in locals():s.close()
        raise


def verify(cfg):
    with connect(cfg,0) as s:
        # Older receivers close immediately after the one-byte acknowledgement.
        s.settimeout(.6)
        try:
            with s.makefile('rb') as f:
                header=f.read(6)
                if len(header)!=6:return None
                code=int.from_bytes(header[:4],'big')
                size=int.from_bytes(header[4:],'big')
                if not 0<size<=32:return None
                name=f.read(size)
                if code and len(name)==size and re.fullmatch(rb'[0-9A-Za-z.+-]+',name):
                    return code,name.decode('ascii')
        except OSError:return None

def save_verified(cfg):
    version=verify(cfg)
    _save(cfg)
    return version

def _save(cfg):
    temp=STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(cfg))
    temp.replace(STATE)

PORT=48472

def broadcasts():
    """Get IPv4 subnet broadcasts, including the Windows mobile hotspot."""
    targets=set()
    if sys.platform=='win32':
        size=ctypes.c_ulong()
        get=ctypes.windll.iphlpapi.GetIpAddrTable
        get(None,ctypes.byref(size),False)
        buf=ctypes.create_string_buffer(size.value)
        if not get(buf,ctypes.byref(size),False):
            # MIB_IPADDRTABLE: count then 24-byte MIB_IPADDRROW entries.
            for i in range(int.from_bytes(buf[:4],'little')):
                pos=4+24*i
                ip=ipaddress.IPv4Address(buf[pos:pos+4])
                mask=ipaddress.IPv4Address(buf[pos+8:pos+12])
                if ip.is_loopback or ip.is_link_local or ip.is_unspecified:continue
                try:net=ipaddress.IPv4Network((str(ip),str(mask)),strict=False)
                except ValueError:continue
                if 0<net.prefixlen<31:
                    targets.add((str(ip),str(net.broadcast_address)))
    return targets or {('0.0.0.0','255.255.255.255')}

def packet(key,kind,nonce):
    msg=kind+nonce
    return msg+hmac.digest(key,msg,'sha256')

def discover(cfg,targets=None,timeout=1.5,port=PORT):
    key=bytes.fromhex(cfg['token'])
    nonce=secrets.token_bytes(16)
    query=packet(key,b'NLQ1',nonce)
    expected=packet(key,b'NLR1',nonce)
    sockets={}
    try:
        for local,dest in broadcasts() if targets is None else targets:
            s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
                s.bind((local,0))
                sockets[s]=(dest,port)
            except OSError:s.close()
        end=time.monotonic()+timeout
        next_send=0
        while sockets and time.monotonic()<end:
            now=time.monotonic()
            if now>=next_send:
                for s,dest in sockets.items():
                    try:s.sendto(query,dest)
                    except OSError:pass
                next_send=now+.45
            ready,_,_=select.select(list(sockets),[],[],max(0,min(next_send,end)-now))
            for s in ready:
                try:data,(ip,src)=s.recvfrom(53)
                except OSError:continue
                if src==port and hmac.compare_digest(data,expected):return ip
    finally:
        for s in sockets:s.close()
    return None

def resolve(cfg,manual=None,stale=False):
    """Commit an address change only after the pinned TLS endpoint authenticates."""
    if manual is not None:
        try:addr=ipaddress.IPv4Address(manual)
        except ValueError:raise ValueError('请输入头显显示的完整 IPv4 地址') from None
        if addr.is_multicast or addr.is_loopback or addr.is_unspecified or int(addr)==0xffffffff:
            raise ValueError('请输入有效的头显 IPv4 地址')
        host=str(addr)
    else:
        if not stale:
            try:
                return verify(cfg)
            except OSError:
                pass
        host=discover(cfg)
        if not host:raise TimeoutError('未收到已配对头显的响应')
    updated=dict(cfg,host=host)
    version=save_verified(updated)
    cfg.update(updated)
    return version

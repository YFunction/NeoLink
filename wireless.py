"""USB bootstrap, then direct TLS connections to the paired headset."""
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
    with connect(cfg,0):
        pass

def save_verified(cfg):
    verify(cfg)
    temp=STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(cfg))
    temp.replace(STATE)

import sys,subprocess as sp,time,mmap,struct,pathlib,json
from pathlib import Path
p=sp.Popen([sys.executable,'-B','-u','-X','utf8','link.py','vrchat'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.STDOUT)
try:
 for line in p.stdout:
    print(line.decode('utf8','replace').strip(),flush=True)
    if line.startswith(b'@fps'):
        time.sleep(2)
        m=mmap.mmap(-1,64+1728*960*4+256,tagname=r'Local\NeoUSBv1',access=mmap.ACCESS_READ)
        for k in range(300):
            n=struct.unpack_from('<I',m)[0]
            if n%2:time.sleep(.001);continue
            raw=m[64:64+1728*960*4]
            if struct.unpack_from('<I',m)[0]==n:break
        sp.run(['tools/ffmpeg.exe','-loglevel','error','-filter_threads','1','-f','rawvideo','-s','1728x960','-pix_fmt','bgra','-i','-','-vf','scale=690:-2','-y','out/eyes.png'],input=raw)
        m.close()
        break
finally:
 if p.poll() is None:p.communicate(b'stop\n',timeout=30)


"""Local integration test, run from an extracted data folder."""
import subprocess as sp,sys,time,pathlib
for mode in sys.argv[1:]:
    with open('out/smoke-'+mode+'.log','w',encoding='utf8') as f:
        p=sp.Popen([sys.executable,'-B','-u','-X','utf8','link.py',mode],stdin=sp.PIPE,stdout=f,stderr=sp.STDOUT)
        for _ in range(90):
            time.sleep(.5)
            log=pathlib.Path(f.name).read_text(encoding='utf8',errors='replace')
            if p.poll() is not None or log.count('@fps')>=2 or '@error' in log:break
        if p.poll() is None:
            p.stdin.write(b'stop\n')
            p.stdin.flush()
            p.wait(timeout=22)
        print(mode,p.returncode,pathlib.Path(f.name).read_text(encoding='utf8',errors='replace')[-850:],flush=True)

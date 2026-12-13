"""Run from extracted data directory, after pairing and starting the headset app."""
import subprocess,sys,time
code="""
import link,stream,sys,threading,socket
link.ADB='no-adb-test.exe'
def deny(*a):raise AssertionError('adb attempted')
stream.adb=link.devices=deny
sys.argv=['link.py','wifi-vrchat']
def drop():
    print('test disconnect',flush=True)
    if stream.VIDEO:stream.VIDEO.shutdown(socket.SHUT_RDWR)
threading.Timer(12,drop).start()
link.main('wifi-vrchat')
"""
p=subprocess.Popen([sys.executable,'-B','-u','-X','utf8','-c',code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
time.sleep(10)
print([s for s in subprocess.check_output(['netstat','-an']).decode('ascii','ignore').splitlines() if ':48471' in s and 'ESTABLISHED' in s],flush=True)
time.sleep(14)
log=p.communicate(b'stop\n',timeout=20)[0].decode('utf8','replace')
print(log)
before,_,after=log.partition('test disconnect')
assert '@fps' in before and '@fps' in after and 'adb attempted' not in log

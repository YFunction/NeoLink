import mmap
import struct
import time

W, H = 1728, 960
CTRL_OFF = 64 + W * H * 4
mm = mmap.mmap(-1, CTRL_OFF + 256, tagname="Local\\NeoUSBv1")
end = time.monotonic() + 30
last = None
while time.monotonic() < end:
    o = CTRL_OFF + 128
    seq = struct.unpack_from("<I", mm, o)[0]
    conn = struct.unpack_from("<i", mm, o + 4)[0]
    keys = struct.unpack_from("<10i", mm, o + 36)
    if keys != last:
        print(f"{time.strftime('%H:%M:%S')} conn={conn} keys={keys}", flush=True)
        last = keys
    time.sleep(0.02)

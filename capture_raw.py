"""Capture N raw BGRA frames from the NeoUSB shared memory for offline benchmarking."""
import mmap
import struct
import sys
import time

W, H = 1728, 960
SIZE = W * H * 4
n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
out = sys.argv[2] if len(sys.argv) > 2 else "out/live_sample.raw"
mm = mmap.mmap(-1, 64 + SIZE, tagname="Local\\NeoUSBv1")
seq = -1
got = 0
last = time.monotonic()
with open(out, "wb") as f:
    while got < n:
        s = struct.unpack_from("<I", mm)[0]
        if not s or s & 1 or s == seq:
            time.sleep(0.001)
            continue
        data = mm[64:64 + SIZE]
        if struct.unpack_from("<I", mm)[0] != s:
            continue
        f.write(data)
        seq = s
        got += 1
print(out, got, "frames", round(got / (time.monotonic() - last), 1), "fps")

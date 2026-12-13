"""Grab one frame from the NeoUSB shared memory and save it as PNG."""
import mmap
import struct
import sys
import time

from PIL import Image

W, H = 1728, 960
SIZE = W * H * 4
mm = mmap.mmap(-1, 64 + SIZE, tagname="Local\\NeoUSBv1")
out = sys.argv[1] if len(sys.argv) > 1 else "out/grab.png"
for _ in range(200):
    seq = struct.unpack_from("<I", mm)[0]
    if seq and not seq & 1:
        break
    time.sleep(0.005)
else:
    raise SystemExit("no frame")
for _ in range(10):
    a = struct.unpack_from("<I", mm)[0]
    data = mm[64:64 + SIZE]
    if struct.unpack_from("<I", mm)[0] == a:
        break
else:
    raise SystemExit("unstable frame")
img = Image.frombuffer("RGBA", (W, H), data, "raw", "BGRA", 0, 1).convert("RGB")
img.save(out)
print(out, "seq", a, "activated/presents/error", struct.unpack_from("<3I", mm, 4),
      "pose", struct.unpack_from("<4f", mm, 16))

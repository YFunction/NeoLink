import mmap
import struct
import sys

W, H = 1728, 960
CTRL_OFF = 64 + W * H * 4
mm = mmap.mmap(-1, CTRL_OFF + 256, tagname="Local\\NeoUSBv1")
for i in range(2):
    o = CTRL_OFF + 128 * i
    seq = struct.unpack_from("<I", mm, o)[0]
    conn, q0, q1, q2, q3, p0, p1, p2 = struct.unpack_from("<i4f3f", mm, o + 4)
    keys = struct.unpack_from("<10i", mm, o + 36)
    grip, tick = struct.unpack_from("<iI", mm, o + 76)
    print(f"ctrl{i} seq={seq} conn={conn} q=({q0:.3f},{q1:.3f},{q2:.3f},{q3:.3f}) "
          f"pos=({p0:.3f},{p1:.3f},{p2:.3f}) keys={keys} grip={grip} tick={tick}")

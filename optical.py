"""Optional local camera bridge. The streaming process needs only the stdlib."""
import math
import mmap
import struct
import time

RECORD = struct.Struct('<Qd3dQ')
NAME = r'Local\NeoLinkMarkers1'


def shared():
    return mmap.mmap(-1, RECORD.size * 2, tagname=NAME)


def publish(bus, hand, xyz, stamp):
    seq = time.monotonic_ns()
    RECORD.pack_into(bus, hand * RECORD.size, seq, stamp, *xyz, seq)


def read(bus, hand, now):
    a, stamp, x, y, z, b = RECORD.unpack_from(bus[hand*RECORD.size:(hand+1)*RECORD.size])
    if a and a == b and 0 <= now-stamp < .16 and math.hypot(x,y,z) < 3:
        return stamp, (x,y,z)


class Optical:
    def __init__(self):
        self.reset()

    def reset(self):
        self.anchor = self.pos = self.stamp = self.now = self.eye = None
        self.weight = 0.

    def step(self, arm, home, sample, now):
        dt = min(.06, max(0., now-self.now)) if self.now is not None else .025
        self.now = now
        if self.pos is not None and self.eye!=home[1]:
            x,y,z=self.pos
            self.pos=(x,y+home[1]-self.eye,z)
        self.eye=home[1]
        if sample and (self.stamp is None or sample[0] > self.stamp):
            stamp, p = sample
            if self.anchor is None:
                self.anchor = p
                self.pos = home
            target = tuple(h+x-a for h,x,a in zip(home,p,self.anchor))
            age = stamp-self.stamp if self.stamp is not None else .03
            dist = math.dist(target, self.pos)
            if math.dist(home,target) <= .85 and dist <= .045 + 4*age:
                self.stamp = stamp
                gain = 1-math.exp(-min(.12,age)*min(55,14+dist*500))
                self.pos = tuple(x+(y-x)*gain for x,y in zip(self.pos,target))
        if self.stamp is None:
            return arm
        if now-self.stamp < .20:
            self.weight = min(1., self.weight+dt/.16)
        else:
            self.weight = max(0., self.weight-dt/.35)
        return tuple(a+(p-a)*self.weight for a,p in zip(arm,self.pos))


def locate(cv, np, gray, detector, focal, side=.055):
    h,w = gray.shape
    corners, ids, _ = detector.detectMarkers(gray)
    found = {}
    if ids is None:
        return found
    camera = np.array([[focal,0,w/2],[0,focal,h/2],[0,0,1.]], dtype=float)
    a = side/2
    model = np.array([[-a,a,0],[a,a,0],[a,-a,0],[-a,-a,0]],dtype=float)
    for key, box in zip(ids.ravel(), corners):
        if key not in (0,1) or (ids==key).sum()!=1:
            continue
        pts = box.reshape(4,2).astype(float)
        edges = np.linalg.norm(pts-np.roll(pts,1,axis=0),axis=1)
        if min(edges)<18 or min(edges)<.43*max(edges):
            continue
        ok, r, t = cv.solvePnP(model,pts,camera,None,flags=cv.SOLVEPNP_IPPE_SQUARE)
        if not ok:
            continue
        reproj = cv.projectPoints(model,r,t,camera,None)[0].reshape(4,2)
        x,y,z = t.ravel()
        if .12 < z < 2.3 and np.linalg.norm(reproj-pts,axis=1).max()<2.5:
            # Camera faces wearer. Moving towards camera decreases SteamVR Z.
            found[int(key)] = ((-x,-y,z),pts,edges)
    return found


def detector_for(cv):
    params = cv.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv.aruco.CORNER_REFINE_SUBPIX
    return cv.aruco.ArucoDetector(cv.aruco.getPredefinedDictionary(cv.aruco.DICT_4X4_50),params)


def main():
    import sys, pathlib
    root = pathlib.Path(__file__).resolve().parent
    sys.path.insert(0,str(root/'visionlib'))
    import cv2 as cv
    import numpy as np
    detector = detector_for(cv)
    index = int(sys.argv[1]) if len(sys.argv)>1 else int(input('Camera number [Enter = 0, try 1 if needed]: ') or '0')
    config = root/'out'/('camera%d.txt'%index)
    bus = shared()
    title = 'Neo Link | Camera'
    cap = cv.VideoCapture(index,cv.CAP_DSHOW)
    try:
        cap.set(cv.CAP_PROP_FRAME_WIDTH,1280)
        cap.set(cv.CAP_PROP_FRAME_HEIGHT,720)
        ratio = float(config.read_text()) if config.exists() else None
        cv.namedWindow(title,cv.WINDOW_NORMAL)
        cv.resizeWindow(title,900,510)
        while True:
            ok, frame = cap.read()
            stamp = time.monotonic()
            if not ok:
                raise RuntimeError('无法读取摄像头，检查权限、占用或改用另一个编号。')
            h,w = frame.shape[:2]
            found = locate(cv,np,cv.cvtColor(frame,cv.COLOR_BGR2GRAY),detector,(ratio or .9)*w)
            scale = None
            for i,(p,pts,edges) in found.items():
                cv.polylines(frame,[pts.astype(np.int32)],True,(70,240,120),2)
                if ratio:
                    publish(bus,i,p,stamp)
                if min(edges)>.94*max(edges) and np.linalg.norm(pts.mean(0)-(w/2,h/2))<.16*w:
                    scale = float(edges.mean())*.5/.055/w
            frame = cv.flip(frame,1)
            lines = ['C: calibrate at 50 cm | ESC: stop' if ratio else 'Hold one tag flat at 50 cm in center. Press C when READY.']
            if scale: lines[0]+=' READY'
            for i,label in enumerate(('LEFT','RIGHT')):
                lines.append(label+('  %.0f  %.0f  %.0f mm'%tuple(x*1000 for x in found[i][0]) if i in found and ratio else '  seen' if i in found else '  --'))
            for j,line in enumerate(lines):
                cv.putText(frame,line,(10,25+j*26),cv.FONT_HERSHEY_SIMPLEX,min(.62,w/1200),(0,230,255),2)
            cv.imshow(title,frame)
            key = cv.waitKey(1)&255
            if key in (27,ord('q')) or cv.getWindowProperty(title,cv.WND_PROP_VISIBLE)<1:
                break
            if key in (67,99) and scale and .25<scale<3:
                ratio = scale
                config.write_text(str(ratio))
    finally:
        cap.release()
        bus.close()
        cv.destroyAllWindows()


if __name__ == '__main__':
    main()

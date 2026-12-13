"""Neo 1 keys -> the Vive inputs in VRChat's installed default binding."""
import math

class VivePad:
    def __init__(self):
        self.pulse=0.
        self.reset()

    def reset(self):
        self.armed=False
        self.contact=None
        self.zone=None
        self.center=None
        self.last=None

    def map(self,hand,keys,grip,now,single=False):
        # Driver expects 128 = rest, +Y = smaller byte. Pico reports (0,0)
        # for no contact, and the top/right edges near 205/216.
        x,y=keys[:2]
        menu=bool(keys[2] or keys[5])
        held=bool(keys[3] or grip>170)
        trigger=max(0,min(255,keys[7]))
        out=[128,128,0,int(held),0,int(menu),0,trigger,0,0]
        if self.last is not None and now-self.last>.18:
            self.reset()
        self.last=now
        if not (x or y) or menu:
            if single and not menu and self.zone is None and self.center is not None and .05<=now-self.center<.35:
                self.pulse=now+.10
            if single and not menu and now<self.pulse:out[4]=1
            self.reset()
            return tuple(out),0
        dx=(x-128)/88
        dy=(y-128)/80
        r=math.hypot(dx,dy)
        if self.contact is None:
            self.contact=now
        # Require a deliberate centre start: the left pad intermittently
        # reports its top edge even with no finger on it.
        if r<.34 or keys[4]:self.armed=True
        if not self.armed:return tuple(out),0
        if now-self.contact<.065 and not keys[4]:
            return tuple(out),0
        if self.zone is None:
            if r<.31:
                if self.center is None:self.center=now
                if now-self.center>=.35:self.zone='grip'
            elif r>.48:
                self.zone='menu' if not single and hand==1 and dy<-.60 and abs(dx)<.42 else 'pad'
            else:
                self.center=None
        if self.zone=='grip':
            out[3]=1
        elif self.zone=='menu':
            out[5]=1
        elif self.zone=='pad' and r>.33:
            scale=127/max(1.,r)
            out[0]=128+round(dx*scale)
            out[1]=128-round(dy*scale)
            out[4]=1
        return tuple(out),0

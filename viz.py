# viz.py - live 3D visual debugger for the Pico Neo 1 controller mapping.
#
# Open http://127.0.0.1:8791/ while stream.py runs with --viz.
# Left panel  : the raw pose the headset reports (device frame).
# Right panel : exactly what stream.py sends to the driver (OpenVR frame).
# The page can retune the mapping live (24 cube bases, invert, left/right
# multiply, per-hand zero offset, position trim) and the driver sees the
# change on the next packet, so you can hunt the right axes by eye.
import itertools, json, math, os, pathlib, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CFG = pathlib.Path('out/motion_v3.json')
PORT = 8791
CTRL_Y = 1.55


# ---------------------------------------------------------------- quaternions
def qmul(a, b):
    aw, ax, ay, az = a; bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def qconj(q):
    return (q[0], -q[1], -q[2], -q[3])


def qnorm(q):
    n = math.sqrt(sum(x * x for x in q))
    return tuple(x / n for x in q) if n > 1e-9 else (1.0, 0.0, 0.0, 0.0)


def qframe(q, f):
    """Change of basis (device axes -> model axes): q' = f q f^-1."""
    return qmul(qmul(f, q), qconj(f))


def q_from_mat(M):
    t = M[0][0] + M[1][1] + M[2][2]
    if t > 0:
        s = math.sqrt(t + 1) * 2; w = .25 * s
        x = (M[2][1] - M[1][2]) / s; y = (M[0][2] - M[2][0]) / s; z = (M[1][0] - M[0][1]) / s
    elif M[0][0] > M[1][1] and M[0][0] > M[2][2]:
        s = math.sqrt(1 + M[0][0] - M[1][1] - M[2][2]) * 2; w = (M[2][1] - M[1][2]) / s
        x = .25 * s; y = (M[0][1] + M[1][0]) / s; z = (M[0][2] + M[2][0]) / s
    elif M[1][1] > M[2][2]:
        s = math.sqrt(1 + M[1][1] - M[0][0] - M[2][2]) * 2; w = (M[0][2] - M[2][0]) / s
        x = (M[0][1] + M[1][0]) / s; y = .25 * s; z = (M[1][2] + M[2][1]) / s
    else:
        s = math.sqrt(1 + M[2][2] - M[0][0] - M[1][1]) * 2; w = (M[1][0] - M[0][1]) / s
        x = (M[0][2] + M[2][0]) / s; y = (M[1][2] + M[2][1]) / s; z = .25 * s
    return qnorm((w, x, y, z))


def q_mat(q):
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]


# ------------------------------------------- the 24 cube rotations as bases
def cube_rotations():
    out = []
    for perm in itertools.permutations((0, 1, 2)):
        for sg in itertools.product((1, -1), repeat=3):
            M = [[0.0, 0.0, 0.0] for _ in range(3)]
            for i in range(3):
                M[i][perm[i]] = float(sg[i])
            det = (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1])
                   - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
                   + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
            if det < 0.5:          # -M acts exactly like M, keep det=+1 only
                continue
            parts = []
            for j in range(3):
                i = [k for k in range(3) if perm[k] == j][0]
                parts.append('%s->%s%s' % ('xyz'[j], '-' if sg[i] < 0 else '+', 'xyz'[i]))
            out.append({'q': q_from_mat(M), 'label': ' '.join(parts)})
    out.sort(key=lambda r: r['label'])
    for k, r in enumerate(out):
        if r['label'] == 'x->+x y->+y z->+z':
            out.insert(0, out.pop(k))
            break
    return out


FRAMES = cube_rotations()


# ----------------------------------------------------------------- state
S = {
    'idx': 0,          # which cube basis
    'fq': None,        # free-override basis quaternion
    'rbasis': 1,       # apply F as change of basis  (f q f^-1)
    'lbasis': 0,       # apply F on the left          (f q)
    'inv': 0,          # conjugate the raw quaternion first
    'off': [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],   # world-frame zero
    'm': [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],      # body-frame zero (mounting)
    'posoff': [0.0, 0.0, 0.0],
    'conn': [0, 0],
    'raw': [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],
    'rawpos': [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
    'keys': [[0] * 10, [0] * 10],
    'grip': [0, 0],
    'mapped': [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],
    'mappedpos': [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
    'hmd': [1.0, 0.0, 0.0, 0.0],
    'rate': 0.0,
    't': 0.0,
    'caps': [None, None, None],
    'solve': None,
}
GET_BASE = lambda: (1.0, 0.0, 0.0, 0.0)      # replaced by start()
_frame_count = [0, time.monotonic()]


def basis():
    if S['fq']:
        return qnorm(tuple(S['fq']))
    return FRAMES[S['idx'] % len(FRAMES)]['q']


def map_ctrl(i, qraw):
    """Controller neutral frame is independent of Android HMD axes."""
    # Measured on Neo 1: pitch up = -X, turn right = +Y.
    w,x,y,z = qraw
    q = (w,-x,-y,z)
    if S['inv']:
        q = qconj(q)
    F = basis()
    if S['rbasis']:
        q = qframe(q, F)
    if S['lbasis']:
        q = qmul(F, q)
    q = qmul(q, tuple(S['m'][i]))
    q = qmul(tuple(S['off'][i]), q)
    return qnorm(q)


def zero_body(i):
    """Remove mounting rotation on the right: q * inv(q0)."""
    if S['conn'][i] != 1:
        return None
    S['m'][i] = [1.,0.,0.,0.]
    S['off'][i] = [1.,0.,0.,0.]
    S['m'][i] = list(qconj(map_ctrl(i, S['raw'][i])))
    save_cfg()
    return S['m'][i]


def zero_body_all():
    n = 0
    for i in (0, 1):
        if zero_body(i) is not None:
            n += 1
    return n


def map_pos(i, pos):
    o = S['posoff']
    return [pos[0] + o[0], pos[1] + o[1], pos[2] + o[2]]


def set_state(i, conn, rawq, rawpos, keys, grip, q, pos):
    S['conn'][i] = conn
    S['raw'][i] = [round(float(v), 6) for v in rawq]
    S['rawpos'][i] = [round(float(v), 4) for v in rawpos]
    S['keys'][i] = list(keys)
    S['grip'][i] = grip
    S['mapped'][i] = [round(float(v), 6) for v in q]
    S['mappedpos'][i] = [round(float(v), 4) for v in pos]
    n = time.monotonic()
    S['t'] = n
    if i == 0: _frame_count[0] += 1
    if n - _frame_count[1] >= 1.0:
        S['rate'] = _frame_count[0] / (n - _frame_count[1])
        _frame_count[0] = 0
        _frame_count[1] = n


def set_hmd(q):
    S['hmd'] = [round(float(v), 6) for v in q]


# ----------------------------------------------------------------- config
def load_cfg():
    try:
        d = json.loads(CFG.read_text())
    except Exception:
        return
    for k in ('idx', 'fq', 'rbasis', 'lbasis', 'inv', 'off', 'm', 'posoff'):
        if k in d:
            S[k] = d[k]


def save_cfg():
    try:
        CFG.parent.mkdir(exist_ok=True)
        CFG.write_text(json.dumps({k: S[k] for k in
                                   ('idx', 'fq', 'rbasis', 'lbasis', 'inv', 'off', 'm', 'posoff')}))
    except Exception:
        pass


def _f(x, d=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else d
    except Exception:
        return d


def _qnum(x, d=None):
    try:
        v = [float(t) for t in str(x).replace(',', ' ').split()]
        if len(v) == 4 and all(math.isfinite(t) for t in v):
            return qnorm(tuple(v))
    except Exception:
        pass
    return d


def apply_params(qs):
    """Handle /set?... query params. Returns a short human readable log."""
    msg = []
    refit = False
    if 'idx' in qs:
        S['idx'] = int(_f(qs['idx'][0])) % len(FRAMES); S['fq'] = None
        msg.append('basis %d %s' % (S['idx'], FRAMES[S['idx']]['label'])); refit = True
    for k in ('rbasis', 'lbasis', 'inv'):
        if k in qs:
            v = 1 if _f(qs[k][0]) else 0
            if S[k] != v: refit = True
            S[k] = v
    if 'fq' in qs:
        v = _qnum(qs['fq'][0])
        if v:
            S['fq'] = list(v); msg.append('free basis %s' % [round(t, 4) for t in v]); refit = True
    if refit:
        # m is solved against the whole chain, so it has to be re-solved when
        # the chain changes or the basis comparison is not a fair one.
        n = zero_body_all()
        if n:
            msg.append('re-zeroed %d hand(s) at the current pose' % n)
    if 'capoff' in qs or 'capoffw' in qs:
        body = 'capoff' in qs
        for i in (0, 1):
            if S['conn'][i] != 1:
                continue
            if body:
                zero_body(i)
            else:
                S["off"][i] = [1.,0.,0.,0.]
                q0 = map_ctrl(i, tuple(S['raw'][i]))
                S['off'][i] = list(qconj(q0))
            msg.append('hand %d zeroed (%s)' % (i, 'body' if body else 'world'))
    if 'mclr' in qs:
        S['m'] = [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]]
        msg.append('body offsets cleared')
    if 'clroff' in qs:
        S['off'] = [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]]
        msg.append('offsets cleared')
    if 'posz' in qs:
        S['posoff'] = [0.0, 0.0, 0.0]; msg.append('position trimmed to 0')
    for k, n in (('px', 0), ('py', 1), ('pz', 2)):
        if k in qs:
            S['posoff'][n] = _f(qs[k][0])
    if 'recenter' in qs:
        try:
            pathlib.Path('center.flag').write_text('1')
            msg.append('view recentered')
        except Exception:
            pass
    if 'cap' in qs:
        slot = int(_f(qs['cap'][0])) - 1
        i = 1 if S['conn'][1] == 1 else 0
        if 0 <= slot < 3:
            S['caps'][slot] = list(S['raw'][i])
            msg.append('captured pose %d' % (slot + 1))
    if 'clearcaps' in qs:
        S['caps'] = [None, None, None]; S['solve'] = None
    if 'solve' in qs:
        msg.append(_solve())
    if msg:
        save_cfg()
    return msg


def _axis(q):
    v = q[1:4]
    n = math.sqrt(sum(t * t for t in v))
    return tuple(t / n for t in v) if n > 1e-9 else (0.0, 0.0, 1.0)


def _solve():
    """Fit F from three captured poses.

    Pose 1 = the reference pose, pose 2 = the hand rotated so the wand points
    'world up', pose 3 = rotated so it points 'world right'.  The two
    rotations a1,a2 (in device space) must become +Y and +X in model space, so
    the basis is the matrix with those columns.  The residual tells us whether
    the assumed poses were really that clean.
    """
    c = S['caps']
    if any(v is None for v in c):
        return 'need 3 poses'
    q0, q1, q2 = (tuple(v) for v in c)
    a1 = _axis(qmul(qconj(q0), q1))
    a2 = _axis(qmul(qconj(q0), q2))
    v3 = (a2[1] * a1[2] - a2[2] * a1[1], a2[2] * a1[0] - a2[0] * a1[2], a2[0] * a1[1] - a2[1] * a1[0])
    n3 = math.sqrt(sum(t * t for t in v3))
    if n3 < 0.3:
        S['solve'] = {'ok': False, 'msg': 'pose2/pose3 too similar'}
        return 'solve failed: poses too similar'
    v3 = tuple(t / n3 for t in v3)
    R = [[a2[0], a1[0], v3[0]], [a2[1], a1[1], v3[1]], [a2[2], a1[2], v3[2]]]
    M = [[R[0][0], R[1][0], R[2][0]], [R[0][1], R[1][1], R[2][1]], [R[0][2], R[1][2], R[2][2]]]
    F = q_from_mat(M)
    # residual: how well F maps the measured axes onto the assumed ones
    dot1 = max(-1.0, min(1.0, a1[1]))
    dot2 = max(-1.0, min(1.0, a2[0]))
    S['fq'] = list(F)
    S['solve'] = {'ok': abs(dot1) > .9 and abs(dot2) > .9, 'F': [round(t, 5) for t in F],
                  'a1_up': round(dot1, 3), 'a2_right': round(dot2, 3)}
    return 'solved F=%s (a1.up=%.2f a2.right=%.2f)' % ([round(t, 4) for t in F], dot1, dot2)


# ----------------------------------------------------------------- HTTP
HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>Neo1 手柄调试</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0b0f16;color:#d6e0ec;font:13px/1.45 "Segoe UI",system-ui,sans-serif}
#top{display:flex;gap:14px;align-items:center;padding:8px 14px;background:#121a25;border-bottom:1px solid #1e2b3b}
#top b{color:#4fb3ff;font-weight:600;letter-spacing:.3px}
.pill{background:#1b2634;border:1px solid #26364a;border-radius:20px;padding:2px 10px;color:#8fa3b8}
.ok{color:#5ee39b}.bad{color:#ff7b6b}
#wrap{display:flex;gap:10px;padding:10px 14px}
.panel{flex:1;background:#0e141d;border:1px solid #1b2836;border-radius:8px;overflow:hidden}
#pw{flex:0 0 320px}
.panel h2{margin:0;padding:6px 10px;font-size:12px;font-weight:600;letter-spacing:.5px;
  background:#131c27;border-bottom:1px solid #1b2836;color:#9fb4c9}
.panel h2 span{float:right;color:#5b6f85;font-weight:400}
canvas{display:block;width:100%;height:360px;cursor:grab}
canvas:active{cursor:grabbing}
.mv{padding:5px 10px;font:12px ui-monospace,Consolas,monospace;color:#9fb4c9;
  border-top:1px solid #1b2836;background:#0d141d}
.mv b{color:#ffb454;font-weight:600}
#ctl{padding:0 14px 14px;display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
select,button,input[type=text]{background:#16202c;color:#d6e0ec;border:1px solid #26364a;
  border-radius:6px;padding:5px 8px;font-size:12px}
button{cursor:pointer}button:hover{background:#1d2b3b;border-color:#3a5470}
button.acc{background:#173349;border-color:#2c5b80;color:#9fd4ff}
label.chk{display:flex;gap:5px;align-items:center;color:#9fb4c9;user-select:none}
#sliders{display:flex;gap:12px;align-items:center;color:#8fa3b8}
#sliders input{width:78px}
#read{padding:0 14px 16px;display:flex;gap:14px;flex-wrap:wrap}
table{border-collapse:collapse;font:12px/1.5 ui-monospace,Consolas,monospace}
td,th{padding:1px 8px 1px 0;text-align:left;white-space:nowrap}
th{color:#5b6f85;font-weight:400}
.v{color:#cfe3f7}.n{color:#5ee39b}.w{color:#ffb454}
#msg{min-height:18px;padding:0 14px 10px;color:#ffb454}
</style></head><body>
<div id="top"><b>Pico Neo1 手柄可视化</b>
<span class="pill" id="rate">--</span>
<span class="pill" id="cn">--</span>
<span class="pill" id="bs">--</span>
<span style="flex:1"></span>
<span class="pill">左键拖拽旋转视角 · 双击复位</span></div>
<div id="wrap">
 <div class="panel"><h2>RAW 设备原始姿态<span id="rawtag"></span></h2><canvas id="cv0"></canvas>
  <div class="mv" id="mv0">--</div></div>
 <div class="panel"><h2>OPENVR 发送给驱动<span id="maptag"></span></h2><canvas id="cv1"></canvas>
  <div class="mv" id="mv1">--</div></div>
 <div class="panel" id="pw"><h2>位置 俯视（前 = ↑）</h2><canvas id="cv2"></canvas>
  <div class="mv" id="mv2">--</div></div>
</div>
<div id="ctl">
 <span>换基 F：</span><select id="basis"></select>
 <label class="chk"><input type="checkbox" id="rb" checked>右乘 F·q·F⁻¹</label>
 <label class="chk"><input type="checkbox" id="lb">左乘 F·q</label>
 <label class="chk"><input type="checkbox" id="inv">先取共轭</label>
 <label class="chk"><input type="checkbox" id="ghost" checked>显示 RAW 幽灵</label>
 <button id="capoff" class="acc">前指归零</button>
 <button id="capoffw">世界归零</button>
 <button id="mclr">清体内</button>
 <button id="clroff">清世界</button>
 <button id="recenter">重定视图</button>
 <button id="free">自由基…</button>
</div>
<div id="ctl"><div id="sliders">
 位置微调 X <input type="range" id="px" min="-1" max="1" step="0.01" value="0">
 Y <input type="range" id="py" min="-1" max="1" step="0.01" value="0">
 Z <input type="range" id="pz" min="-1" max="1" step="0.01" value="0">
 <button id="pz0">归零</button>
</div></div>
<div id="msg"></div>
<div id="read">
 <table id="t0"><tr><th></th><th>RAW 四元数</th><th>欧拉 yaw/pitch/roll</th><th>前向向量</th></tr></table>
 <table id="t1"><tr><th></th><th>OPENVR 四元数</th><th>欧拉 yaw/pitch/roll</th><th>前向向量</th></tr></table>
</div>
<script>
// ---------------------------------------------------------------- math
const add=(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]];
const sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]];
const mul=(a,s)=>[a[0]*s,a[1]*s,a[2]*s];
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const len=a=>Math.hypot(a[0],a[1],a[2]);
const norm=a=>{const l=len(a)||1;return [a[0]/l,a[1]/l,a[2]/l];};
function qmul(a,b){const [aw,ax,ay,az]=a,[bw,bx,by,bz]=b;return [
 aw*bw-ax*bx-ay*by-az*bz, aw*bx+ax*bw+ay*bz-az*by,
 aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw];}
function qconj(q){return [q[0],-q[1],-q[2],-q[3]];}
function qmat(q){const [w,x,y,z]=q;return [
 [1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)],
 [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
 [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]];}
const mv=(M,v)=>[dot(M[0],v),dot(M[1],v),dot(M[2],v)];
const col=(M,j)=>[M[0][j],M[1][j],M[2][j]];
function qeuler(q){const M=qmat(q);
 const f=mv(M,[0,0,-1]),u=mv(M,[0,1,0]);
 return {yaw:Math.atan2(f[0],-f[2])*180/Math.PI,
         pitch:Math.asin(Math.max(-1,Math.min(1,f[1])))*180/Math.PI,
         roll:Math.atan2(u[0],u[1])*180/Math.PI, f:f, u:u};}
const fmt=v=>(v>=0?'+':'')+v.toFixed(3);

// ---------------------------------------------------------------- camera
const cam={yaw:0.62,pitch:0.30,dist:0.82,fov:0.92,zoom:1};
function camBasis(){const cp=Math.cos(cam.pitch),sp=Math.sin(cam.pitch),
 cy=Math.cos(cam.yaw),sy=Math.sin(cam.yaw);
 const eye=[cam.dist*cp*sy,cam.dist*sp,cam.dist*cp*cy];
 const fwd=norm(mul(eye,-1));let right=cross(fwd,[0,1,0]);
 if(len(right)<1e-6)right=[1,0,0];right=norm(right);
 return {eye,fwd,right,up:cross(right,fwd)};}
function project(p,B,w,h){const d=[p[0]-B.eye[0],p[1]-B.eye[1],p[2]-B.eye[2]];
 const z=dot(d,B.fwd); if(z<0.05)return null;
 const f=(h*0.5*cam.zoom)/Math.tan(cam.fov*0.5);
 return [w*0.5+f*dot(d,B.right)/z, h*0.5-f*dot(d,B.up)/z, z];}

// ---------------------------------------------------------------- model
// Vive wand convention: forward = -Z, up = +Y, origin near the trigger.
const BODY=[
 {c:[0,-0.055,0],  h:[0.017,0.055,0.020], k:[0.30,0.34,0.40]},   // handle
 {c:[0,0.012,-0.012],h:[0.024,0.016,0.038],k:[0.36,0.41,0.48]},  // head
 {c:[0,0.030,0.012],h:[0.008,0.009,0.008],k:[0.24,0.27,0.32]},   // grip nub
 {c:[0,0.010,0.030],h:[0.013,0.005,0.005],k:[0.55,0.45,0.20]},   // trigger
];
const QUADS=[[0,1,3,2],[4,6,7,5],[0,4,5,1],[2,3,7,6],[0,2,6,4],[1,5,7,3]];
function boxQuads(c,h){const v=[];
 for(let i=0;i<8;i++)v.push([c[0]+((i&1)?h[0]:-h[0]),c[1]+((i&2)?h[1]:-h[1]),c[2]+((i&4)?h[2]:-h[2])]);
 return QUADS.map(f=>f.map(i=>v[i]));}

function drawAxes(ctx,B,w,h,M,T,l,alpha){
 const ax=[[0,[255,96,96],'X'],[1,[110,230,140],'Y'],[2,[96,170,255],'Z']];
 for(const [i,c,nm] of ax){
  const d=mv(M,i===0?[1,0,0]:i===1?[0,1,0]:[0,0,1]);
  drawArrow(ctx,B,w,h,add(T,mul(d,l)),add(T,mul(d,l*1.22)),c,nm,alpha);
 }
 // nose / forward marker (-Z)
 const f=mv(M,[0,0,-1]);
 drawArrow(ctx,B,w,h,add(T,mul(f,-0.030)),add(T,mul(f,0.105)),[255,255,255],'前',1.0,4);
 // up marker (+Y)
 const u=mv(M,[0,1,0]);
 drawArrow(ctx,B,w,h,add(T,mul(u,0.028)),add(T,mul(u,0.100)),[255,210,110],'上',0.95,3);
}

function drawArrow(ctx,B,w,h,a,b,c,label,alpha,tw){
 const pa=project(a,B,w,h),pb=project(b,B,w,h);
 if(!pa||!pb)return;
 ctx.save();ctx.globalAlpha=alpha===undefined?1:alpha;
 ctx.strokeStyle='rgb('+c[0]+','+c[1]+','+c[2]+')';
 ctx.lineWidth=tw||2;ctx.lineCap='round';
 ctx.beginPath();ctx.moveTo(pa[0],pa[1]);ctx.lineTo(pb[0],pb[1]);ctx.stroke();
 ctx.beginPath();ctx.arc(pb[0],pb[1],(tw||2)*1.5,0,7);ctx.fillStyle=ctx.strokeStyle;ctx.fill();
 if(label){ctx.fillStyle=ctx.strokeStyle;ctx.font='600 11px Segoe UI';ctx.textAlign='center';
  ctx.fillText(label,pb[0],pb[1]-8);}
 ctx.restore();
}

function drawBody(ctx,B,w,h,M,T,alpha,wf){
 const light=norm([0.45,0.85,-0.55]);
 const faces=[];
 for(const part of BODY){
  for(const f of boxQuads(part.c,part.h)){
   const world=f.map(v=>add(mv(M,v),T));
   const pts=world.map(v=>project(v,B,w,h));
   if(pts.some(p=>!p))continue;
   const n=norm(cross(sub(world[1],world[0]),sub(world[2],world[0])));
   faces.push({pts,z:pts.reduce((s,p)=>s+p[2],0)/pts.length,k:part.k,n:n});
  }
 }
 faces.sort((a,b)=>b.z-a.z);
 ctx.save();ctx.globalAlpha=alpha===undefined?1:alpha;
 for(const f of faces){
  const sh=0.42+0.58*Math.abs(dot(f.n,light));
  const c=f.k.map(v=>Math.round(Math.min(255,v*255*sh)));
  ctx.beginPath();ctx.moveTo(f.pts[0][0],f.pts[0][1]);
  for(let i=1;i<f.pts.length;i++)ctx.lineTo(f.pts[i][0],f.pts[i][1]);
  ctx.closePath();
  if(wf){ctx.strokeStyle='rgba('+c[0]+','+c[1]+','+c[2]+',0.55)';ctx.lineWidth=1;ctx.stroke();}
  else{ctx.fillStyle='rgb('+c[0]+','+c[1]+','+c[2]+')';ctx.fill();
   ctx.strokeStyle='rgba(0,0,0,0.35)';ctx.lineWidth=0.8;ctx.stroke();}
 }
 ctx.restore();
}

function drawScene(cv,q,ghostq,label){
 const dpr=Math.min(2,window.devicePixelRatio||1);
 const w=cv.clientWidth,h=cv.clientHeight;
 if(cv.width!==Math.round(w*dpr)||cv.height!==Math.round(h*dpr)){
  cv.width=Math.round(w*dpr);cv.height=Math.round(h*dpr);}
 const ctx=cv.getContext('2d');
 ctx.setTransform(dpr,0,0,dpr,0,0);
 ctx.clearRect(0,0,w,h);
 const g=ctx.createLinearGradient(0,0,0,h);
 g.addColorStop(0,'#111b26');g.addColorStop(1,'#0a0f15');
 ctx.fillStyle=g;ctx.fillRect(0,0,w,h);
 const B=camBasis();
 // ground grid
 ctx.strokeStyle='rgba(70,110,150,0.16)';ctx.lineWidth=1;
 for(let i=-3;i<=3;i++){for(const seg of [[[i*0.1,-0.22,-0.3],[i*0.1,-0.22,0.3]],
   [[-0.3,-0.22,i*0.1],[0.3,-0.22,i*0.1]]]){
  const a=project(seg[0],B,w,h),b=project(seg[1],B,w,h);
  if(!a||!b)continue;ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();}}
 // world axes at the origin
 for(const [v,c,nm] of [[[0.16,0,0],[200,70,70],'x'],[[0,0.16,0],[70,180,90],'y'],[[0,0,0.16],[70,130,220],'z']]){
  const a=project([0,0,0],B,w,h),b=project(v,B,w,h);
  if(!a||!b)continue;
  ctx.save();ctx.globalAlpha=0.5;ctx.strokeStyle='rgb('+c[0]+','+c[1]+','+c[2]+')';
  ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();
  ctx.setLineDash([]);ctx.font='10px Segoe UI';ctx.fillStyle=ctx.strokeStyle;
  ctx.fillText(nm,b[0]+2,b[1]);ctx.restore();
 }
 const I=[[1,0,0],[0,1,0],[0,0,1]];
 if(ghostq){drawBody(ctx,B,w,h,qmat(ghostq),[0,0,0],0.42,true);
  drawAxes(ctx,B,w,h,qmat(ghostq),[0,0,0],0.10,0.30);}
 drawAxes(ctx,B,w,h,I,[0,0,0],0.085,0.55);
 drawBody(ctx,B,w,h,qmat(q),[0,0,0],1.0,false);
 drawAxes(ctx,B,w,h,qmat(q),[0,0,0],0.135,1.0);
 // caption
 const e=qeuler(q);
 ctx.font='600 12px Segoe UI';ctx.fillStyle='#9fb4c9';ctx.textAlign='left';
 ctx.fillText(label,12,20);
 ctx.font='11px ui-monospace,Consolas,monospace';ctx.fillStyle='#6f859c';
 ctx.fillText('nose '+e.f.map(fmt).join(' '),12,h-26);
 ctx.fillText('up   '+e.u.map(fmt).join(' '),12,h-12);
}

// ---------------------------------------------------------------- position view
function drawPos(cv,s){
 const dpr=Math.min(2,window.devicePixelRatio||1);
 const w=cv.clientWidth,h=cv.clientHeight;
 if(cv.width!==Math.round(w*dpr)||cv.height!==Math.round(h*dpr)){
  cv.width=Math.round(w*dpr);cv.height=Math.round(h*dpr);}
 const ctx=cv.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);
 ctx.clearRect(0,0,w,h);
 const g=ctx.createLinearGradient(0,0,0,h);
 g.addColorStop(0,'#111b26');g.addColorStop(1,'#0a0f15');
 ctx.fillStyle=g;ctx.fillRect(0,0,w,h);
 const sc=Math.min(w,h)/2.9, cx=w*0.5, cy=h*0.6;
 const X=x=>cx+x*sc, Z=z=>cy+z*sc;
 // distance rings
 ctx.strokeStyle='rgba(70,110,150,0.22)';ctx.lineWidth=1;
 for(const r of [0.25,0.5,0.75,1.0]){
  ctx.beginPath();ctx.arc(cx,cy,r*sc,0,7);ctx.stroke();
  ctx.fillStyle='#3f5468';ctx.font='9px Segoe UI';ctx.textAlign='left';
  ctx.fillText(r.toFixed(2)+'m',cx+2,cy-r*sc-2);
 }
 // axes (screen up = -Z = forward)
 ctx.strokeStyle='rgba(70,110,150,0.30)';
 ctx.beginPath();ctx.moveTo(X(-2),cy);ctx.lineTo(X(2),cy);
 ctx.moveTo(cx,Z(-2));ctx.lineTo(cx,Z(2));ctx.stroke();
 ctx.fillStyle='#48607a';ctx.font='10px Segoe UI';
 ctx.textAlign='center';ctx.fillText('前 -Z',cx,cy-sc-8);
 ctx.fillText('右 +X',w-26,cy-5);
 // head
 ctx.beginPath();ctx.arc(X(0),Z(0),9,0,7);
 ctx.fillStyle='#2b4a63';ctx.fill();ctx.strokeStyle='#4fb3ff';ctx.lineWidth=1.5;ctx.stroke();
 ctx.beginPath();ctx.moveTo(cx-5,cy-4);ctx.lineTo(cx,cy-14);ctx.lineTo(cx+5,cy-4);
 ctx.closePath();ctx.fillStyle='#4fb3ff';ctx.fill();
 ctx.fillStyle='#6f859c';ctx.font='10px ui-monospace,Consolas,monospace';ctx.textAlign='left';
 ctx.fillText('HMD',cx+12,cy-12);
 // controllers
 const names=['左','右'];
 for(let i=0;i<2;i++){
  const p=s.mappedpos[i], on=s.conn[i]===1;
  const col=on?'#5ee39b':'#41505f';
  if(on){
   ctx.strokeStyle=col;ctx.globalAlpha=0.45;ctx.setLineDash([4,4]);
   ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(X(p[0]),Z(p[2]));ctx.stroke();
   ctx.setLineDash([]);ctx.globalAlpha=1;
  }
  ctx.beginPath();ctx.arc(X(p[0]),Z(p[2]),6,0,7);
  ctx.fillStyle=on?col:'#222e3a';ctx.fill();
  ctx.strokeStyle=col;ctx.lineWidth=1.4;ctx.stroke();
  const dx=p[0],dz=p[2],dist=Math.hypot(dx,dz);
  ctx.fillStyle=on?'#cfe3f7':'#4b5b6b';ctx.font='10px ui-monospace,Consolas,monospace';
  ctx.textAlign=X(p[0])>w*0.55?'right':'left';
  const ox=X(p[0])>w*0.55?-10:10;
  ctx.fillText(names[i]+' ('+dx.toFixed(2)+', '+dz.toFixed(2)+') d='+dist.toFixed(2),
    X(p[0])+ox,Z(p[2])-9);
 }
 ctx.textAlign='left';
 ctx.fillStyle='#6f859c';ctx.font='10px ui-monospace,Consolas,monospace';ctx.textAlign='left';
 ctx.fillText('眼高 y='+s.eye.toFixed(2)+'  手柄 y='+s.mappedpos[s.conn[1]===1?1:0][1].toFixed(2),10,h-10);
}

// ---------------------------------------------------------------- relative motion
const rest={raw:null,map:null};
function angBetween(a,b){
 const d=Math.abs(a[0]*b[0]+a[1]*b[1]+a[2]*b[2]+a[3]*b[3]);
 return 2*Math.acos(Math.min(1,d))*180/Math.PI;}
function axisText(a,b){
 if(!a)return '--';
 const d=qmul(b,qconj(a));
 let [w,x,y,z]=d; if(w<0){w=-w;x=-x;y=-y;z=-z;}
 const s=Math.hypot(x,y,z);
 if(s<2e-3)return '<span style="color:#5ee39b">静止</span>';
 const ang=2*Math.atan2(s,w)*180/Math.PI;
 let a3=[x/s,y/s,z/s], bi=0;
 for(let i=1;i<3;i++)if(Math.abs(a3[i])>Math.abs(a3[bi]))bi=i;
 const nm=['X','Y','Z'][bi], sg=a3[bi]>0?'+':'-';
 const clean=Math.abs(a3[bi])>0.92;
 const t=clean?('绕 <b>'+sg+nm+'</b> 轴 '):('绕 ['+a3.map(v=>v.toFixed(2)).join(' ')+'] ');
 return t+'<b>'+ang.toFixed(0)+'°</b>';
}
function updRest(){
 const hand=ST.conn[1]===1?1:0,qr=ST.raw[hand],qm=ST.mapped[hand];
 if(!rest.raw){rest.raw=qr.slice();rest.map=qm.slice();return;}
 if(angBetween(rest.raw,qr)<8){rest.raw=qr.slice();rest.map=qm.slice();}
}

// ---------------------------------------------------------------- ui
let ST=null,ui={idx:0,rb:1,lb:0,inv:0,ghost:1,px:0,py:0,pz:0};
const cv0=document.getElementById('cv0'),cv1=document.getElementById('cv1'),
      cv2=document.getElementById('cv2');
const selBasis=document.getElementById('basis');
fetch('/bases').then(r=>r.json()).then(bs=>{
 selBasis.innerHTML=bs.map((b,i)=>`<option value="${i}">${i}. ${b.label}</option>`).join('');
});
function setp(k,v){fetch('/set?'+k+(v!==undefined?('='+encodeURIComponent(v)):'')).then(r=>r.json()).then(d=>{
 if(d.msg&&d.msg.length)document.getElementById('msg').textContent=d.msg.join(' · ');
 if(d.state)render(d.state);});}
function readui(){
 ui.rb=document.getElementById('rb').checked?1:0;
 ui.lb=document.getElementById('lb').checked?1:0;
 ui.inv=document.getElementById('inv').checked?1:0;
 ui.ghost=document.getElementById('ghost').checked?1:0;
 setp('rbasis='+ui.rb+'&lbasis='+ui.lb+'&inv='+ui.inv);
}
['rb','lb','inv','ghost'].forEach(id=>document.getElementById(id).onchange=readui);
selBasis.onchange=()=>setp('idx',selBasis.value);
document.getElementById('capoff').onclick=()=>setp('capoff','1');
document.getElementById('capoffw').onclick=()=>setp('capoffw','1');
document.getElementById('mclr').onclick=()=>setp('mclr','1');
document.getElementById('clroff').onclick=()=>setp('clroff','1');
document.getElementById('recenter').onclick=()=>setp('recenter','1');
document.getElementById('pz0').onclick=()=>{for(const k of ['px','py','pz'])
 document.getElementById(k).value=0;ui.px=ui.py=ui.pz=0;setp('posz','1');};
for(const k of ['px','py','pz'])document.getElementById(k).oninput=e=>{
 ui[k]=parseFloat(e.target.value);setp(k,ui[k].toFixed(2));};
document.getElementById('free').onclick=()=>{
 const v=prompt('输入自由换基四元数 w x y z（例如 0 0 0.7071 0.7071）','0 0 0 1');
 if(v)setp('fq',v);};

// drag to orbit
for(const cv of [cv0,cv1]){
 let drag=false,lx=0,ly=0;
 cv.addEventListener('pointerdown',e=>{drag=true;lx=e.clientX;ly=e.clientY;cv.setPointerCapture(e.pointerId);});
 cv.addEventListener('pointermove',e=>{if(!drag)return;
  cam.yaw-=(e.clientX-lx)*0.008;cam.pitch+=(e.clientY-ly)*0.006;
  cam.pitch=Math.max(-1.35,Math.min(1.35,cam.pitch));lx=e.clientX;ly=e.clientY;});
 cv.addEventListener('pointerup',()=>drag=false);
 cv.addEventListener('dblclick',()=>{cam.yaw=0.62;cam.pitch=0.34;cam.dist=1.05;cam.zoom=1;});
 cv.addEventListener('wheel',e=>{e.preventDefault();
  cam.dist=Math.max(0.35,Math.min(3,cam.dist*(1+Math.sign(e.deltaY)*0.1)));},{passive:false});
}

function render(s){
 if(!s)return;ST=s;
 document.getElementById('rate').textContent=s.rate.toFixed(0)+' Hz 更新';
 const cn=document.getElementById('cn');
 const hand=s.conn[1]===1?1:0;
 cn.textContent='已连接 '+(['左','右'].filter((_,i)=>s.conn[i]===1).join('、')||'无');
 cn.className='pill '+(s.conn[hand]===1?'ok':'bad');
 document.getElementById('bs').textContent='F '+s.basis_label;
 const tag=s.conn[hand]===1?['左','右'][hand]:'（无数据）';
 document.getElementById('rawtag').textContent=tag;
 document.getElementById('maptag').textContent=tag;
 const qr=s.raw[hand],qm=s.mapped[hand];
 const t0=document.getElementById('t0'),t1=document.getElementById('t1');
 t0.innerHTML='<tr><th></th><th>RAW 四元数 w x y z</th><th>yaw/pitch/roll</th><th>前向 x y z</th></tr>'+
  '<tr><td class="pil">q</td><td class="v">'+qr.map(x=>x.toFixed(3)).join(' ')+'</td>'+
  '<td class="n">'+[qeuler(qr).yaw,qeuler(qr).pitch,qeuler(qr).roll].map(x=>x.toFixed(1)).join(' / ')+'</td>'+
  '<td class="w">'+qeuler(qr).f.map(x=>x.toFixed(2)).join(' ')+'</td></tr>';
 t1.innerHTML='<tr><th></th><th>OPENVR 四元数 w x y z</th><th>yaw/pitch/roll</th><th>前向 x y z</th></tr>'+
  '<tr><td class="pil">q</td><td class="v">'+qm.map(x=>x.toFixed(3)).join(' ')+'</td>'+
  '<td class="n">'+[qeuler(qm).yaw,qeuler(qm).pitch,qeuler(qm).roll].map(x=>x.toFixed(1)).join(' / ')+'</td>'+
  '<td class="w">'+qeuler(qm).f.map(x=>x.toFixed(2)).join(' ')+'</td></tr>';
 if(document.activeElement!==selBasis){selBasis.value=s.idx;
  document.getElementById('rb').checked=!!s.rbasis;
  document.getElementById('lb').checked=!!s.lbasis;
  document.getElementById('inv').checked=!!s.inv;}
}
function poll(){
 fetch('/state').then(r=>r.json()).then(s=>render(s)).catch(()=>{
  document.getElementById('cn').textContent='stream.py 未运行';
  document.getElementById('cn').className='pill bad';});
}
setInterval(poll,50);
requestAnimationFrame(function loop(){
 if(ST){
  updRest();
  const hand=ST.conn[1]===1?1:0,qr=ST.raw[hand],qm=ST.mapped[hand];
  drawScene(cv0,qr,null,'设备原始 (RAW)');
  drawScene(cv1,qm,ui.ghost?qr:null,'发送给 SteamVR');
  drawPos(cv2,ST);
  document.getElementById('mv0').innerHTML='相对静止：'+axisText(rest.raw,qr);
  document.getElementById('mv1').innerHTML='相对静止：'+axisText(rest.map,qm);
  const my=ST.mappedpos[hand][1],mx=ST.mappedpos[hand][0],mz=ST.mappedpos[hand][2];
  document.getElementById('mv2').innerHTML='手柄距头 '+Math.hypot(mx,my-ST.eye,mz).toFixed(2)+
   'm · 低于眼 '+(ST.eye-my).toFixed(2)+'m';
 }
 requestAnimationFrame(loop);});
poll();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype='application/json'):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', ctype + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        if u.path in ('/', '/index.html'):
            return self._send(HTML, 'text/html')
        if u.path == '/bases':
            return self._send(json.dumps([{'label': b['label']} for b in FRAMES]))
        if u.path == '/set':
            try:
                msg = apply_params(parse_qs(u.query))
            except Exception as e:
                msg = ['error: %s' % e]
            return self._send(json.dumps({'msg': msg, 'state': state()}))
        if u.path == '/state':
            return self._send(json.dumps(state()))
        return self._send(json.dumps({'error': 'not found'}))

    def do_POST(self):
        self.do_GET()


def state():
    return {
        'conn': S['conn'], 'raw': S['raw'], 'mapped': S['mapped'],
        'eye': S.get('eye',1.65), 'rawpos': S['rawpos'], 'mappedpos': S['mappedpos'],
        'keys': S['keys'], 'hmd': S['hmd'], 'rate': S['rate'],
        'base': list(qnorm(GET_BASE())),
        'idx': S['idx'], 'rbasis': S['rbasis'], 'lbasis': S['lbasis'], 'inv': S['inv'],
        'basis_label': FRAMES[S['idx']]['label'] if not S['fq'] else 'free',
        'off': S['off'], 'm': S['m'], 'posoff': S['posoff'], 'caps': S['caps'], 'solve': S['solve'],
    }


def start(get_base=None, port=PORT):
    if get_base:
        global GET_BASE
        GET_BASE = get_base
    load_cfg()
    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print('viz http://127.0.0.1:%d/  basis %d %s'
          % (port, S['idx'], FRAMES[S['idx']]['label']), flush=True)
    return srv


if __name__ == '__main__':
    print('bases', len(FRAMES))
    for k, b in enumerate(FRAMES):
        print(k, b['label'], [round(x, 3) for x in b['q']])
    # sanity: conjugating by F must equal applying q_mat(F) on both sides
    M = q_mat(FRAMES[7]['q']); R = q_mat((0.3, 0.5, -0.2, 0.788))
    lhs = q_mat(qframe((0.3, 0.5, -0.2, 0.788), FRAMES[7]['q']))
    rhs = [[sum(M[i][k] * sum(R[k][j] * M[l][j] for j in range(3)) for k in range(3))
            for l in range(3)] for i in range(3)]
    print('max err', max(abs(lhs[i][j] - rhs[i][j]) for i in range(3) for j in range(3)))

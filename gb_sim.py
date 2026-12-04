# gb_sim.py - GunBound WC projectile simulation, ported 1:1 from the client binary.
#
# Everything here mirrors the decompiled client (addresses in comments):
#   CreateBulletForMobile 0x0042F2E0  (bullet init, wind, gravity)
#   OBullet::vf06 0x0045D5D0 / vf05 0x0045C800 (move + 8px-step collision raster, refine 0x0045E6E0)
#   OBoomerBullet::vf06 0x004588E0      (Boomer lift + turn)
#   OWaterBullet / OScrewLaserBeam / ORayonLaser / ORollingBullet (weaving bullets)
#   fire handlers O*tankCharacter::vf07 (how many bullets, angle/power deltas)
#   muzzle 0x00443A80
# Positions are 24.8 fixed point; one step = one 50 ms logic tick.
from fractions import Fraction
import math
import struct

PHYS_DIV = 100


def trunc_div(a, b):            # x86 idiv: truncate toward zero
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def ftol(x):                    # _ftol 0x00544A9C: truncate toward zero
    return int(x)


def f32(x):                     # round a Python float to float32
    return struct.unpack('<f', struct.pack('<f', x))[0]


class Tables:
    """sin table float32[360] @0x0055F350, atan table int16[256][256] @0x005B59FE."""
    def __init__(self, sin, atan):
        self.sin = [f32(v) for v in sin]
        self.atan = atan

    def sind(self, a):
        return self.sin[a % 360]          # 0x00526BD0 (negative wraps)

    def cosd(self, a):
        return self.sin[(a + 90) % 360]   # 0x00526BF0

    def atand(self, x, y):              # 0x0052B7C0
        while x < -127 or x > 128 or y < -127 or y > 128:
            x = trunc_div(x, 2); y = trunc_div(y, 2)
        return self.atan[(y + 127) * 256 + (x + 127)]


def tprod(a, b, n):
    """ftol(float32 a * float32 b * int n), exact like the x87 FPU."""
    return ftol(Fraction(a) * Fraction(b) * n)


def tsum(c, s, sign, n):
    return ftol((Fraction(c) + sign * Fraction(s)) * n)


# --------------------------------------------------------------------------- spawn table
# [delay ticks, idx, dAngle, dPower] per bullet, traced from each tank's vf07 fire handler.
SPAWN = {
    4:  [[[0, 0, 0, 50], [4, 1, 0, -50], [9, 2, 1, 0], [14, 3, -1, 0]],
         [[0, 3, 1, -75], [0, 4, 1, 0], [0, 5, 1, 75], [0, 0, -1, -75], [0, 1, -1, 0], [0, 2, -1, 75]]],
    1:  [None, [[0, 0, 0, 0], [0, 1, 0, 0]]],
    3:  [None, [[0, 0, 0, 0], [0, 1, 0, 0], [0, 2, 0, 0]]],
    5:  [None, [[0, 0, 0, 0], [2, 1, 0, 0], [4, 2, 0, 0], [6, 3, 0, 0]]],
    6:  [[[0, 0, 0, 0], [0, 2, 0, 0], [0, 3, 0, 0]], [[0, 0, 0, 75], [0, 1, 0, -75]]],
    11: [None, [[0, 0, 0, 0], [0, 1, 0, 0]]],
    12: [[[0, 0, 2, 0]], None],
    13: [[[0, 0, 0, 10]], [[0, 0, 1, 50], [0, 1, 1, -50], [0, 2, -1, 50], [0, 3, -1, -50]]],
    15: [None, [[0, 1, 0, 0], [0, 2, 0, 0]]],
}


def spawn_plan(mobile, shot, A):
    if shot == 2 and mobile == 12:          # Grub SS: OGrubtankCharacter::vf07 case 10 @0x00474680 -> FUN_00431870(class 0xC)
        return [[0, 0, 2, 0]]               # angle = A + 2 (no side check), power untouched; vx/vy = cos/sin * P * 512 / 100
                                            # (asm @0x00432383 / 0x0043246A), same formula as make_bullet. Bounce = OMagePSSBullet.
    if shot == 2:
        return [[0, 0, 0, 0]]
    if mobile == 12 and shot == 1:          # Grub: "cmp A, 0x5A; jle" @0x00474854
        if A > 90:
            return [[0, 0, -1, 25], [0, 1, 0, 0], [0, 2, 1, -25], [0, 3, 2, -50]]
        return [[0, 0, 1, 25], [0, 1, 0, 0], [0, 2, -1, -25], [0, 3, -2, -50]]
    t = SPAWN.get(mobile)
    return (t and t[shot]) or [[0, 0, 0, 0]]


def muzzle(T, X, Y, facing_right, S, M, R):
    """0x00443A80: a = right ? M+S : 180-M-S ; point = (X + ftol(cos a*R), Y - ftol(sin a*R))."""
    a = M + S if facing_right else 180 - M - S
    return X + ftol(T.cosd(a) * R), Y - ftol(T.sind(a) * R)


# --------------------------------------------------------------------------- bullet
class Bullet:
    pass


def make_bullet(T, x, y, angle, power, gravity, wind_power, wind_angle):
    """0x004307A2..0x00430D22"""
    b = Bullet()
    p = f32(power)
    b.x = x * 256; b.y = y * 256
    b.vx = trunc_div(ftol(T.cosd(angle) * p * 512.0), PHYS_DIV)
    b.vy = trunc_div(ftol(T.sind(angle) * p * -512.0), PHYS_DIV)
    b.ax = trunc_div(ftol(T.cosd(wind_angle) * wind_power) * 256, PHYS_DIV)
    b.ay = trunc_div((gravity - ftol(T.sind(wind_angle) * wind_power)) * 256, PHYS_DIV)
    b.kind = 'normal'; b.wave = None; b.alive = True; b.hit = None; b.wait = 0
    b.tflag = False; b.tzone = None; b.tcount = 0
    b.angle0 = angle
    return b


def setup_class(b, mobile, shot, idx, lift):
    if mobile == 11 and shot == 1:            # Turtle Shot2: OWaterBullet
        b.kind = 'wave'; b.wave = 'water'; b.phase = (idx & 1) * 180
        b.A = 1000; b.counter = 0; b.rate = 5; b.cx = None
    elif mobile == 1 and shot == 1:           # Mage Shot2: OScrewLaserBeam
        b.kind = 'wave'; b.wave = 'screw'; b.phase = (idx & 1) * 180; b.cx = None
    elif mobile == 6 and shot == 0 and (idx & 7) != 0:   # Raon Shot1 side lasers: ORayonLaser
        b.kind = 'wave'; b.wave = 'rayon'; b.phase = (idx & 1) * 180; b.cx = None
    elif mobile == 3 and shot == 1 and idx not in (2, 10):  # Trico Shot2: ORollingBullet
        b.kind = 'wave'; b.wave = 'rolling'
        b.phase = (idx & 7) * 180 + b.angle0
        b.dir = -8 if b.angle0 < 91 else 8
        b.r = 2; b.cx = None
    elif mobile == 11 and shot == 2:          # Turtle SS: OTurtlePSSBullet (vf06 0x004A2B60)
        b.kind = 'tss'; b.counter = 0
    elif mobile == 2 and shot == 1:           # Nak Shot2: OQuakeBullet (vf05 0x00491B00, vf06 0x004928D0)
        b.kind = 'quake'; b.under = False
    elif mobile == 17 and shot < 2:           # J.Frog: OAmoebaBullet, crawler on impact (0x0043F180)
        b.kind = 'amoeba'; b.cdir = 1 if shot == 1 else -1
    elif mobile == 16 and shot < 2:           # Kalsiddon: OCarriorBullet (vf02 0x0045F780)
        b.kind = 'carrier'; b.armed = True; b.released = False
        b.n = 1 if shot == 0 else 2           # this[0xD2]
        b.spread = 60 if shot == 0 else 40    # this[0xD3]
        b.mspeed = 0x500 if shot == 0 else 0x4CD   # this[0xD4]
        if b.vy > 0:                          # CreateBulletForMobile 0x00430953: shot downward -> no release
            b.armed = False
    elif mobile == 5:                         # Boomer
        b.lift = lift; b.heading = 0; b.init = False; b.d = 0
        b.kind = 'boomer' if shot < 2 else 'boomerSS'
        # CreateBulletForMobile 0x00431433 (Shot1/2) and SS creator 0x00432F4E:
        # the boomerang turn is only enabled when the wind blows against the shot
        if b.ax <= 0 and b.vx < 0:
            b.enabled = False
        elif b.ax < 0:
            b.enabled = True
        else:
            b.enabled = b.vx <= 0
        if b.vx == 0:                         # 0x00431500
            b.enabled = False


def setup_extra(b, mobile, shot):
    """Classes whose vf05 is 0x0047A8D0 (terrain-only raster) or that use special SS logic."""
    if mobile == 7:                           # Lightning S1 OLightningBullet: step 3 ; S2 OSlashLightning
        if shot == 0:
            b.rstep = 3; b.rchars = False
        elif shot == 1:
            b.rchars = False
    elif mobile == 8 and shot in (1, 2):      # J.D S2 OCrystalBullet, SS OPSSCrystalBullet
        b.rchars = False
    elif mobile == 6 and shot == 1:           # Raon S2 OAirmineBullet (vf06 0x004528F0 rasters with step 2)
        b.rstep = 2; b.rchars = False
    elif mobile == 6 and shot == 2:           # Raon SS ORayonPSSBullet (mine placed at impact)
        b.rchars = False
    elif mobile == 17:                        # J.Frog OAmoebaBullet / OPSSAmoebaBullet
        b.rchars = False
    elif shot == 2 and mobile in (15, 2):     # Aduka SS 0x004515E0 / Nak SS 0x0048A8F0: proximity fuse
        b.kind = 'prox'; b.enemy_only = mobile == 15; b.direct = mobile == 2
        b.pticks = 0; b.px = b.x >> 8; b.py = b.y >> 8
    elif mobile == 12 and shot in (1, 2):     # Grub S2 OReflectBullet / SS OMagePSSBullet: bounce
        b.kind = 'reflect'; b.rcount = -1; b.tank = False
        b.rlimit = 44 if shot == 1 else 50    # 0x2C / 2*SEC(25)
        b.rtanks = shot == 1                  # SS raster 0x00486A40 ignores tanks
        b.rspeed_key = 'f69' if shot == 1 else 'f82'
    elif shot == 2 and mobile in (0, 5):      # Armor / Boomer SS: change at tick 36 (vf06 0x004546F0 /
        b.tf_tick = 36                        # 0x00459C10), then dmg x field81 %, radius x field82 %
    elif shot == 2 and mobile == 13:          # Dragon SS: 5 ODragonBaby on impact (vf08 0x004702F0)
        b.dragon = True
    elif shot == 2 and mobile == 16:          # Kalsiddon SS OBigFoot2PSSBullet (vf02 0x004574F0)
        b.kind = 'carrier'; b.ss = True; b.armed = b.vy <= 0; b.released = False


def calc_heading(T, b):                       # 0x0045E370
    a = T.atand(trunc_div(b.vx, 100), trunc_div(b.vy, 100))
    return trunc_div(a + 1, 3) * 3


# --------------------------------------------------------------------------- world
class World:
    """Terrain mask (non-zero = solid), map size, and character hit boxes."""
    def __init__(self, w, h, mask, boxes=(), tornados=()):
        self.w = w; self.h = h; self.mask = mask; self.boxes = list(boxes)
        self.tornados = list(tornados)       # [(centre x, width)] of OTornado objects (kind 500)
        self.chars = []                      # [(X, Y)] of all living tanks (J.Frog crawler slows near them)
        self.prox = []                       # [(X, Y, is_enemy)] hittable tanks for proximity fuses (Aduka/Nak SS)
        self.ex = {}                         # shooter extras: ss_radius (field 73), f81, f82 (SS block)
        self.hit_box = None                  # index of the box hit last (set by char_hit)

    def solid(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h and self.mask[y * self.w + x] != 0

    def char_hit(self, x, y):
        if not (0 <= x < self.w and 0 <= y < self.h):
            return False
        for i, (x0, x1, y0, y1) in enumerate(self.boxes):
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.hit_box = i
                return True
        return False


def _refine(W, start, cnt, sdir, slope, acc, step, xmajor, terrain, chars, cur):
    """0x0045E6E0: walk back one step and test every pixel."""
    if cnt == 0:
        return cur
    acc -= slope * step
    i = cnt - step
    if i >= cnt:
        return cur
    p = i * sdir + start
    while True:
        acc += slope
        q = acc >> 16
        x, y = (p, q) if xmajor else (q, p)
        if terrain and W.solid(x, y):
            return (x, y)
        if chars and W.char_hit(x, y):
            return (x, y)
        i += 1; p += sdir
        if i >= cnt:
            return cur


def _tornado_capture(W, b, sx):
    """vf05: FUN_00458540 - first sample whose x lies inside a tornado column (X-W/4, X+W/4)."""
    if b.tflag or not W.tornados:
        return
    for zx, zw in W.tornados:
        q = trunc_div(zw, 4)
        if zx - q < sx < zx + q:
            b.tzone = (zx, zw); b.tcount = 0; b.tflag = True
            return


def accel(b):
    """End of OBullet::vf06 (0x0045DF20..): normal v += a, or tornado behaviour.
    Returns True when the normal branch ran."""
    if not b.tflag or b.tzone is None:
        b.vx += b.ax; b.vy += b.ay
        return True
    if abs(b.vx) < 200:                       # keep |vx| >= 200, no gravity / wind inside
        b.vx = -200 if b.vx < 0 else 200
    zx, zw = b.tzone
    q = trunc_div(zw, 4)
    xp = b.x >> 8
    if xp < zx - q or xp > zx + q:             # reached the column edge
        b.tcount += 1
        if b.tcount < 3:
            b.vx = -b.vx                      # bounce back (twice)
        else:
            b.tflag = False                   # third time: leaves the tornado
    return False


def raster(W, b, step=8):
    """OBullet::vf05 0x0045C800 - samples every 8 pixels along the major axis."""
    ghost = getattr(b, 'ghost', False)     # overlay: passing through an obstacle (terrain ignored)
    rchars = getattr(b, 'rchars', True)    # False = 0x0047A8D0: terrain only, flies through tanks
    nx = b.x >> 8; ny = b.y >> 8
    ox = (b.x - b.vx) >> 8; oy = (b.y - b.vy) >> 8
    adx = abs(ox - nx); ady = abs(oy - ny)
    if ady + 1 < adx + 1:                    # x-major
        slope = trunc_div((ny - oy) * 0x10000, adx + 1)
        acc = oy << 16
        total = adx + step
        sdir = 1 if ox <= nx else -1
        cnt = 0; x = ox
        while cnt < total:
            acc += slope * step
            y = acc >> 16
            _tornado_capture(W, b, x)
            if not ghost and W.solid(x, y):
                return _refine(W, ox, cnt, sdir, slope, acc, step, True, True, False, (x, y))
            if rchars and W.char_hit(x, y):
                return _refine(W, ox, cnt, sdir, slope, acc, step, True, False, True, (x, y))
            cnt += step; x += sdir * step
    else:                                    # y-major
        slope = trunc_div((nx - ox) * 0x10000, ady + 1)
        acc = ox << 16
        total = ady + step
        sdir = 1 if oy <= ny else -1
        cnt = 0; y = oy
        while cnt < total:
            acc += slope * step
            x = acc >> 16
            _tornado_capture(W, b, x)
            if not ghost and W.solid(x, y):
                return _refine(W, oy, cnt, sdir, slope, acc, step, False, True, False, (x, y))
            if rchars and W.char_hit(x, y):
                return _refine(W, oy, cnt, sdir, slope, acc, step, False, False, True, (x, y))
            cnt += step; y += sdir * step
    return None


def _out(W, x, y):
    return x < 0 or x >= W.w or y >= W.h or y < -1000


def boomer_pre(T, b):
    if not b.enabled:
        b.heading = 0
    else:
        if not b.init:
            b.heading = calc_heading(T, b); b.init = True
            b.d = 1 if b.heading < 90 else -1
        if b.d == 0:
            b.heading = calc_heading(T, b)
    lx = trunc_div(ftol(T.cosd(b.heading + 90) * 256 * b.lift), 100)
    ly = -trunc_div(ftol(T.sind(b.heading + 90) * 256 * b.lift), 100)
    if ly > 0:
        ly = -ly; lx = -lx
    if not b.tflag:                          # no lift inside a tornado
        b.vx += lx; b.vy += ly


def wave_offset(T, b):
    if b.wave == 'rolling':
        c = T.cosd(b.phase); s = T.sind(b.phase); n = b.r * 256
        return tsum(c, s, 1, n), tsum(c, s, -1, n)
    a = (calc_heading(T, b) + 90) % 360
    sp = T.sind(b.phase)
    if b.wave == 'water':
        return (trunc_div(tprod(T.cosd(a), sp, b.A) * 256, PHYS_DIV),
                trunc_div(-tprod(T.sind(a), sp, b.A) * 256, PHYS_DIV))
    return tprod(T.cosd(a), sp, 13) * 256, -tprod(T.sind(a), sp, 13) * 256


def step_wave(T, W, b):
    if b.wave == 'rayon':
        b.phase = (b.phase + 40) % 360
    if b.cx is None:
        b.cx = b.x; b.cy = b.y; b.px = b.x; b.py = b.y
    else:
        b.x = b.cx; b.y = b.cy
    b.cx += b.vx; b.cy += b.vy; b.x += b.vx; b.y += b.vy
    ox, oy = wave_offset(T, b)
    b.x += ox; b.y += oy
    svx, svy = b.vx, b.vy
    b.vx = b.x - b.px; b.vy = b.y - b.py; b.px = b.x; b.py = b.y
    hit = raster(W, b)
    b.vx, b.vy = svx, svy
    if hit:
        b.alive = False; b.hit = hit; return hit
    accel(b)
    if _out(W, b.x >> 8, b.y >> 8):
        b.alive = False; return 'out'
    if b.wave == 'water':
        b.phase = (b.rate + b.phase) % 360
        if b.counter < 10:
            b.A += 200; b.rate += 4
        else:
            b.A = max(0, b.A - 20); b.rate = max(0, b.rate - 1)
        b.counter += 1
    elif b.wave == 'screw':
        b.phase = (b.phase + 40) % 360
    elif b.wave == 'rolling':
        b.r = min(30, b.r + 2)
        b.phase = int(__import__('math').fmod(b.phase + b.dir, 360))   # C remainder
    return None


def step(T, W, b):
    if b.wait > 0:
        b.wait -= 1; return None
    if b.kind == 'wave':
        return step_wave(T, W, b)
    boomer = b.kind in ('boomer', 'boomerSS')
    if boomer:
        boomer_pre(T, b)
    b.x += b.vx; b.y += b.vy
    hit = raster(W, b, getattr(b, 'rstep', 8))
    if hit:
        b.alive = False; b.hit = hit; return hit
    normal = accel(b)
    if boomer:
        if normal and b.vy > 0:
            b.d = 0
        if b.enabled:                         # 0x004596B1
            b.heading += b.d
            if (b.d == 1 and b.heading >= 90) or (b.d == -1 and b.heading <= 90):
                b.d = 0; b.vy = 0
    if _out(W, b.x >> 8, b.y >> 8):
        b.alive = False; return 'out'
    return None


# --------------------------------------------------------------------------- special classes
def fast_sqrt(n):
    """FUN_00438790 0x004388E0: float32 bit trick + table @0x00822C20, then ftol."""
    import gb_tables
    f = struct.unpack('<I', struct.pack('<f', float(n)))[0]
    if f == 0:
        return 0
    r = ((((f + 0xC0800000) & 0xFFFFFFFF) >> 1) + 0x3F800000) & 0x7F800000 | gb_tables.SQRT_TAB[(f >> 8) & 0xFFFF]
    return ftol(struct.unpack('<f', struct.pack('<I', r & 0xFFFFFFFF))[0])


def _copy_basic(b):
    c = Bullet()
    c.kind = 'normal'; c.wave = None; c.alive = True; c.hit = None; c.wait = 0
    c.tflag = False; c.tzone = None; c.tcount = 0
    return c


def turtle_ss_split(T, b, count=6):
    """FUN_00438790(bullet, 6): `count` OBullets fanned 6 deg apart around the heading,
    same speed, double wind/gravity."""
    speed = fast_sqrt(b.vx * b.vx + b.vy * b.vy)
    heading = calc_heading(T, b)
    sp = f32(speed)
    out = []
    a = heading - 3 * count
    for i in range(count):
        c = _copy_basic(b)
        c.x, c.y = b.x, b.y
        c.vx = ftol(T.cosd(a) * sp)
        c.vy = -ftol(T.sind(a) * sp)
        c.ax, c.ay = b.ax * 2, b.ay * 2
        c.angle0 = a
        out.append(c)
        a += 6
    return out


def raster_quake(W, b, step=8):
    """OQuakeBullet::vf05 0x00491B00. Returns ('hit', (x,y)), ('dig', (x,y)) or None."""
    nx = b.x >> 8; ny = b.y >> 8
    ox = (b.x - b.vx) >> 8; oy = (b.y - b.vy) >> 8
    adx = abs(ox - nx); ady = abs(oy - ny)
    if ady + 1 < adx + 1:
        acc = oy << 16
        if nx < ox: x = ox - 1; d = -1
        else: x = ox + 1; d = 1
        total = adx + step
        slope = trunc_div((ny - oy) * 0x10000, adx + 1) * step
        d *= step; cnt = 0
        while True:
            acc += slope; y = acc >> 16
            if not b.under:
                _tornado_capture(W, b, x)
            if b.under and (not W.solid(x, y) or W.char_hit(x, y)):
                return ('hit', (x, y))
            if not b.under and W.solid(x, y):
                return ('dig', (x, y))
            cnt += step; x += d
            if cnt >= total:
                return None
    else:
        acc = ox << 16
        if ny < oy: y = oy - 1; d = -1
        else: y = oy + 1; d = 1
        total = ady + step
        slope = trunc_div((nx - ox) * 0x10000, ady + 1) * step
        d *= step; cnt = 0
        while True:
            acc += slope; x = acc >> 16
            if not b.under:
                _tornado_capture(W, b, x)
            if b.under and not W.solid(x, y):
                return ('hit', (x, y))
            if not b.under and W.solid(x, y):
                return ('dig', (x, y))
            cnt += step; y += d
            if cnt >= total:
                return None


def step_quake(T, W, b):
    b.x += b.vx; b.y += b.vy
    r = raster_quake(W, b)
    if r:
        kind, (hx, hy) = r
        b.x, b.y = hx << 8, hy << 8
        if kind == 'hit':
            b.alive = False; b.hit = (hx, hy); return (hx, hy)
        b.under = True                         # went underground
        b.vy = trunc_div(b.vy, 2)
    if not b.tflag or b.tzone is None:
        if not b.under:
            b.vx += b.ax; b.vy += b.ay
        else:
            b.vy -= 0xC400 // 100              # rises 501 per tick, no wind
    else:
        accel(b)                               # tornado branch (no accel)
    if _out(W, b.x >> 8, b.y >> 8):
        b.alive = False; return 'out'
    return None


class Crawler:
    """OAmoeba (J.Frog): walks along the terrain surface; FUN_0048CEF0 / OAmoeba::vf02 0x00453A80."""
    def __init__(self, x, y, d):
        self.x, self.y, self.dir, self.o, self.t = x, y, d, 0, 0
        self.alive = True


def crawl(W, c, steps):
    M = W.solid
    x, y, d = c.x, c.y, c.dir
    moved = turns = 0
    while moved < steps:
        if turns > 6:
            break
        o = c.o
        if o == 0:
            x += d; a = M(x, y - 1); p = M(x, y); q = M(x, y + 1)
        elif o == 1:
            x -= d; a = M(x, y + 1); p = M(x, y); q = M(x, y - 1)
        elif o == 2:
            y -= d; a = M(x - 1, y); p = M(x, y); q = M(x + 1, y)
        else:
            y += d; a = M(x + 1, y); p = M(x, y); q = M(x - 1, y)
        if (not a and not p) or (a and not p):
            if not q:                          # lost the surface: wrap around the corner
                turns += 1
                if o == 0: c.o = 3 if d == 1 else 2; x -= d
                elif o == 1: c.o = 2 if d == 1 else 3; x += d
                elif o == 2: y += d; c.o = 0 if d == 1 else 1
                else: y -= d; c.o = 1 if d == 1 else 0
                continue
            moved += 1
        elif not a:                            # a == 0, p solid
            moved += 1
        else:                                  # blocked ahead: climb the wall
            turns += 1
            if o == 0: c.o = 2 if d == 1 else 3; x -= d
            elif o == 1: c.o = 3 if d == 1 else 2; x += d
            elif o == 2: y += d; c.o = 1 if d == 1 else 0
            else: y -= d; c.o = 0 if d == 1 else 1
    c.x, c.y = x, y
    if turns > 6:
        c.t = 100                              # stuck -> explodes next tick


def crawler_tick(W, c):
    """Returns 'boom' when it explodes (after 31 moves)."""
    if c.t > 30:
        c.alive = False
        return 'boom'
    c.t += 1
    near = any(int(math.sqrt((X - c.x) ** 2 + ((Y - c.y) - 10) ** 2)) < 24 for X, Y in W.chars)
    crawl(W, c, 2 if near else 5)
    return None


def make_homing(T, carrier, angle, speed, turn=60):
    """FUN_004365E0 -> OHommingBullet (ctor 0x00475190)."""
    h = _copy_basic(carrier)
    h.kind = 'homing'
    h.x, h.y = carrier.x, carrier.y
    sp = f32(speed)
    h.vx = trunc_div(ftol(T.cosd(angle) * sp) << 9, 100)
    h.vy = trunc_div(ftol(T.sind(angle) * sp) * -512, 100)
    h.ax = h.ay = 0
    h.spd = speed            # 0x348
    h.turn = turn            # 0x34C (carrier this[0xD5] = 0x3C, homing-carrier this[0xD6] = 0x50)
    h.ang = angle * 20       # 0x350
    h.dacc = -128            # 0x354
    h.dturn = -2             # 0x358
    h.after = 0              # 0x35C ticks since the carrier crashed
    h.lock = None            # 0x360/0x364
    h.ctx = carrier.ctx
    return h


def step_homing(T, W, h):
    """OHommingBullet::vf06 0x00475220 + vf02 0x00476240. Steers toward the carrier position."""
    h.x += h.vx; h.y += h.vy
    hit = raster(W, h)
    if hit:
        h.alive = False; h.hit = hit; return hit
    ctx = h.ctx
    if ctx['crashed'] and h.after >= 41 and h.lock is None:
        h.alive = False; h.hit = (h.x >> 8, h.y >> 8); return h.hit   # explodes in the air
    xp, yp = h.x >> 8, h.y >> 8
    if not h.tflag or h.tzone is None:
        tx, ty = ctx['pos']
        av = T.atand(trunc_div(h.vx, 100), trunc_div(h.vy, 100))
        at = T.atand(tx - xp, ty - yp)
        diff = abs(av - at)
        if ctx['crashed'] and h.lock is None and diff * 20 < h.turn:
            h.lock = (tx - xp, ty - yp); h.dturn = -15
        t = min(diff * 20, h.turn)
        if (tx - xp) * h.vy - (ty - yp) * h.vx >= 0:
            t = -t
        h.ang += t
        if h.spd > 0:
            a = trunc_div(h.ang, 20)
            h.vx = trunc_div(ftol(T.cosd(a) * h.spd) << 8, 50)
            h.vy = trunc_div(ftol(T.sind(a) * h.spd) << 8, 50)
    else:
        accel(h)
    if _out(W, h.x >> 8, h.y >> 8):
        h.alive = False; return 'out'
    # vf02
    if h.dacc < 0:
        h.spd -= trunc_div(h.spd, 7)
    else:
        h.spd += h.dacc
    h.turn = max(0, min(200, h.turn + h.dturn))
    if h.dacc < 0 and h.spd < 0x80:
        h.dacc, h.dturn = 0x37, 10
    if ctx['crashed']:
        h.after += 1
    return None


OBSTACLE_MAX = 1000        # through-mode: terrain is ignored completely (line runs to the map edge)
NO_THROUGH = (2, 17)       # Nak (digger) and J.Frog (crawler) keep their own terrain behaviour


def _is_obstacle(b, hit, mx):
    """Overlay helper: in through-mode every terrain contact is passed (only tanks stop the line)."""
    return True


def make_hcarrier(T, parent, angle):
    """FUN_004376C0 -> OHommingCarriorBullet (ctor 0x00476300): Kalsiddon SS sub-carrier.
    Homes on the SS bullet, after 30 ticks releases 2 homing missiles (heading +-30)."""
    h = make_homing(T, parent, angle, 0x600, 0x50)
    h.kind = 'hcarrier'
    h.count = 0; h.done = False
    h.myctx = {'pos': (h.x >> 8, h.y >> 8), 'crashed': False}
    h.spawn = None
    return h


def step_hcarrier(T, W, h):
    """vf06 0x00477040 + vf02 0x00478150."""
    h.x += h.vx; h.y += h.vy
    hit = raster(W, h)
    if hit:
        h.alive = False; h.hit = hit; h.myctx['crashed'] = True; return hit
    xp, yp = h.x >> 8, h.y >> 8
    h.myctx['pos'] = (xp, yp)
    ctx = h.ctx
    if not h.tflag or h.tzone is None:
        tx, ty = ctx['pos']
        av = T.atand(trunc_div(h.vx, 100), trunc_div(h.vy, 100))
        at = T.atand(tx - xp, ty - yp)
        diff = abs(av - at)
        if ctx['crashed'] and h.lock is None and diff * 20 < h.turn:
            h.lock = (tx - xp, ty - yp); h.dturn = -15
        t = min(diff * 20, h.turn)
        if (tx - xp) * h.vy - (ty - yp) * h.vx >= 0:
            t = -t
        h.ang += t
        if h.spd > 0:
            a = trunc_div(h.ang, 20)
            h.vx = trunc_div(ftol(T.cosd(a) * h.spd) << 8, 50)
            h.vy = trunc_div(ftol(T.sind(a) * h.spd) << 8, 50)
    else:
        accel(h)
    if _out(W, xp, yp):
        h.alive = False; h.myctx['crashed'] = True; return 'out'
    # vf02
    h.count += 1
    if h.count == 30:
        a = trunc_div(h.ang, 20)
        h.spawn = []
        for ang in (a + 30, a - 30):
            m = make_homing(T, h, ang, 0x600, 0x50)
            m.ctx = h.myctx
            h.spawn.append(m)
        h.done = True
    if h.dacc < 0:
        h.spd -= trunc_div(h.spd, 6)
    else:
        h.spd += h.dacc
    h.turn = max(0, min(200, h.turn + h.dturn))
    if h.dacc < 0 and h.spd < 0x80:
        h.dacc, h.dturn = 0x37, 10
    return None


def _isqrt_lt(d2, r):
    return int(math.sqrt(d2)) < r


def step_prox(T, W, b):
    """Aduka SS (vf05 0x004515E0) / Nak SS (0x0048A8F0): no terrain collision; explodes when a tank
    is within radius/div of the bullet (div 4 for 11 ticks, then 3, vf02 0x00452800).
    Nak SS also explodes on a direct tank hit."""
    b.x += b.vx; b.y += b.vy
    b.pticks += 1
    div = 4 if b.pticks <= 11 else 3
    R = W.ex.get('ss_radius', 0)
    r = trunc_div(R, div) if R > 0 else 0
    if r > 0:
        for X, Y, enemy in W.prox:                   # FUN_0042A780: |(X, Y-10) - (px, py)| < r
            if b.enemy_only and not enemy:
                continue
            dx = X - b.px; dy = (Y - b.py) - 10
            if _isqrt_lt(dx * dx + dy * dy, r):
                b.alive = False; b.hit = (b.px, b.py); return b.hit
    if b.direct:
        b.ghost = True                               # direct tank hit only (terrain ignored)
        hit = raster(W, b)
        if hit:
            b.alive = False; b.hit = hit; return hit
    b.px, b.py = b.x >> 8, b.y >> 8
    accel(b)
    if _out(W, b.px, b.py):
        b.alive = False; return 'out'
    return None


# ---- Grub reflect -----------------------------------------------------------
def _flat(W, x, y):
    return W.mask[y * W.w + x] if 0 <= y * W.w + x < len(W.mask) else 1


def probe_down(W, x, y):                      # 0x004479D0: first solid row from y downward
    if not (0 <= x < W.w):
        return 10000
    y = max(0, y)
    while y < W.h:
        if W.mask[y * W.w + x]:
            return y
        y += 1
    return 10000


def probe_up(W, x, y):                        # 0x00447A20: first solid row from y upward
    if not (0 <= x < W.w):
        return -10000
    y = min(y, W.h - 1)
    while y >= 0:
        if W.mask[y * W.w + x]:
            return y
        y -= 1
    return -10000


def probe_left(W, x, y):                      # 0x00447A60: scan left in row y (no lower bound, flat index)
    if not (0 <= y < W.h):
        return -10000
    x = min(x, W.w - 1)
    if x < 0:
        return -10000
    while not _flat(W, x, y):
        x -= 1
    return x


def probe_right(W, y, x):                     # 0x00447AA0 (ECX = row, EAX = start x)
    if not (0 <= y < W.h):
        return x
    x = max(0, x)
    if x < W.w:
        while not _flat(W, x, y):
            x += 1
    return x


def surface_angle(T, W, X, Y):
    """FUN_0049ACF0: tangent angle of the surface at (X, Y) -> (ok, angle)."""
    if X == 0 or X == W.w - 1:
        return True, 90
    if Y == -275:
        return True, 180
    if Y == W.h - 1:
        return True, 0
    a, b, c = probe_down(W, X, Y - 6), probe_down(W, X - 4, Y - 6), probe_down(W, X + 4, Y - 6)
    if not (a == Y - 6 or b > Y + 10 or c > Y + 10 or b == Y - 6 or c == Y - 6):
        return True, (0 if b == c else T.atand(8, c - b))
    a, b, c = probe_up(W, X, Y + 6), probe_up(W, X - 4, Y + 6), probe_up(W, X + 4, Y + 6)
    if not (a == Y + 6 or b < Y - 10 or c < Y - 10 or b == Y + 6 or c == Y + 6):
        return True, (180 if b == c else T.atand(8, c - b))
    a, b, c = probe_right(W, Y, X - 6), probe_right(W, Y - 4, X - 6), probe_right(W, Y + 4, X - 6)
    if not (a == X - 6 or b > X + 10 or c > X + 10 or b == X - 6 or c == X - 6):
        return True, (90 if b == c else T.atand(b - c, 8))
    a, b, c = probe_left(W, X + 6, Y), probe_left(W, X + 6, Y - 4), probe_left(W, X + 6, Y + 4)
    if not (a == X + 6 or b < X - 10 or c < X - 10 or b == X + 6 or c == X + 6):
        return True, (90 if b == c else T.atand(b - c, 8))
    return False, None


def raster_reflect(W, b, step=8):
    """OReflectBullet::vf05 0x00498A60 / OMagePSSBullet::vf05 0x00486A40.
    Returns ('ground'|'edge'|'tank', (x, y)) or None.  Map edges (x 0..w-1, y -275..h-1) bounce too."""
    nx = b.x >> 8; ny = b.y >> 8
    ox = (b.x - b.vx) >> 8; oy = (b.y - b.vy) >> 8
    adx = abs(nx - ox); ady = abs(ny - oy)

    def edge(x, y):
        return x < 0 or x > W.w - 1 or y < -275 or y > W.h - 1

    def clamp(x, y):
        return min(max(x, 0), W.w - 1), min(max(y, -275), W.h - 1)

    if ady + 1 < adx + 1:
        slope = trunc_div((ny - oy) * 0x10000, adx + 1)
        acc = oy << 16
        sdir = -1 if nx < ox else 1
        start = ox + sdir
        x = start; cnt = 0; total = adx + step
        while cnt < total:
            acc += slope * step
            y = acc >> 16
            _tornado_capture(W, b, x)
            if 0 <= x < W.w and 0 <= y < W.h and W.mask[y * W.w + x]:
                return 'ground', _refine(W, start, cnt, sdir, slope, acc, step, True, True, False, (x, y))
            if b.rtanks and W.char_hit(x, y):
                return 'tank', _refine(W, start, cnt, sdir, slope, acc, step, True, False, True, (x, y))
            if edge(x, y):
                return 'edge', clamp(x, y)
            cnt += step; x += sdir * step
    else:
        slope = trunc_div((nx - ox) * 0x10000, ady + 1)
        acc = ox << 16
        sdir = -1 if ny < oy else 1
        start = oy + sdir
        y = start; cnt = 0; total = ady + step
        while cnt < total:
            acc += slope * step
            x = acc >> 16
            _tornado_capture(W, b, x)
            if edge(x, y):
                return 'edge', clamp(x, y)
            if b.rtanks and W.char_hit(x, y):
                return 'tank', _refine(W, start, cnt, sdir, slope, acc, step, False, False, True, (x, y))
            if 0 <= x < W.w and 0 <= y < W.h and W.mask[y * W.w + x]:
                return 'ground', _refine(W, start, cnt, sdir, slope, acc, step, False, True, False, (x, y))
            cnt += step; y += sdir * step
    return None


def step_reflect(T, W, b):
    """OReflectBullet::vf06 0x00499B50 (+vf02 0x0049AC60) / OMagePSSBullet::vf06 0x004878B0.
    Bounces off ground and map edges with speed field (69 S2 / 82 SS) along the mirrored direction,
    explodes on a tank (S2), inside a tornado, or 44/50 ticks after the first bounce."""
    b.steps = getattr(b, 'steps', 0) + 1
    b.x += b.vx; b.y += b.vy
    r = raster_reflect(W, b)
    crashed = False
    if r:
        what, (hx, hy) = r
        b.x, b.y = hx << 8, hy << 8
        if what == 'tank':
            b.tank = True
        else:
            crashed = True
    if crashed or b.tank or b.rcount == b.rlimit:
        X, Y = b.x >> 8, b.y >> 8
        if b.rcount >= b.rlimit or b.tflag or b.tank or getattr(b, 'first_only', False):
            b.alive = False; b.hit = (X, Y); return b.hit      # first_only: main line = first landing, no rolling
        if not (X == 0 or X == W.w - 1 or Y == -275 or Y == W.h - 1):
            l = probe_left(W, X + 8, Y)
            if l != X + 8 and l != -10000:
                X = l + 1
            rr = probe_right(W, Y, X - 8)
            if rr != X - 8 and rr != 10000:
                X = rr - 1
            b.x = X << 8
            if probe_down(W, X, Y) != 10000:
                d = probe_down(W, X, Y - 8)
                if d != Y - 8 and d != 10000:
                    Y = d - 1
                u = probe_up(W, X, Y + 8)
                if u != Y + 8 and u != -10000:
                    Y = u + 1
                b.y = Y << 8
        if b.rcount == -1:
            b.rcount = 0
        ok, n = surface_angle(T, W, X, Y)
        b.vx, b.vy = -b.vx, -b.vy
        h = calc_heading(T, b)
        ang = (2 * (n + 90) - h) if ok else h
        sp = f32(W.ex.get(b.rspeed_key) or 0)
        b.vx = ftol(T.cosd(ang) * sp)
        b.vy = ftol(-(T.sind(ang) * sp))
        b.bounces = getattr(b, 'bounces', 0) + 1
        if b.bounces == 1:
            b.first_bounce = b.steps              # path index of the first bounce (pts[0] = muzzle, 1 point / tick)
    accel(b)
    if b.rcount != -1:                        # vf02 after vf06
        b.rcount += 1
    if _out(W, b.x >> 8, b.y >> 8):
        b.alive = False; return 'out'
    return None


def dragon_babies(T, W, hit):
    """ODragonPSSBullet::vf08 0x004702F0 / FUN_00440350: 5 ODragonBaby around the impact flying back
    to it at 2560/256 = 10 px per tick."""
    st, d = W.ex.get('f81'), W.ex.get('f82')
    if not st or not d:
        return []
    out = []
    a = (45 - st) * 2
    for _k in range(5):
        c = Bullet()
        c.kind = 'normal'; c.wave = None; c.alive = True; c.hit = None; c.wait = 0
        c.tflag = False; c.tzone = None; c.tcount = 0
        bx = hit[0] + ftol(T.cosd(a) * f32(d)); by = hit[1] - ftol(T.sind(a) * f32(d))
        c.x, c.y = bx << 8, by << 8
        c.vx = ftol(T.cosd(a + 180) * 2560.0); c.vy = ftol(T.sind(a + 180) * -2560.0)
        c.ax = c.ay = 0
        c.angle0 = a + 180
        out.append(c)
        a += st
    return out


def simulate(T, W, mobile, shot, X, Y, facing_right, S, A, power, M, R, gravity,
             wind_power, wind_angle, lift=0, max_ticks=800, through=False, only=None):
    """only=i (solver): fly just bullet i of the spawn plan and skip branches (missile release,
    dragon babies) - the 'main line' only, much faster.
    through=True (overlay): bullets pass terrain obstacles in front of them and keep flying;
    meta['obst'] = [(index in pts, (x, y))] where that happened."""
    """Return list of paths: (points [(x,y)...], end (x,y) or None, box index or None).
    Bullets that split / release / crawl add their children as extra paths."""
    mx, my = muzzle(T, X, Y, facing_right, S, M, R)
    live = []                                   # [bullet, points]
    plan = spawn_plan(mobile, shot, A)
    if only is not None:
        plan = [plan[only if 0 <= only < len(plan) else 0]]
    branch = only is None
    for pi_, (delay, idx, dA, dP) in enumerate(plan):
        a = A + dA
        b = make_bullet(T, mx, my, a, power + dP, gravity, wind_power, wind_angle)
        b.idx = idx; b.wait = delay
        b.plan_i = only if only is not None else pi_
        b.first_only = only is not None and mobile == 12 and shot == 1    # Grub S2 main line: no bounce phase
        setup_class(b, mobile, shot, idx, lift)
        setup_extra(b, mobile, shot)
        live.append([b, [(mx, my)]])
    through = through and mobile not in NO_THROUGH
    paths = []
    W.meta = []                                 # per path: {'kind', 'tick' (end), 'age' (ticks since spawn)}
    tick = [0]

    def add(path, obj=None):
        paths.append(path)
        kind = getattr(obj, 'kind', 'crawler') if obj is not None else '?'
        tip = None
        obst = list(getattr(obj, 'obst', [])) if obj is not None else []
        if obj is not None and not isinstance(obj, Crawler):
            tip = (obj.x >> 8, obj.y >> 8)              # where the bullet really is (8.8 fixed)
        tf = None
        ft = getattr(obj, 'tf_tick', None)
        pts_ = path[0]
        if ft and tick[0] - getattr(obj, 'born', 0) >= ft and len(pts_) > ft - 1:
            tf = pts_[ft - 1]                           # position when the shell changes form
        W.meta.append({'kind': kind, 'tick': tick[0], 'age': tick[0] - getattr(obj, 'born', 0),
                       'tip': tip, 'obst': obst, 'tf': tf, 'plan': getattr(obj, 'plan_i', None),
                       'bounce': getattr(obj, 'first_bounce', None)})

    def finish(pts, hit, obj=None):
        box = None
        if hit:
            pts.append(hit)
            if getattr(obj, 'ghost', False) or not W.solid(*hit):
                box = W.hit_box
        add((pts, hit, box), obj)

    for _t in range(max_ticks):
        tick[0] = _t + 1
        if not live:
            break
        nxt = []
        for item in live:
            b, pts = item
            W.hit_box = None
            if isinstance(b, Crawler):
                r = crawler_tick(W, b)
                pts.append((b.x, b.y))
                if r == 'boom':
                    add((pts, (b.x, b.y), None), b)
                else:
                    nxt.append(item)
                continue
            if b.kind == 'tss' and b.wait <= 0:
                b.counter += 1
                if b.counter == 44:             # "change" animation, then split (0x004A2BA1)
                    for c in turtle_ss_split(T, b):
                        nxt.append([c, [(b.x >> 8, b.y >> 8)]])
                    add((pts, None, None), b)
                    continue
            snap = b.__dict__.copy() if through and b.kind not in ('quake', 'amoeba', 'prox', 'reflect') else None
            for _try in range(2):
                if b.kind == 'quake' and b.wait <= 0:
                    r = step_quake(T, W, b)
                elif b.kind == 'homing':
                    r = step_homing(T, W, b)
                elif b.kind == 'hcarrier':
                    r = step_hcarrier(T, W, b)
                elif b.kind == 'prox':
                    r = step_prox(T, W, b)
                elif b.kind == 'reflect':
                    r = step_reflect(T, W, b)
                else:
                    r = step(T, W, b)
                if (snap is None or r is None or r == 'out' or not W.solid(*r)
                        or len(snap.get('obst', ())) >= OBSTACLE_MAX or not _is_obstacle(b, r, mx)):
                    break
                o = list(snap.get('obst', ())) + [(len(pts), r)]
                b.__dict__.clear(); b.__dict__.update(snap)    # redo this tick, terrain ignored
                b.obst = o; b.ghost = True
                W.hit_box = None
            if getattr(b, 'ghost', False) and r is None and not W.solid(b.x >> 8, b.y >> 8):
                b.ghost = False                                # back in the air: terrain counts again
            if b.kind == 'carrier':
                ctx = b.ctx if hasattr(b, 'ctx') else None
                if ctx is None:
                    b.ctx = ctx = {'pos': (b.x >> 8, b.y >> 8), 'crashed': False}
                if r is None:
                    ctx['pos'] = (b.x >> 8, b.y >> 8)     # DAT_00870368/36C
                    if branch and b.armed and b.vy >= 1:   # vf02: release when it starts falling
                        a0 = T.atand(trunc_div(b.vx, 100), trunc_div(b.vy, 100))
                        if getattr(b, 'ss', False):      # 4x OHommingCarriorBullet: +30 -30 +90 -90
                            for ang in (a0 + 30, a0 - 30, a0 + 90, a0 - 90):
                                h = make_hcarrier(T, b, ang)
                                h.ctx = ctx
                                h.born = tick[0]
                                nxt.append([h, [(b.x >> 8, b.y >> 8)]])
                        else:
                            for i in range(1, b.n + 1):
                                for ang in (a0 + b.spread * i, a0 - b.spread * i):
                                    h = make_homing(T, b, ang, b.mspeed)
                                    h.born = tick[0]
                                    nxt.append([h, [(b.x >> 8, b.y >> 8)]])
                        b.armed = False; b.released = True
                elif b.released:
                    ctx['crashed'] = True                # harmless carrier just vanishes
                    if r == 'out':
                        finish(pts, None, b)
                    else:
                        add((pts + [r], None, None), b)
                    continue
            if getattr(b, 'spawn', None):
                for c in b.spawn:
                    c.born = tick[0]
                    nxt.append([c, [(b.x >> 8, b.y >> 8)]])
                b.spawn = None
            if r is None:
                if b.wait <= 0:
                    pts.append((b.x >> 8, b.y >> 8))
                nxt.append(item)
                continue
            hit = None if r == 'out' else r
            if b.kind == 'hcarrier' and b.done:         # released already: vanishes without damage
                add((pts + ([r] if hit else []), None, None), b)
                continue
            if branch and hit and getattr(b, 'dragon', False):
                for c in dragon_babies(T, W, hit):
                    c.born = tick[0]
                    nxt.append([c, [(c.x >> 8, c.y >> 8)]])
            if b.kind == 'amoeba' and hit:              # crash -> crawler at the impact point
                pts.append(hit)
                add((pts, None, None), b)
                cr = Crawler(hit[0], hit[1], b.cdir)
                cr.born = tick[0]
                nxt.append([cr, [hit]])
                continue
            finish(pts, hit, b)
        live = nxt
    for b, pts in live:
        add((pts, None, None), b)
    return paths


def draw_points(pts, meta):
    """Points for drawing only.  The game's impact point (8-px raster with the y-lead quirk of
    0x0045C800) can sit up to ~9 px beside the flight line; joining it directly makes the end of
    the line look bent.  Keep the line straight along the last flight segment and stop it at the
    impact's projection - the impact marker itself still uses the exact hit point."""
    tip = meta.get('tip') if meta else None
    if not tip or len(pts) < 2:
        return pts
    px, py = pts[-2]
    hx, hy = pts[-1]
    dx, dy = tip[0] - px, tip[1] - py
    L = dx * dx + dy * dy
    if L == 0 or (hx, hy) == tuple(tip):
        return pts
    t = ((hx - px) * dx + (hy - py) * dy) / L
    t = max(0.0, min(2.0, t))
    return pts[:-1] + [(px + t * dx, py + t * dy)]

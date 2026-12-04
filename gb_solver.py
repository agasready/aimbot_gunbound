# gb_solver.py - find the power that hits a locked target with the current angle, using gb_sim.
import math

import gb_sim


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy)


def main_bullet(mobile, shot, A):
    """Index of the bullet without angle/power delta (the 'centre' bullet) in the spawn plan."""
    plan = gb_sim.spawn_plan(mobile, shot, A)
    for i, (_, _, dA, dP) in enumerate(plan):
        if dA == 0 and dP == 0:
            return i
    return min(range(len(plan)), key=lambda i: (abs(plan[i][2]) * 25 + abs(plan[i][3]), plan[i][0]))


def _seg_hits_box(ax, ay, bx, by, box):
    """Liang-Barsky: does the segment a->b touch the rectangle (x0, x1, y0, y1)?"""
    x0, x1, y0, y1 = box
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return True


def _pre_bounce(pts, meta):
    """Flight line up to the first bounce (Grub SS): what happens after (rolling) never counts."""
    k = meta.get('bounce') if meta else None
    return pts if k is None else pts[:k + 1]


def score(T, W, st, shot, power, M, R, lift, target, box_index, through=False, only=None):
    """0 = hits the target; otherwise the closest distance (px) to it.
    only=i: score just the main line i (no side bullets / missiles) - fast."""
    paths = gb_sim.simulate(T, W, st['mobile'], shot, st['X'], st['Y'], st['facing_right'], st['S'],
                            st['A'], power, M, R, st['gravity'], st['wind_power'], st['wind_angle'],
                            lift, max_ticks=600, through=through, only=only)
    tx, ty = target
    best = 1e9
    tb = W.boxes[box_index] if box_index is not None and box_index < len(W.boxes) else None
    if st['mobile'] == 12 and shot == 1:        # Grub S2: must touch the tank in the air, before the ground
        tb = None                               # (no "explodes within 10 px of the tank" shortcut)
    if st['mobile'] == 12 and shot == 2:        # Grub SS: lock = the bullet comes down onto the body BEFORE its
        tb = None                               # first bounce (not rolling into it afterwards)
        for (pts, hit, box), meta in zip(paths, W.meta):
            air = _pre_bounce(pts, meta)
            if box_index is not None and box_index < len(W.boxes):
                bb = W.boxes[box_index]
                for (ax, ay), (bx, by) in zip(air, air[1:]):
                    if by >= ay and _seg_hits_box(ax, ay, bx, by, bb):    # descending, touches the body
                        return 0.0
            for (ax, ay), (bx, by) in zip(air, air[1:]):
                best = min(best, _seg_dist(tx, ty, ax, ay, bx, by))
        return best
    for pts, hit, box in paths:                 # every bullet / split / missile / crawler counts
        if box_index is not None and box == box_index:
            return 0.0
        if tb and hit and tb[0] - 10 <= hit[0] <= tb[1] + 10 and tb[2] - 10 <= hit[1] <= tb[3] + 10:
            return 0.0                          # explodes right at the tank (crawler, missiles, digger)
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            d = _seg_dist(tx, ty, ax, ay, bx, by)
            if d < best:
                best = d
        if box_index is None and hit is not None:
            best = min(best, math.hypot(hit[0] - tx, hit[1] - ty))
    return best


def solve(T, W, st, shot, M, R, lift, target, box_index=None, tol=6.0, cancel=lambda: False, pmin=0,
          through=False, only=None):
    """Return dict(power, dist, lo, hi) or None.  lo..hi = powers that still hit."""
    pmax = st['max_power'] if st['max_power'] > 0 else 2500
    pmin = max(0, min(pmin, pmax))
    cache = {}

    def sc(p):
        if p not in cache:
            cache[p] = score(T, W, st, shot, p, M, R, lift, target, box_index, through, only)
        return cache[p]
    best = None
    for p in list(range(pmin, pmax + 1, 20)) + [pmax]:    # coarse
        if cancel():
            return None
        d = sc(p)
        if best is None or d < best[1]:
            best = (p, d)
    p0 = best[0]
    for p in range(max(pmin, p0 - 20), min(pmax, p0 + 20) + 1, 4):   # fine
        if cancel():
            return None
        d = sc(p)
        if d < best[1]:
            best = (p, d)
    p0 = best[0]
    for p in range(max(pmin, p0 - 3), min(pmax, p0 + 3) + 1):        # exact
        if cancel():
            return None
        d = sc(p)
        if d < best[1] or (d == best[1] and abs(p - p0) < abs(best[0] - p0)):
            best = (p, d)
    p, d = best
    ok = (lambda dd: dd == 0.0) if box_index is not None else (lambda dd: dd <= tol)
    lo = hi = p

    def edge(start, sgn, limit):
        """Last power from start (stepping sgn) that still hits: hop 5, then walk back by 1."""
        e = start
        while not cancel():
            n = e + 5 * sgn
            if (sgn < 0 and n < limit) or (sgn > 0 and n > limit) or abs(n - start) > 150 or not ok(sc(n)):
                break
            e = n
        for _ in range(4):
            n = e + sgn
            if cancel() or (sgn < 0 and n < limit) or (sgn > 0 and n > limit) or not ok(sc(n)):
                break
            e = n
        return e
    if ok(d):
        lo = edge(p, -1, pmin)
        hi = edge(p, 1, pmax)
        p = (lo + hi) // 2                                  # aim for the middle of the hit window
    return dict(power=p, dist=d, lo=lo, hi=hi, hit=ok(d))


def closest_on_path(pts, tx, ty):
    """(distance, segment index, (x, y)) of the point on the flight line nearest to (tx, ty)."""
    best = (1e9, 0, None)
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((tx - ax) * dx + (ty - ay) * dy) / L))
        qx, qy = ax + t * dx, ay + t * dy
        d = math.hypot(tx - qx, ty - qy)
        if d < best[0]:
            best = (d, i, (qx, qy))
    return best


def center_aim(T, W2, st, shot, M, R, lift, target, lo, hi, through=False, only=None, cancel=lambda: False):
    """Inside the power window lo..hi (powers that hit the tank), pick the power whose real flight line
    passes closest to `target` (the crosshair).  W2 = world WITHOUT the target's hit box, so the bullet
    is not stopped at the body's edge.  Nothing is bent: it only chooses among real simulations.
    Returns (power, distance) or (None, None)."""
    step = max(1, (hi - lo) // 40)
    best = None
    for p in list(range(lo, hi + 1, step)) + [hi]:
        if cancel():
            return None, None
        d = score(T, W2, st, shot, p, M, R, lift, target, None, through, only)
        if best is None or d < best[1]:
            best = (p, d)
    if step > 1:
        for p in range(max(lo, best[0] - step), min(hi, best[0] + step) + 1):
            if cancel():
                return None, None
            d = score(T, W2, st, shot, p, M, R, lift, target, None, through, only)
            if d < best[1]:
                best = (p, d)
    return best


def solve_main(T, W, st, shot, M, R, lift, target, box_index=None, tol=6.0, cancel=lambda: False,
               through=False):
    """Lock only the main line (centre bullet / carrier) onto the target: one bullet, no branches."""
    k = main_bullet(st['mobile'], shot, st['A'])
    r = solve(T, W, st, shot, M, R, lift, target, box_index, tol, cancel, through=through, only=k)
    if r is not None:
        r['main'] = k
    return r


# --------------------------------------------------------------------------- Kalsiddon
EARLY_TICKS = 12          # a missile that hits within this many ticks after the release = "baru pecah"


def _kal_eval(T, W, st, shot, power, M, R, lift, target, box_index, tol, through=False):
    """(early hits, total missile hits, closest distance) for one power."""
    paths = gb_sim.simulate(T, W, st['mobile'], shot, st['X'], st['Y'], st['facing_right'], st['S'],
                            st['A'], power, M, R, st['gravity'], st['wind_power'], st['wind_angle'],
                            lift, max_ticks=600, through=through)
    tx, ty = target
    tb = W.boxes[box_index] if box_index is not None and box_index < len(W.boxes) else None
    early = total = 0
    best = 1e9
    for (pts, hit, box), meta in zip(paths, W.meta):
        on = False
        if hit is not None:
            if box_index is not None:
                on = box == box_index or (tb and tb[0] - 10 <= hit[0] <= tb[1] + 10
                                          and tb[2] - 10 <= hit[1] <= tb[3] + 10)
            else:
                on = math.hypot(hit[0] - tx, hit[1] - ty) <= tol
        if on and meta['kind'] == 'homing':
            total += 1
            if meta['age'] <= EARLY_TICKS:
                early += 1
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            d = _seg_dist(tx, ty, ax, ay, bx, by)
            if d < best:
                best = d
    return early, total, best


def solve_kalsiddon(T, W, st, shot, M, R, lift, target, box_index=None, tol=6.0, cancel=lambda: False,
                    through=False):
    """1st choice: missiles hit just after the split (big damage);
    otherwise: the power where the missiles meet again at the target."""
    pmax = st['max_power'] if st['max_power'] > 0 else 2500
    step = 8
    res = {}
    for p in range(0, pmax + 1, step):
        if cancel():
            return None
        res[p] = _kal_eval(T, W, st, shot, p, M, R, lift, target, box_index, tol, through)

    def best_run(ok):
        runs, cur = [], []
        for p in sorted(res):
            if ok(res[p]):
                cur.append(p)
            elif cur:
                runs.append(cur); cur = []
        if cur:
            runs.append(cur)
        return max(runs, key=len) if runs else None

    def refine(run, ok):
        lo, hi = run[0], run[-1]
        for _ in range(step):
            if lo <= 0 or cancel() or not ok(_kal_eval(T, W, st, shot, lo - 1, M, R, lift, target, box_index, tol, through)):
                break
            lo -= 1
        for _ in range(step):
            if hi >= pmax or cancel() or not ok(_kal_eval(T, W, st, shot, hi + 1, M, R, lift, target, box_index, tol, through)):
                break
            hi += 1
        return lo, hi

    most = max(r[1] for r in res.values())
    most_early = max(r[0] for r in res.values())
    run, mode = None, 'nyatu'
    if most >= 2:
        # Prioritas utama Kalsiddon: SEMUA peluru pecahan bertemu di body musuh (total >= most),
        # utamakan power >= 3 bar (75% pmax) agar pecahan sempat menyatu rapat dan tidak nyebar!
        min_3bar = int(pmax * 0.75)
        ok_all_3bar = lambda r, need=most: r[1] >= need
        # Cari run di rentang >= 3 bar dulu
        runs_3, cur = [], []
        for p in sorted(res):
            if p >= min_3bar and res[p][1] >= most:
                cur.append(p)
            elif cur:
                runs_3.append(cur); cur = []
        if cur:
            runs_3.append(cur)
        if runs_3:
            run = max(runs_3, key=len)
            ok_early = ok_all_3bar
            mode = 'nyatu'
        elif most_early >= most:
            # Hanya pilih 'pecah' jika SEMUA peluru kena (bukan cuma 1 peluru nyebar!)
            ok_early = lambda r, n=most: r[0] >= n
            run = best_run(ok_early)
            mode = 'pecah'
        else:
            ok_early = lambda r, need=most: r[1] >= need
            run = best_run(ok_early)
            mode = 'nyatu'
    elif most_early >= 1:
        ok_early = lambda r, n=most_early: r[0] >= n
        run = best_run(ok_early)
        mode = 'pecah'
    elif most >= 1:
        ok_early = lambda r, need=most: r[1] >= need
        run = best_run(ok_early)
        mode = 'nyatu'
    if run:
        lo, hi = refine(run, ok_early)
        return dict(power=(lo + hi) // 2, dist=0.0, lo=lo, hi=hi, hit=True, mode=mode)
    r = solve(T, W, st, shot, M, R, lift, target, box_index, tol, cancel, through=through)   # nothing: plain best effort
    if r:
        r['mode'] = ''
    return r


# --------------------------------------------------------------------------- angle advice
ADVISE_SPAN = 20          # look at most this many degrees up / down from the current aim


def advise(T, W, st, shot, M, R, lift, target, box_index=None, tol=6.0, cancel=lambda: False,
           through=False):
    """Try other aims (within the mobile's aim range) and return the one whose power window that
    still hits is the widest: dict(d, power, lo, hi) - d = aim change in degrees (+ = up)."""
    aim, amin, amax = st.get('aim'), st.get('aim_min'), st.get('aim_max')
    if aim is None or amin is None or amax is None or amin > amax:
        lo_d, hi_d = -ADVISE_SPAN, ADVISE_SPAN
    else:
        lo_d, hi_d = max(-ADVISE_SPAN, amin - aim), min(ADVISE_SPAN, amax - aim)
        if lo_d > hi_d:                       # odd range read: just look around the current aim
            lo_d, hi_d = -ADVISE_SPAN, ADVISE_SPAN
    best = None
    for d in sorted(range(lo_d, hi_d + 1), key=abs):
        if cancel():
            return None
        s2 = dict(st)
        s2['A'] = st['A'] + d if st['facing_right'] else st['A'] - d
        if st['mobile'] in (0, 5) and shot == 2:       # Armor / Boomer SS: hit after the change first
            r = solve_ss_change(T, W, s2, shot, M, R, lift, target, box_index, tol, cancel, through=through)
        else:
            r = solve_main(T, W, s2, shot, M, R, lift, target, box_index, tol, cancel, through=through)
        if r is None or not r['hit']:
            continue
        rank = (r.get('mode') == 'berubah', r['hi'] - r['lo'])
        if best is None or rank > best['rank']:
            best = dict(d=d, aim_abs=(aim or 0) + d, power=r['power'], lo=r['lo'], hi=r['hi'],
                        rank=rank, mode=r.get('mode'))
    return best


# --------------------------------------------------------------------------- Armor / Boomer SS
def _tf_eval(T, W, st, shot, power, M, R, lift, target, box_index, tol, through=False):
    """(hit, hit_after_change, closest distance) for one power."""
    paths = gb_sim.simulate(T, W, st['mobile'], shot, st['X'], st['Y'], st['facing_right'], st['S'],
                            st['A'], power, M, R, st['gravity'], st['wind_power'], st['wind_angle'],
                            lift, max_ticks=600, through=through)
    tx, ty = target
    tb = W.boxes[box_index] if box_index is not None and box_index < len(W.boxes) else None
    hit = hit_tf = False
    best = 1e9
    for (pts, h, box), meta in zip(paths, W.meta):
        on = False
        if h is not None:
            if box_index is not None:
                on = box == box_index or bool(tb and tb[0] - 10 <= h[0] <= tb[1] + 10
                                              and tb[2] - 10 <= h[1] <= tb[3] + 10)
            else:
                on = math.hypot(h[0] - tx, h[1] - ty) <= tol
        if on:
            hit = True
            if meta.get('tf'):
                hit_tf = True
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            best = min(best, _seg_dist(tx, ty, ax, ay, bx, by))
    return hit, hit_tf, best


def solve_ss_change(T, W, st, shot, M, R, lift, target, box_index=None, tol=6.0, cancel=lambda: False,
                    through=False):
    """Prefer a power that hits AFTER the shell changed form (big damage)."""
    pmax = st['max_power'] if st['max_power'] > 0 else 2500
    step = 8
    res = {}
    for p in range(0, pmax + 1, step):
        if cancel():
            return None
        res[p] = _tf_eval(T, W, st, shot, p, M, R, lift, target, box_index, tol, through)
    runs, cur = [], []
    for p in sorted(res):
        if res[p][1]:
            cur.append(p)
        elif cur:
            runs.append(cur); cur = []
    if cur:
        runs.append(cur)
    if runs:
        run = max(runs, key=len)
        lo, hi = run[0], run[-1]
        for _ in range(step):
            if lo <= 0 or cancel() or not _tf_eval(T, W, st, shot, lo - 1, M, R, lift, target, box_index,
                                                  tol, through)[1]:
                break
            lo -= 1
        for _ in range(step):
            if hi >= pmax or cancel() or not _tf_eval(T, W, st, shot, hi + 1, M, R, lift, target,
                                                     box_index, tol, through)[1]:
                break
            hi += 1
        return dict(power=(lo + hi) // 2, dist=0.0, lo=lo, hi=hi, hit=True, mode='berubah')
    r = solve(T, W, st, shot, M, R, lift, target, box_index, tol, cancel, through=through)
    if r:
        r['mode'] = 'belum' if r['hit'] else ''
    return r

# gb_overlay.py - Simple manual 1:1 projectile overlay & target-lock power solver for GunBound WC / GitzWC.
#
# Run as Administrator (windowed mode):
#     python gb_overlay.py
# Dependencies:
#     pip install pymem pywin32 keyboard psutil
#
# Hotkeys:
#   Alt (tap)   lock enemy under mouse cursor (follows tank)
#   Alt+X       lock fixed point on map under mouse cursor
#   Alt+V       clear lock
#   Alt+H       show / hide overlay
#   Alt+A       show Shot1 + Shot2 + SS at once on/off
#   Alt+T       re-read terrain now
#   Alt+P       set planned power = power of last shot
#   Alt+Q       quit
import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk

import keyboard
import pymem
import pymem.process
import win32api
import win32con
import win32gui
import win32process

import gb_mem
import gb_sim
import gb_solver

PROCESS = 'gitzgame.gme'
KEY = '#010203'
COLORS = ['#ffe94a', '#ff7ad9', '#7dff8f', '#7cc8ff', '#ffaa55', '#c9a0ff']
SHOT_NAMES = ['Shot1', 'Shot2', 'SS']
REFRESH_MS = 40
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'overlay_log.txt')
ALT_KEYS = {'alt', 'left alt', 'right alt', 'alt gr'}
CENTER_TOL = 3.0


def log(msg):
    line = time.strftime('%H:%M:%S ') + msg
    print(line, flush=True)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def find_game_window(pid):
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h):
            if win32process.GetWindowThreadProcessId(h)[1] == pid:
                l, t, r, b = win32gui.GetClientRect(h)
                if r - l >= 320:
                    found.append((r * b, h))
        return True

    win32gui.EnumWindows(cb, None)
    if found:
        return max(found)[1]
    return win32gui.FindWindow('Softnyx', None) or None


class Solver(threading.Thread):
    """Runs gb_solver in the background; always works on the newest request."""

    def __init__(self, T):
        super().__init__(daemon=True)
        self.T = T
        self.lock = threading.Lock()
        self.req = None
        self.req_key = None
        self.result = None
        self.result_key = None
        self.ev = threading.Event()
        self.busy = False

    def submit(self, key, args):
        with self.lock:
            if key == self.req_key:
                return
            self.req_key, self.req = key, args
            self.ev.set()

    def get(self, key):
        with self.lock:
            return self.result if self.result_key == key else None

    def run(self):
        while True:
            self.ev.wait()
            self.ev.clear()
            with self.lock:
                key, args = self.req_key, self.req
            if args is None:
                continue
            self.busy = True
            try:
                W, st, shot, M, R, lift, target, box, w2 = args
                cancel = lambda: self.req_key != key
                if st['mobile'] == 16:
                    res = gb_solver.solve_kalsiddon(self.T, W, st, shot, M, R, lift, target, box,
                                                    cancel=cancel, through=False)
                elif st['mobile'] in (0, 5) and shot == 2:
                    res = gb_solver.solve_ss_change(self.T, W, st, shot, M, R, lift, target, box,
                                                    cancel=cancel, through=False)
                else:
                    res = gb_solver.solve_main(self.T, W, st, shot, M, R, lift, target, box,
                                               cancel=cancel, through=False)
                if (res and res['hit'] and w2 is not None and not res.get('mode')
                        and res.get('lo') is not None):
                    p, d = gb_solver.center_aim(self.T, w2, st, shot, M, R, lift, target,
                                                res['lo'], res['hi'], cancel=cancel,
                                                through=False, only=res.get('main'))
                    if p is not None:
                        res['power'] = p
            except Exception as e:
                log('solver: %s: %s' % (type(e).__name__, e))
                res = None
            finally:
                self.busy = False
            with self.lock:
                if key == self.req_key:
                    self.result, self.result_key = res, key


def bars(power, ps):
    return ((power * 8) // ps) / 100.0 if ps > 0 else 0.0


def fmt_bar(power, ps):
    b = bars(power, ps)
    return f'{b:.2f} bar ({b * 25:.0f}%)'


class Overlay:
    def __init__(self, pid=None, name=PROCESS, master=None):
        self.master = master
        self.pm = None
        self.mem = None
        self.T = None
        self.hwnd = None
        self.proc_name = (name or PROCESS).lower()
        self.first = set()
        self._open_target(pid, name)

        self.visible = True
        self.all_shots = False
        self.plan_power = 1000
        self.last_ps = 0
        self.last_live = 0
        self.prev_power = None
        self.power_changed_t = 0
        self.world = None
        self.world_t = 0
        self.world_ver = 0
        self.force_terrain = False
        self.lock_char = None
        self.lock_point = None
        self.last_lock = self.load_last_lock()
        self.msg = ''
        self.msg_t = 0
        self.cmds = queue.Queue()
        self.alt_down = False
        self.alt_combo = False
        self.view = None
        self.solver = Solver(self.T)
        self.solver.start()
        self.last_solved = None
        self.draw_cache = None
        self.ctr_cache = None

        self.root = tk.Toplevel(master) if master is not None else tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.attributes('-transparentcolor', KEY)
        self.root.config(bg=KEY)
        self.cv = tk.Canvas(self.root, bg=KEY, highlightthickness=0)
        self.cv.pack(fill='both', expand=True)
        self.root.update_idletasks()
        self._click_through()

        keyboard.hook(self._on_key)
        for combo, cmd in [
            ('alt+x', 'lock_point'),
            ('alt+v', 'clear'),
            ('alt+h', 'toggle'),
            ('alt+a', 'all'),
            ('alt+t', 'terrain'),
            ('alt+p', 'take_live'),
            ('alt+q', 'quit'),
            ('ctrl+page up', 'p+1'),
            ('ctrl+page down', 'p-1'),
            ('shift+page up', 'p+10'),
            ('shift+page down', 'p-10'),
        ]:
            keyboard.add_hotkey(combo, lambda c=cmd: self.cmds.put(c))

    def _open_target(self, pid, name):
        log('attach: membuka proses %s (pid %s)' % (name, pid))
        self.proc_name = (name or PROCESS).lower()
        if pid is None:
            pm = pymem.Pymem(name)
        else:
            pm = pymem.Pymem()
            pm.open_process_from_id(pid)
        base = 0
        try:
            base = pm.base_address
        except Exception:
            try:
                base = pymem.process.module_from_name(pm.process_handle, name).lpBaseOfDll
            except Exception:
                base = 0x400000
        if not base:
            base = 0x400000
        log('attach: OK pid=%d base=%08X' % (pm.process_id, base))
        old_pm = self.pm
        self.pm = pm
        if old_pm is not None:
            try:
                old_pm.close_process()
            except Exception:
                pass
        self.mem = gb_mem.GunboundMemory(self.pm, base, log)
        self.T = self.mem.tables
        self.hwnd = find_game_window(self.pm.process_id)

    def reattach(self, pid, name):
        self._open_target(pid, name)
        self.solver.T = self.T
        self.first.clear()
        self.world = None
        self.world_t = 0
        self.world_ver += 1
        self.force_terrain = True
        self.lock_char = None
        self.lock_point = None
        self.last_solved = None
        self.draw_cache = None
        self.ctr_cache = None
        self._last_err = None
        self.say(f'RE-ATTACH OK: {name} (PID {self.pm.process_id})')

    def shutdown(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        if self.master is not None:
            try:
                self.master.destroy()
            except Exception:
                pass

    def _click_through(self):
        h = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        st = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(h, win32con.GWL_EXSTYLE, st | win32con.WS_EX_LAYERED |
                               win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW)

    def _on_key(self, e):
        nm = (e.name or '').lower()
        if nm in ALT_KEYS:
            if e.event_type == 'down':
                if not self.alt_down:
                    self.alt_down, self.alt_combo = True, False
            else:
                if self.alt_down and not self.alt_combo:
                    self.cmds.put('lock_enemy')
                self.alt_down = False
        elif self.alt_down and e.event_type == 'down':
            self.alt_combo = True

    def say(self, m):
        self.msg, self.msg_t = m, time.time()
        log(m)

    def cursor_world(self):
        if not self.view or not self.hwnd:
            return None
        kx, ky, camx, camy = self.view
        sx, sy = win32gui.ScreenToClient(self.hwnd, win32api.GetCursorPos())
        return int(sx / kx - 400 + camx), int(sy / ky - 260 + camy)

    def load_last_lock(self):
        try:
            import gb_procpick
            return gb_procpick.load_cfg().get('last_lock')
        except Exception:
            return None

    def remember_lock(self, d):
        self.last_lock = d
        try:
            import gb_procpick
            cfg = gb_procpick.load_cfg()
            if d and d.get('kind') == 'enemy':
                cfg['last_lock'] = d
            else:
                cfg.pop('last_lock', None)
            gb_procpick.save_cfg(cfg)
        except Exception:
            pass

    def auto_relock(self, st, chars_alive):
        d = self.last_lock
        if not d or self.lock_char in chars_alive:
            return
        if d['kind'] == 'point':
            if self.lock_char is None and self.lock_point is None:
                self.lock_point = tuple(d['pt'])
                self.say('lock titik terakhir dipakai lagi')
            return
        cands = []
        for c in chars_alive:
            if c == st['char']:
                continue
            try:
                if gb_mem.char_name(self.pm, c).lower() != d['name'].lower():
                    continue
            except Exception:
                continue
            cands.append(c)
        if not cands:
            return
        cands.sort(key=lambda c: self.mem.mobile_of(c) != d.get('mobile'))
        self.lock_char = cands[0]
        self.say('lock otomatis: %s' % d['name'])

    def mem_name(self, c):
        m = self.mem.mobile_of(c)
        return gb_mem.MOBILE_NAMES[m] if m is not None and m < len(gb_mem.MOBILE_NAMES) else '?'

    @staticmethod
    def box_center(bx):
        return (int((bx[0] + bx[1]) / 2), int((bx[2] + bx[3]) / 2))

    def handle(self, cmd):
        if cmd == 'toggle':
            self.visible = not self.visible
        elif cmd == 'all':
            self.all_shots = not self.all_shots
        elif cmd == 'terrain':
            self.force_terrain = True
        elif cmd == 'take_live':
            if self.last_live:
                self.plan_power = self.last_live
        elif cmd == 'quit':
            self.shutdown()
        elif cmd.startswith('p+') or cmd.startswith('p-'):
            ps = self.last_ps or 40
            self.plan_power = max(0, self.plan_power + int(cmd[1:]) * ps // 8)
        elif cmd == 'clear':
            self.lock_char = self.lock_point = None
            self.remember_lock(None)
            self.say('lock dilepas')
        elif cmd == 'lock_point':
            w = self.cursor_world()
            if w:
                self.lock_char, self.lock_point = None, w
                self.remember_lock({'kind': 'point', 'pt': list(w)})
                self.say('lock titik x=%d y=%d' % w)
        elif cmd == 'lock_enemy':
            w = self.cursor_world()
            if not w:
                return
            st = self.mem.shooter_state()
            best = None
            for c in self.mem.characters():
                if st and c == st['char']:
                    continue
                bx = self.mem.hitbox(c)
                if not bx:
                    continue
                cx, cy = (bx[0] + bx[1]) / 2, (bx[2] + bx[3]) / 2
                d = ((cx - w[0]) ** 2 + (cy - w[1]) ** 2) ** 0.5
                if d < 60 and (best is None or d < best[0]):
                    best = (d, c, self.box_center(bx))
            if best:
                self.lock_char, self.lock_point = best[1], best[2]
                try:
                    nm = gb_mem.char_name(self.pm, best[1])
                except Exception:
                    nm = ''
                if nm:
                    self.remember_lock({'kind': 'enemy', 'name': nm, 'mobile': self.mem.mobile_of(best[1])})
                self.say('lock musuh (%s)' % self.mem_name(best[1]))
            else:
                self.say('tidak ada musuh di bawah kursor (pakai Alt+X untuk lock titik)')

    def path_line(self, pts, meta, col, scr, dash, width=1):
        pts = gb_sim.draw_points(pts, meta)
        flat = []
        for (px, py) in pts:
            flat.extend(scr(px, py))
        if len(flat) >= 4:
            if dash:
                self.cv.create_line(*flat, fill=col, width=width, dash=dash)
            else:
                self.cv.create_line(*flat, fill=col, width=width)
        tf = (meta or {}).get('tf')
        if tf:
            x_, y_ = scr(*tf)
            self.cv.create_oval(x_ - 4, y_ - 4, x_ + 4, y_ + 4, outline='#ffffff', width=1)
            self.cv.create_oval(x_ - 6, y_ - 6, x_ + 6, y_ + 6, outline=col, width=1)

    def nobox_world(self, boxes, lock_box, tornados, chars, prox):
        w2 = gb_sim.World(self.world.w, self.world.h, self.world.mask,
                          [b for i, b in enumerate(boxes) if i != lock_box], list(tornados))
        w2.chars = list(chars)
        w2.prox = list(prox)
        w2.ex = dict(self.world.ex)
        return w2

    def main_first_landing(self, st, shot, M, R, lift, p, k):
        w = gb_sim.World(self.world.w, self.world.h, self.world.mask, self.world.boxes, self.world.tornados)
        w.chars, w.prox, w.ex = list(self.world.chars), list(self.world.prox), dict(self.world.ex)
        paths = gb_sim.simulate(self.T, w, st['mobile'], shot, st['X'], st['Y'], st['facing_right'], st['S'],
                                st['A'], p, M, R, st['gravity'], st['wind_power'], st['wind_angle'], lift,
                                through=False, only=k)
        if not paths:
            return None
        pts, hit, box = paths[0]
        return pts, hit, box, (w.meta[0] if w.meta else None)

    def center_path(self, w2, st, shot, M, R, lift, p, k, target):
        paths = gb_sim.simulate(self.T, w2, st['mobile'], shot, st['X'], st['Y'], st['facing_right'],
                                st['S'], st['A'], p, M, R, st['gravity'], st['wind_power'],
                                st['wind_angle'], lift, through=False, only=k)
        if not paths:
            return None
        metas = list(w2.meta)
        mi = next((i for i, m in enumerate(metas) if m.get('plan') == k), 0)
        pts = gb_sim.draw_points(paths[mi][0], metas[mi] if mi < len(metas) else None)
        d, i, q = gb_solver.closest_on_path(pts, target[0], target[1])
        if q is None or d > CENTER_TOL:
            return None
        return pts[:i + 1] + [q], q, (metas[mi] if mi < len(metas) else None), [q] + pts[i + 1:]

    def place(self):
        if not self.hwnd or not win32gui.IsWindow(self.hwnd):
            self.hwnd = find_game_window(self.pm.process_id)
            if not self.hwnd:
                return None
        l, t, r, b = win32gui.GetClientRect(self.hwnd)
        x, y = win32gui.ClientToScreen(self.hwnd, (0, 0))
        geo = f'{r}x{b}+{x}+{y}'
        if self.root.geometry() != geo:
            self.root.geometry(geo)
        return r, b

    def tick(self):
        try:
            while True:
                try:
                    cmd = self.cmds.get_nowait()
                except queue.Empty:
                    break
                self.handle(cmd)
            self.draw()
        except tk.TclError:
            return
        except Exception as e:
            self.cv.delete('all')
            msg = f'overlay: {type(e).__name__}: {e}'
            self.cv.create_text(10, 10, anchor='nw', fill='#ff6060', font=('Consolas', 10), text=msg)
            if msg != getattr(self, '_last_err', None):
                self._last_err = msg
                log(msg)
        self.root.after(REFRESH_MS, self.tick)

    def step_log(self, name):
        if name not in self.first:
            self.first.add(name)
            log('OK: ' + name)

    def text(self, x, y, s, col='#ffffff', size=10, anchor='nw'):
        f = ('Consolas', size, 'bold')
        self.cv.create_text(x + 1, y + 1, anchor=anchor, fill='#000000', font=f, text=s)
        self.cv.create_text(x, y, anchor=anchor, fill=col, font=f, text=s)

    def draw(self):
        size = self.place()
        self.cv.delete('all')
        if not size or not self.visible:
            return
        cw, ch = size
        kx, ky = cw / 800.0, ch / 600.0
        g = self.mem.G()
        self.step_log('G=%08X' % g)
        st = self.mem.shooter_state()
        if not st:
            now = time.time()
            if self.msg and now - self.msg_t < 3:
                self.text(cw // 2, 60, self.msg, '#ffffff', 12, 'n')
            return
        self.step_log('karakter %s' % st['name'])
        now = time.time()
        if self.force_terrain or self.world is None or now - self.world_t > 1.0:
            nw = self.mem.terrain(force=True)
            if nw is not None and (self.world is None or nw.mask != self.world.mask):
                self.world_ver += 1
            self.world = nw
            self.world_t = now
            self.force_terrain = False
        if self.world is None:
            return

        boxes, lock_box, chars, prox = [], None, [], []
        me_team = self.mem.team(st['char'])
        teams = []
        all_chars = list(self.mem.characters())
        self.auto_relock(st, [c for c in all_chars if self.mem.sec_byte(c + gb_mem.C_ALIVE)])
        for c in all_chars:
            if self.mem.sec_byte(c + gb_mem.C_ALIVE):
                chars.append(self.mem.position(c))
                if self.mem.sec_byte(c + gb_mem.C_GHOST) != 1:
                    X, Y = self.mem.position(c)
                    t = self.mem.team(c)
                    teams.append(t)
                    prox.append([X, Y, t != me_team, c == st['char']])
            if c == st['char']:
                continue
            bx = self.mem.hitbox(c)
            if bx:
                if c == self.lock_char:
                    lock_box = len(boxes)
                    self.lock_point = self.box_center(bx)
                boxes.append(bx)
        if teams and all(t == me_team for t in teams):
            for p in prox:
                p[2] = not p[3]
        prox = [(p[0], p[1], p[2]) for p in prox]
        self.world.boxes = boxes
        self.world.chars = chars
        self.world.prox = prox
        self.world.ex = {'ss_radius': st['ss_radius'], 'f81': st['ss_f81'],
                         'f82': st['ss_f82'], 'f69': st['f69']}
        tornados = list(self.mem.tornados())
        self.world.tornados = tornados

        camx, camy = self.mem.camera()
        self.view = (kx, ky, camx, camy)

        def scr(wx, wy):
            return (wx - camx + 400) * kx, (wy - camy + 260) * ky

        self.last_ps = st['ps']
        if st['power'] != self.prev_power:
            self.prev_power = st['power']
            self.power_changed_t = now
        live = st['power'] > 0 and (now - self.power_changed_t) < 0.4
        if live:
            self.last_live = st['power']
        power = st['power'] if live else min(self.plan_power, st['max_power'])

        for zx, zw in tornados:
            q = gb_sim.trunc_div(zw, 4)
            x1, _ = scr(zx - q, 0)
            x2, _ = scr(zx + q, 0)
            self.cv.create_line(x1, 0, x1, ch, fill='#80d0ff', dash=(4, 4))
            self.cv.create_line(x2, 0, x2, ch, fill='#80d0ff', dash=(4, 4))

        for i, (x0, x1, y0, y1) in enumerate(boxes):
            a, b = scr(x0, y0)
            c_, d = scr(x1, y1)
            col = '#ff3030' if i == lock_box else '#50ff80'
            self.cv.create_rectangle(a, b, c_, d, outline=col, width=2 if i == lock_box else 1)

        solved = None
        if self.lock_point is None:
            shots = [0, 1, 2] if self.all_shots else [st['shot']]
            for idx, s in enumerate(shots):
                M, R = self.mem.muzzle(st, s)
                lift = self.mem.chardata(st['mobile'], 53 + 13 * s)
                paths = gb_sim.simulate(self.T, self.world, st['mobile'], s, st['X'], st['Y'],
                                        st['facing_right'], st['S'], st['A'], power, M, R,
                                        st['gravity'], st['wind_power'], st['wind_angle'], lift,
                                        through=False)
                for n, (pts, hit, box) in enumerate(paths):
                    col = COLORS[(idx if self.all_shots else n) % len(COLORS)]
                    meta = self.world.meta[n] if n < len(self.world.meta) else None
                    self.path_line(pts, meta, col, scr, None if n == 0 else (4, 3))
                    if hit:
                        hx, hy = scr(*hit)
                        self.cv.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, outline=col, width=2)
        else:
            sx, sy = scr(*self.lock_point)
            self.cv.create_oval(sx - 12, sy - 12, sx + 12, sy + 12, outline='#ff3030', width=2)
            self.cv.create_line(sx - 18, sy, sx + 18, sy, fill='#ff3030', width=1)
            self.cv.create_line(sx, sy - 18, sx, sy + 18, fill='#ff3030', width=1)
            shot = st['shot']
            M, R = self.mem.muzzle(st, shot)
            lift = self.mem.chardata(st['mobile'], 53 + 13 * shot)
            key = (st['mobile'], shot, st['X'], st['Y'], st['facing_right'], st['S'], st['A'],
                   st['wind_power'], st['wind_angle'], st['max_power'], self.lock_point, lock_box,
                   len(boxes), self.world_ver, tuple(tornados))
            scene = (st['mobile'], shot, self.lock_point)
            wcopy = gb_sim.World(self.world.w, self.world.h, self.world.mask, list(boxes), list(tornados))
            wcopy.chars = list(chars)
            wcopy.prox = list(prox)
            wcopy.ex = dict(self.world.ex)
            w2 = self.nobox_world(boxes, lock_box, tornados, chars, prox) if lock_box is not None else None
            self.solver.submit(key, (wcopy, dict(st), shot, M, R, lift, self.lock_point, lock_box, w2))
            solved = self.solver.get(key)
            if solved is not None:
                self.last_solved = (scene, solved)
            elif self.last_solved and self.last_solved[0] == scene:
                solved = self.last_solved[1]

            p = solved['power'] if solved is not None else power
            dkey = (key, p)
            if self.draw_cache and self.draw_cache[0] == dkey:
                paths, metas = self.draw_cache[1], self.draw_cache[2]
            else:
                paths = gb_sim.simulate(self.T, self.world, st['mobile'], shot, st['X'], st['Y'],
                                        st['facing_right'], st['S'], st['A'], p, M, R,
                                        st['gravity'], st['wind_power'], st['wind_angle'], lift,
                                        through=False)
                metas = list(self.world.meta)
                self.draw_cache = (dkey, paths, metas)
            k = gb_solver.main_bullet(st['mobile'], shot, st['A'])
            ctr = None
            if lock_box is not None and solved is not None and solved['hit'] and not solved.get('mode'):
                if self.ctr_cache and self.ctr_cache[0] == dkey:
                    ctr = self.ctr_cache[1]
                else:
                    ctr = self.center_path(self.nobox_world(boxes, lock_box, tornados, chars, prox), st, shot,
                                           M, R, lift, p, k, self.lock_point)
                    self.ctr_cache = (dkey, ctr)
            base = '#c8c8c8' if solved is None else ('#30ff60' if solved['hit'] else '#ff9030')
            side_cols = ['#00e5ff', '#ffe94a', '#ff7ad9', '#c9a0ff', '#ffaa55']
            mi = next((i for i, m in enumerate(metas) if m.get('plan') == k), 0)
            for n, i in enumerate([i for i in range(len(paths)) if i != mi]):
                pts, hit, box = paths[i]
                col = side_cols[n % len(side_cols)]
                self.path_line(pts, metas[i] if i < len(metas) else None, col, scr, (4, 3))
                if hit:
                    hx, hy = scr(*hit)
                    self.cv.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, outline=col, width=1)
            if ctr:
                self.path_line(ctr[0], ctr[2], base, scr, None)
                if ctr[3]:
                    self.path_line(ctr[3], {}, base, scr, (2, 4))
                hx, hy = scr(*ctr[1])
                self.cv.create_oval(hx - 6, hy - 6, hx + 6, hy + 6, outline=base, width=1)
            elif mi < len(paths):
                pts, hit, box = paths[mi]
                meta_m = metas[mi] if mi < len(metas) else None
                if st['mobile'] == 12 and shot == 1:
                    mp = self.main_first_landing(st, shot, M, R, lift, p, k)
                    if mp:
                        pts, hit, box, meta_m = mp
                self.path_line(pts, meta_m, base, scr, None)
                if hit:
                    hx, hy = scr(*hit)
                    self.cv.create_oval(hx - 6, hy - 6, hx + 6, hy + 6, outline=base, width=1)
            if solved is None:
                self.text(sx + 16, sy - 30, 'lock...', '#ffb0b0', 10)
            else:
                if solved.get('mode') == 'pecah':
                    self.text(sx + 16, sy - 46, 'Kalsiddon: kena saat baru pecah', '#7cc8ff', 9)
                elif solved.get('mode') == 'berubah':
                    self.text(sx + 16, sy - 46, 'SS: kena SETELAH berubah bentuk', '#7cc8ff', 9)
                elif solved.get('mode') == 'belum':
                    self.text(sx + 16, sy - 46, 'SS: kena SEBELUM berubah', '#ffb060', 9)
                elif solved.get('mode') == 'nyatu':
                    self.text(sx + 16, sy - 46, 'Kalsiddon: kena saat rudal nyatu', '#7cc8ff', 9)
                self.gauge(st, power, live, solved, kx, ky)

        shown = st['A'] if st['facing_right'] else 180 - st['A']
        txt = (f"{st['name']}  {SHOT_NAMES[st['shot']]}  sudut~{shown}  "
               f"power {fmt_bar(power, st['ps'])}{' LIVE' if live else ' plan'}  "
               f"angin={st['wind_power']}@{st['wind_angle']}")
        if solved:
            txt += f"   >> TARGET {fmt_bar(solved['power'], st['ps'])}"
        self.text(7, 5, txt, '#ffffff', 10)
        if self.msg and now - self.msg_t < 3:
            self.text(cw // 2, 60, self.msg, '#ffffff', 12, 'n')

    def gauge(self, st, power, live, solved, kx, ky):
        ps = st['ps']
        if ps <= 0:
            return
        x0, gy = self.mem.gauge_origin()

        def gx(p):
            return (x0 + (min(p, st['max_power']) * 8) // ps) * kx

        top, bot = (gy - 4) * ky, (gy + 20) * ky
        if solved['hit']:
            a, b = gx(solved['lo']), gx(solved['hi'])
            self.cv.create_rectangle(a, top, max(b, a + 2), top + 5 * ky, outline='', fill='#30ff60')
        col = '#30ff60' if solved['hit'] else '#ff9030'
        t = gx(solved['power'])
        self.cv.create_line(t, top - 16 * ky, t, bot, fill=col, width=1)
        self.cv.create_oval(t - 7, bot + 1, t + 7, bot + 15, fill=col, outline='white', width=1)
        self.text(t, top - 30 * ky, f"{bars(solved['power'], ps):.2f}", col, 10, 'n')
        if live:
            c = gx(power)
            self.cv.create_line(c, top - 8 * ky, c, bot, fill='#ffffff', width=1)
            inside = solved['hit'] and solved['lo'] <= power <= solved['hi']
            self.text(c, bot + 16, 'LEPAS!' if inside else f"{bars(solved['power'], ps) - bars(power, ps):+.2f}",
                      '#30ff60' if inside else '#ffffff', 9, 'n')

    def start_loop(self):
        log('overlay window dibuat, mulai loop')
        self.root.after(100, self.tick)

    def run(self):
        self.start_loop()
        self.root.mainloop()


def single_instance():
    try:
        import psutil
        me = os.getpid()
        for p in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                cmd = ' '.join(p.info['cmdline'] or [])
                if p.info['pid'] != me and 'gb_overlay' in cmd and 'python' in (p.info['name'] or '').lower():
                    p.terminate()
            except Exception:
                pass
    except ImportError:
        pass
    h = ctypes.windll.kernel32.CreateMutexW(None, False, 'GB_OVERLAY_SIMPLE')
    if ctypes.windll.kernel32.GetLastError() == 183:
        time.sleep(0.8)
    return h


if __name__ == '__main__':
    if sys.platform == 'win32':
        _mutex = single_instance()
    if sys.platform == 'win32' and not ctypes.windll.shell32.IsUserAnAdmin():
        print('Jalankan sebagai Administrator (klik kanan > Run as administrator).')
    import gb_procpick

    ov_holder = {'ov': None}

    def _on_attach(master_root, pid, name):
        try:
            if ov_holder['ov'] is None:
                ov = Overlay(pid, name, master=master_root)
                ov_holder['ov'] = ov
                ov.start_loop()
            else:
                ov_holder['ov'].reattach(pid, name)
            return True, f'Terhubung ke {name} (PID {pid})'
        except Exception as e:
            log('gagal attach ke %s (pid %d): %s: %s' % (name, pid, type(e).__name__, e))
            return False, f'{type(e).__name__}: {e} (pastikan Run as Administrator)'

    def _on_close():
        ov = ov_holder.get('ov')
        if ov is not None:
            ov.master = None
            ov.shutdown()
            ov_holder['ov'] = None

    gb_procpick.run_process_manager(_on_attach, _on_close)

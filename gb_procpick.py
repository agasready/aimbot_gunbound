# gb_procpick.py - Process Manager sederhana untuk memilih & re-attach proses client GunBound / GitzWC.
import json
import os
import tkinter as tk
from tkinter import ttk

import psutil

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'overlay_config.json')
BG, CARD, TXT, DIM, ACC = '#0E0F0A', '#1C1F14', '#D6CEAA', '#7A7C62', '#8BA84A'


def load_cfg():
    try:
        with open(CONFIG, 'r', encoding='utf-8') as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_cfg(cfg):
    try:
        with open(CONFIG, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, indent=1)
    except OSError:
        pass


def list_processes():
    out = []
    me = os.getpid()
    for p in psutil.process_iter(['pid', 'name', 'exe']):
        try:
            if p.info['pid'] in (0, 4, me) or not p.info['name']:
                continue
            out.append((p.info['name'], p.info['pid'], p.info.get('exe') or ''))
        except Exception:
            pass
    out.sort(key=lambda r: (r[0].lower(), r[1]))
    return out


def run_process_manager(on_attach, on_close=None):
    """Jendela pemilih proses yang tetap terbuka setelah attach (bisa Re-Attach setelah restart game)."""
    cfg = load_cfg()
    last = (cfg.get('process') or 'gitzgame.gme').lower()

    root = tk.Tk()
    root.title('GunBound Aim Overlay (Simple) - Process Manager')
    root.configure(bg=BG)
    root.geometry('590x460')
    root.attributes('-topmost', True)

    tk.Label(root, text='GunBound Aim Overlay — Process Manager', bg=BG, fg=ACC,
             font=('Consolas', 12, 'bold')).pack(anchor='w', padx=12, pady=(10, 2))
    tk.Label(
        root,
        text='Pilih proses game lalu klik Attach. Tetap terbuka agar bisa Re-Attach jika game di-restart.',
        bg=BG, fg=DIM, font=('Consolas', 9),
    ).pack(anchor='w', padx=12)

    status_var = tk.StringVar(value='Status: Belum terhubung — pilih proses game lalu klik Attach.')
    status_lbl = tk.Label(root, textvariable=status_var, bg=CARD, fg='#ffe94a',
                          font=('Consolas', 9, 'bold'), anchor='w', padx=8, pady=5)
    status_lbl.pack(fill='x', padx=12, pady=(8, 4))

    fr = tk.Frame(root, bg=BG)
    fr.pack(fill='x', padx=12, pady=4)
    tk.Label(fr, text='Cari:', bg=BG, fg=TXT, font=('Consolas', 10)).pack(side='left')
    q = tk.StringVar()
    ent = tk.Entry(fr, textvariable=q, bg=CARD, fg=TXT, insertbackground=TXT, relief='flat',
                   font=('Consolas', 10))
    ent.pack(side='left', fill='x', expand=True, padx=6)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('P.Treeview', background=CARD, fieldbackground=CARD, foreground=TXT,
                    rowheight=22, font=('Consolas', 10))
    style.configure('P.Treeview.Heading', background=BG, foreground=ACC, font=('Consolas', 10, 'bold'))
    style.map('P.Treeview', background=[('selected', '#3A4A20')])
    tv = ttk.Treeview(root, columns=('name', 'pid', 'path'), show='headings', style='P.Treeview')
    for c, w_, t in (('name', 175, 'Nama'), ('pid', 70, 'PID'), ('path', 310, 'Lokasi')):
        tv.heading(c, text=t)
        tv.column(c, width=w_, anchor='w')
    tv.pack(fill='both', expand=True, padx=12)

    procs = []
    state = {'last': last}

    def fill(*_):
        procs[:] = list_processes()
        f = q.get().lower().strip()
        tv.delete(*tv.get_children())
        sel = None
        for name, pid, exe in procs:
            if f and f not in name.lower() and f not in exe.lower() and f != str(pid):
                continue
            iid = tv.insert('', 'end', values=(name, pid, exe))
            if sel is None and name.lower() == state['last']:
                sel = iid
        if sel is None:
            for iid in tv.get_children():
                n = str(tv.item(iid, 'values')[0]).lower()
                if 'gunbound' in n or 'gitz' in n or n.startswith('gb'):
                    sel = iid
                    break
        if sel is None and tv.get_children():
            sel = tv.get_children()[0]
        if sel:
            tv.selection_set(sel)
            tv.see(sel)

    def do_attach(pid: int, name: str):
        state['last'] = name.lower()
        fresh = load_cfg()
        fresh['process'] = name
        save_cfg(fresh)
        try:
            ok, msg = on_attach(root, pid, name)
        except Exception as e:
            ok, msg = False, f'{type(e).__name__}: {e}'
        if ok:
            root.attributes('-topmost', False)
            status_lbl.configure(fg='#7dff8f')
            status_var.set(f'Status: {msg}')
        else:
            status_lbl.configure(fg='#ff6b6b')
            status_var.set(f'Gagal attach: {msg}')

    def on_pick(*_):
        s = tv.selection()
        if not s:
            return 'break'
        name, pid, _exe = tv.item(s[0], 'values')
        do_attach(int(pid), str(name))
        return 'break'

    def on_quick_reattach():
        fill()
        s = tv.selection()
        if not s:
            status_lbl.configure(fg='#ff6b6b')
            status_var.set(f'Proses "{state["last"]}" tidak ditemukan.')
            return
        name, pid, _exe = tv.item(s[0], 'values')
        do_attach(int(pid), str(name))

    def handle_close():
        if on_close is not None:
            try:
                on_close()
            except Exception:
                pass
        try:
            root.destroy()
        except Exception:
            pass

    bt = tk.Frame(root, bg=BG)
    bt.pack(fill='x', padx=12, pady=10)
    for text, cmd, col in (
        ('Attach / Re-Attach', on_pick, ACC),
        ('Re-Attach Cepat', on_quick_reattach, '#3B7A57'),
        ('Refresh', fill, '#5A6A8A'),
        ('Keluar', handle_close, '#8A3A30'),
    ):
        tk.Button(bt, text=text, command=cmd, bg=col, fg='white', relief='flat',
                  font=('Consolas', 9, 'bold'), padx=10, pady=5).pack(side='left', padx=(0, 8))

    q.trace_add('write', fill)
    tv.bind('<Double-1>', on_pick)
    root.bind('<Return>', on_pick)
    root.protocol('WM_DELETE_WINDOW', handle_close)
    fill()
    ent.focus_set()
    root.mainloop()

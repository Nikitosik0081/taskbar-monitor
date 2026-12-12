"""Taskbar monitor for Windows: CPU/GPU load+temp (animated icons), RAM load.

Install deps:   python -m pip install psutil nvidia-ml-py HardwareMonitor
Run:            python taskbar_monitor.py
Autostart on:   python taskbar_monitor.py --install     (asks for admin once)
Autostart off:  python taskbar_monitor.py --uninstall

CPU / GPU / RAM are animated icons (chip, graphics card, memory stick),
temperature has a thermometer.
Right click on the bar = menu: Закрепить / Настройки / Выход.
Settings: size, transparency, background, digits color, letters color,
color of each icon (CPU / GPU / RAM) separately.
Buttons on the bar: reboot (↻) and shutdown (⏻), their colors are adjustable.
Temperature turns red at the critical value and beeps (not for load).
"""
import ctypes
import ctypes.wintypes
import json
import math
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import colorchooser, messagebox

import psutil

try:
    import winsound
except ImportError:
    winsound = None

TASK = "TaskbarMonitor"
APPDATA = os.environ.get("APPDATA", ".")
CFG = os.path.join(APPDATA, "taskbar_monitor.json")
LOG = os.path.join(APPDATA, "taskbar_monitor.log")
GRAY = "#8a8a8a"
GREEN, YELLOW, RED = "#4ade80", "#facc15", "#f87171"
GROUPS = (("CPU", "#7dcfff", True), ("GPU", "#c4a7ff", True), ("RAM", "#9aa5b1", False))
KINDS = {"CPU": "chip", "GPU": "card", "RAM": "ram"}
DEFAULTS = {"size": 10, "alpha": 0.9, "bg": "#161616", "color": "",
            "letters": "", "confirm": True, "crit_cpu": 85, "crit_gpu": 83,
            "sound": True, "btn_reboot": "#facc15", "btn_off": "#f87171",
            "icon_cpu": "", "icon_gpu": "", "icon_ram": ""}

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception:
        pass


# ---------- autostart (Task Scheduler, highest privileges) ----------
def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate(flag):
    script = os.path.abspath(__file__)
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, f'"{script}" {flag}', None, 1)
    sys.exit()


def install():
    if not is_admin():
        elevate("--install")
    py = sys.executable
    if py.lower().endswith("python.exe"):
        py = py[:-10] + "pythonw.exe"
    script = os.path.abspath(__file__)
    ps = (
        f'$a=New-ScheduledTaskAction -Execute "{py}" -Argument \'"{script}"\'; '
        '$t=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; '
        '$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME '
        '-RunLevel Highest -LogonType Interactive; '
        '$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries '
        '-DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Seconds 0); '
        f'Register-ScheduledTask -TaskName {TASK} -Action $a -Trigger $t '
        '-Principal $p -Settings $s -Force | Out-Null'
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps])
    print("Autostart enabled." if r.returncode == 0 else "Failed to create task.")
    input("Press Enter...")
    sys.exit()


def uninstall():
    if not is_admin():
        elevate("--uninstall")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f'Unregister-ScheduledTask -TaskName {TASK} -Confirm:$false'])
    input("Autostart removed. Press Enter...")
    sys.exit()


# ---------- sensors ----------
class Sensors:
    def __init__(self):
        self.nv = self.gpu = None
        try:
            import pynvml
            pynvml.nvmlInit()
            self.nv = pynvml
            self.gpu = pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:
            pass
        self.comp = None
        try:
            from HardwareMonitor.Hardware import Computer, HardwareType, SensorType
            c = Computer()
            c.IsCpuEnabled = True
            c.Open()
            self.comp, self.HT, self.ST = c, HardwareType, SensorType
        except Exception:
            pass

    def cpu_temp(self):
        if not self.comp:
            return None
        vals = []
        try:
            for hw in self.comp.Hardware:
                if hw.HardwareType != self.HT.Cpu:
                    continue
                hw.Update()
                for s in hw.Sensors:
                    if s.SensorType == self.ST.Temperature and s.Value is not None:
                        name = str(s.Name)
                        if any(k in name for k in ("Package", "Tctl", "Tdie")):
                            return float(s.Value)
                        vals.append(float(s.Value))
        except Exception:
            return None
        return max(vals) if vals else None

    def gpu_stats(self):
        if not self.gpu:
            return None, None
        try:
            load = self.nv.nvmlDeviceGetUtilizationRates(self.gpu).gpu
            temp = self.nv.nvmlDeviceGetTemperature(
                self.gpu, self.nv.NVML_TEMPERATURE_GPU)
            return load, temp
        except Exception:
            return None, None


def level_color(v, warn, crit):
    if v is None:
        return GRAY
    return RED if v >= crit else YELLOW if v >= warn else GREEN


# ---------- icons: chip, graphics card, thermometer ----------
def mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


STIP = ("gray12", "gray25", "gray50", "gray75")


class Icon:
    """Animated CPU chip / graphics card / RAM stick drawn on a canvas.

    chip: a light runs around the pins, the core fills up with load.
    card: the fan inside the card spins faster with load.
    ram:  the memory chips light up one after another, faster with load.
    """
    def __init__(self, parent, kind, sz, color, bg):
        self.kind, self.color, self.phase = kind, color, 0.0
        self.hi, self.mid = mix(color, "#ffffff", 0.85), mix(color, "#ffffff", 0.45)
        k = self.k = sz * 2.2 / 28
        self.lw = max(1, round(k * 1.6))
        ox, w = {"chip": (14, 28), "card": (21, 38), "ram": (18, 36)}[kind]
        self.cv = tk.Canvas(parent, width=(w + 2) * k, height=30 * k, bg=bg,
                            highlightthickness=0)
        self.cv.pack(side="left", padx=(sz + 2, 4))
        self.X = lambda x: (x + ox + 1) * k
        self.Y = lambda y: (y + 15) * k
        getattr(self, "_" + kind)(bg)

    def _line(self, x1, y1, x2, y2):
        return self.cv.create_line(self.X(x1), self.Y(y1), self.X(x2), self.Y(y2),
                                   fill=self.color, width=self.lw, capstyle="round")

    def _rect(self, x1, y1, x2, y2, **kw):
        return self.cv.create_rectangle(self.X(x1), self.Y(y1), self.X(x2),
                                        self.Y(y2), outline=self.color,
                                        width=self.lw, **kw)

    def _oval(self, r, **kw):
        return self.cv.create_oval(self.X(-r), self.Y(-r), self.X(r), self.Y(r), **kw)

    # --- shapes ---
    def _chip(self, bg):
        self._rect(-10, -10, 10, 10)
        self.core = self._rect(-5, -5, 5, 5, fill=self.color, stipple="gray12")
        pts = ([(p, -14, p, -10) for p in (-6, 0, 6)]
               + [(10, p, 14, p) for p in (-6, 0, 6)]
               + [(p, 14, p, 10) for p in (6, 0, -6)]
               + [(-10, p, -14, p) for p in (6, 0, -6)])
        self.pins = [self._line(*a) for a in pts]

    def _card(self, bg):
        self._rect(-16, -9, 16, 9)
        self._oval(6.5, outline=self.color, width=self.lw)
        self.blades = [self.cv.create_polygon(0, 0, 0, 0, 0, 0, fill=self.color,
                                              outline="", smooth=True)
                       for _ in range(3)]
        self._oval(1.3, fill=bg, outline="")
        for p in (-14, -10, -6, -2):
            self._line(p, 9, p, 13)
        self._line(-20, -10, -20, 9)

    def _ram(self, bg):
        self._rect(-17, -7, 17, 7)
        self.chips = [self._rect(x, -4, x + 6, 4, fill=self.color, stipple="gray12")
                      for x in (-14, -6, 2, 10)]
        for x in range(-14, 15, 4):
            self._line(x, 7, x, 11)

    # --- animation (called every 40 ms) ---
    def tick(self, load):
        load = load or 0
        cv = self.cv
        if self.kind == "card":
            self.phase = (self.phase + 4 + load * 0.35) % 360
            cx, cy, r = self.X(0), self.Y(0), 5.5 * self.k
            for i, b in enumerate(self.blades):
                a = math.radians(self.phase + i * 120)
                pts = [cx, cy]
                for da, kk in ((-0.55, 0.6), (-0.2, 0.95), (0.2, 0.95), (0.55, 0.6)):
                    pts += [cx + r * kk * math.cos(a + da),
                            cy + r * kk * math.sin(a + da)]
                cv.coords(b, *pts)
        elif self.kind == "chip":
            self.phase += 0.1 + load * 0.006
            n = len(self.pins)
            head = int(self.phase) % n
            for i, pin in enumerate(self.pins):
                d = (head - i) % n
                cv.itemconfig(pin, fill=self.hi if d == 0 else
                              self.mid if d == 1 else self.color)
            cv.itemconfig(self.core, stipple=STIP[min(3, int(load // 25))])
        else:
            self.phase += 0.08 + load * 0.004
            n = len(self.chips)
            head = int(self.phase) % n
            for i, c in enumerate(self.chips):
                d = (head - i) % n
                cv.itemconfig(c, stipple="" if d == 0 else
                              "gray50" if d == 1 else "gray12")


class Thermo:
    """Small thermometer; set_color() recolors it together with the digits."""
    def __init__(self, parent, sz, bg):
        k = sz * 0.075
        cv = self.cv = tk.Canvas(parent, width=12 * k + 2, height=24 * k + 2,
                                 bg=bg, highlightthickness=0)
        cv.pack(side="left", padx=(2, 0))

        def X(x):
            return (x + 3.5) * k + 1

        def Y(y):
            return (y + 10) * k + 1

        def stem(w, col):
            return cv.create_line(X(0), Y(-6.5), X(0), Y(4.5), width=max(1, w * k),
                                  fill=col, capstyle="round")

        def bulb(r, col):
            return cv.create_oval(X(-r), Y(8.6 - r), X(r), Y(8.6 + r),
                                  fill=col, outline="")

        self.items = [stem(5.4, GRAY), bulb(5, GRAY)]
        stem(2.4, bg)
        bulb(3, bg)
        self.items.append(cv.create_line(X(0), Y(8), X(0), Y(-1),
                                         width=max(1, 2 * k), fill=GRAY,
                                         capstyle="round"))
        self.items.append(bulb(2.4, GRAY))
        for y in (-5, -1):
            self.items.append(cv.create_line(X(5), Y(y), X(8), Y(y),
                                             width=max(1, 1.2 * k), fill=GRAY,
                                             capstyle="round"))
        self.col = None

    def set_color(self, col):
        if col != self.col:
            self.col = col
            for i in self.items:
                self.cv.itemconfig(i, fill=col)


# ---------- UI ----------
class App:
    def __init__(self):
        try:
            open(LOG, "w").close()
        except Exception:
            pass
        self.s = Sensors()
        self.data = {}
        self._last_beep = 0
        self.cfg = dict(DEFAULTS)
        self.locked = False
        self.saved = {}
        try:
            with open(CFG) as f:
                self.saved = json.load(f)
            self.cfg.update({k: v for k, v in self.saved.items() if k in DEFAULTS})
            self.locked = bool(self.saved.get("locked", False))
        except Exception:
            pass

        self.root = r = tk.Tk()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        self.lockvar = tk.BooleanVar(value=self.locked)
        self.menu = tk.Menu(r, tearoff=0)
        self.menu.add_checkbutton(label="Закрепить", variable=self.lockvar,
                                  command=self._toggle_lock)
        self.menu.add_command(label="Настройки…", command=self._settings)
        self.menu.add_separator()
        self.menu.add_command(label="Выход", command=self._quit)
        self.bar = None
        self.win = None
        self._build()
        self._place()
        threading.Thread(target=self._poll, daemon=True).start()
        self._refresh()
        self._spin()
        self._keep_on_top()

    # --- building ---
    def _val(self, sz, width=5, anchor="e"):
        lb = tk.Label(self.bar, text="--", fg=GRAY, bg=self.cfg["bg"], width=width,
                      anchor=anchor, font=("Segoe UI Semibold", sz))
        lb.pack(side="left")
        return lb

    def _build(self):
        r, c = self.root, self.cfg
        if self.bar is not None:
            self.bar.destroy()
        bg, sz = c["bg"], int(c["size"])
        r.configure(bg=bg, cursor="arrow" if self.locked else "fleur")
        r.attributes("-alpha", float(c["alpha"]))
        self.bar = tk.Frame(r, bg=bg)
        self.bar.pack()
        self.lbl, self.icons, self.thermo = {}, {}, {}
        for i, (name, color, has_temp) in enumerate(GROUPS):
            if i:
                tk.Frame(self.bar, width=1, bg="#3a3a3a").pack(
                    side="left", fill="y", pady=5, padx=(sz + 2, 0))
            lc = c["icon_" + name.lower()] or c["letters"] or color
            self.icons[name] = Icon(self.bar, KINDS[name], sz, lc, bg)
            self.lbl[name + "l"] = self._val(sz)
            if has_temp:
                self.thermo[name] = Thermo(self.bar, sz, bg)
                self.lbl[name + "t"] = self._val(sz, 4, "w")
        tk.Frame(self.bar, width=1, bg="#3a3a3a").pack(
            side="left", fill="y", pady=5, padx=(sz + 2, 0))
        self.btns = []
        for glyph, key, act in (("↻", "btn_reboot", "reboot"),
                                ("⏻", "btn_off", "shutdown")):
            col = c[key]
            b = tk.Label(self.bar, text=glyph, fg=col, bg=bg,
                         font=("Segoe UI Symbol", sz + 2), cursor="hand2")
            b.pack(side="left", padx=(sz, 0))
            b.bind("<Enter>", lambda e, w=b: w.config(fg="#ffffff"))
            b.bind("<Leave>", lambda e, w=b, k=col: w.config(fg=k))
            self.btns.append((b, act))
        tk.Frame(self.bar, width=8, bg=bg).pack(side="left")
        for w in [r, self.bar] + self.bar.winfo_children():
            w.bind("<Button-1>", self._start)
            w.bind("<B1-Motion>", self._drag)
            w.bind("<ButtonRelease-1>", self._save)
            w.bind("<Button-3>", self._popup)
        for b, act in self.btns:  # buttons click instead of dragging
            b.bind("<Button-1>", lambda e, a=act: self._power(a))

    def _place(self):
        r = self.root
        r.update_idletasks()
        w, h = r.winfo_reqwidth(), r.winfo_reqheight()
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        x, y = self.saved.get("x"), self.saved.get("y")
        if x is None or y is None:
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0)
            tb = sh - rect.bottom if rect.bottom else 0
            tb = tb if tb > 0 else 48
            x, y = sw - w - 340, sh - tb + (tb - h) // 2
        x = max(0, min(int(x), sw - w))
        y = max(0, min(int(y), sh - h))
        self.pos = (x, y, w, h)
        r.geometry(f"{w}x{h}+{x}+{y}")
        log(f"place x={x} y={y} size={w}x{h} screen={sw}x{sh}")
        for ms in (300, 1500, 4000):
            r.after(ms, self._reapply)

    def _reapply(self):
        r = self.root
        x, y = self.pos[0], self.pos[1]
        if (r.winfo_x(), r.winfo_y()) != (x, y):
            log(f"fix actual=({r.winfo_x()},{r.winfo_y()}) want=({x},{y})")
            r.geometry(f"+{x}+{y}")

    def _apply(self):
        """Rebuild after a settings change, keeping the top-left corner."""
        self._build()
        r = self.root
        r.geometry("")
        r.update_idletasks()
        w, h = r.winfo_reqwidth(), r.winfo_reqheight()
        x, y = self.pos[0], self.pos[1]
        self.pos = (x, y, w, h)
        r.geometry(f"{w}x{h}+{x}+{y}")
        self._save()

    # --- mouse / menu ---
    def _start(self, e):
        if not self.locked:
            self._dx, self._dy = (e.x_root - self.root.winfo_x(),
                                  e.y_root - self.root.winfo_y())

    def _drag(self, e):
        if self.locked:
            return
        nx, ny = e.x_root - self._dx, e.y_root - self._dy
        self.root.geometry(f"+{nx}+{ny}")
        self.pos = (nx, ny) + self.pos[2:]

    def _save(self, e=None):
        if e is not None and self.locked:
            return
        try:
            with open(CFG, "w") as f:
                json.dump({**self.cfg, "x": self.pos[0], "y": self.pos[1],
                           "locked": self.locked}, f)
        except Exception:
            pass

    def _toggle_lock(self):
        self.locked = self.lockvar.get()
        self.root.config(cursor="arrow" if self.locked else "fleur")
        self._save()

    def _popup(self, e):
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def _power(self, action):
        word = "Перезагрузить" if action == "reboot" else "Выключить"
        if self.cfg["confirm"] and not messagebox.askyesno(
                "Подтверждение", f"{word} компьютер?", parent=self.root):
            return
        subprocess.run(["shutdown", "/r" if action == "reboot" else "/s",
                        "/t", "0"])

    def _quit(self):
        self.root.destroy()
        os._exit(0)

    # --- settings window ---
    def _settings(self):
        if self.win is not None and self.win.winfo_exists():
            self.win.lift()
            return
        w = self.win = tk.Toplevel(self.root)
        w.title("Настройки монитора")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        pad = {"padx": 10, "pady": 4}

        def slider(row, text, lo, hi, val, cb):
            tk.Label(w, text=text).grid(row=row, column=0, sticky="w", **pad)
            sc = tk.Scale(w, from_=lo, to=hi, orient="horizontal", length=200)
            sc.set(val)
            sc.config(command=cb)  # set after the initial value, no rebuild on open
            sc.grid(row=row, column=1, **pad)

        slider(0, "Размер", 8, 20, self.cfg["size"],
               lambda v: self._set("size", int(float(v))))
        slider(1, "Прозрачность, %", 30, 100, int(self.cfg["alpha"] * 100),
               lambda v: self._set("alpha", int(float(v)) / 100))
        tk.Button(w, text="Цвет фона…", command=lambda: self._pick("bg")).grid(
            row=2, column=0, columnspan=2, sticky="ew", **pad)
        self.autovar = tk.BooleanVar(value=not self.cfg["color"])
        tk.Checkbutton(w, text="Цифры по нагрузке (зелёный/жёлтый/красный)",
                       variable=self.autovar, command=self._auto).grid(
            row=3, column=0, columnspan=2, sticky="w", **pad)
        tk.Button(w, text="Свой цвет цифр…",
                  command=lambda: self._pick("color")).grid(
            row=4, column=0, columnspan=2, sticky="ew", **pad)
        self.letvar = tk.BooleanVar(value=not self.cfg["letters"])
        tk.Checkbutton(w, text="Подписи CPU/GPU/RAM разных цветов",
                       variable=self.letvar, command=self._autoletters).grid(
            row=5, column=0, columnspan=2, sticky="w", **pad)
        tk.Button(w, text="Свой цвет букв…",
                  command=lambda: self._pick("letters")).grid(
            row=6, column=0, columnspan=2, sticky="ew", **pad)
        self.confvar = tk.BooleanVar(value=self.cfg["confirm"])
        tk.Checkbutton(w, text="Спрашивать подтверждение (перезагрузка/выключение)",
                       variable=self.confvar, command=self._confirm).grid(
            row=7, column=0, columnspan=2, sticky="w", **pad)
        slider(8, "Критич. t° CPU, °C", 60, 110, self.cfg["crit_cpu"],
               lambda v: self._setq("crit_cpu", int(float(v))))
        slider(9, "Критич. t° GPU, °C", 60, 100, self.cfg["crit_gpu"],
               lambda v: self._setq("crit_gpu", int(float(v))))
        self.sndvar = tk.BooleanVar(value=self.cfg["sound"])
        tk.Checkbutton(w, text="Звуковой сигнал при критической температуре",
                       variable=self.sndvar, command=self._sound).grid(
            row=10, column=0, columnspan=2, sticky="w", **pad)
        tk.Button(w, text="Проверить звук", command=lambda: threading.Thread(
            target=self._beep, daemon=True).start()).grid(
            row=11, column=0, columnspan=2, sticky="ew", **pad)
        tk.Button(w, text="Цвет кнопки ↻…",
                  command=lambda: self._pick("btn_reboot")).grid(
            row=12, column=0, sticky="ew", **pad)
        tk.Button(w, text="Цвет кнопки ⏻…",
                  command=lambda: self._pick("btn_off")).grid(
            row=12, column=1, sticky="ew", **pad)
        fr = tk.Frame(w)
        fr.grid(row=13, column=0, columnspan=2, sticky="ew", **pad)
        for i, n in enumerate(("CPU", "GPU", "RAM")):
            fr.columnconfigure(i, weight=1)
            tk.Button(fr, text=f"Значок {n}…",
                      command=lambda n=n: self._pick("icon_" + n.lower())).grid(
                row=0, column=i, sticky="ew", padx=2)
        tk.Button(w, text="Сбросить цвета значков", command=self._reset_icons).grid(
            row=14, column=0, columnspan=2, sticky="ew", **pad)
        tk.Button(w, text="Сбросить всё", command=self._reset).grid(
            row=15, column=0, columnspan=2, sticky="ew", **pad)

    def _set(self, key, val):
        if self.cfg[key] != val:
            self.cfg[key] = val
            self._apply()

    def _pick(self, key):
        res = colorchooser.askcolor(color=self.cfg[key] or "#e6e6e6", parent=self.win)
        if res and res[1]:
            self.cfg[key] = res[1]
            if key == "color":
                self.autovar.set(False)
            elif key == "letters":
                self.letvar.set(False)
            self._apply()

    def _auto(self):
        self.cfg["color"] = "" if self.autovar.get() else (self.cfg["color"] or "#e6e6e6")
        self._apply()

    def _autoletters(self):
        self.cfg["letters"] = "" if self.letvar.get() else (
            self.cfg["letters"] or "#e6e6e6")
        self._apply()

    def _setq(self, key, val):  # setting that needs no rebuild
        self.cfg[key] = val
        self._save()

    def _sound(self):
        self._setq("sound", self.sndvar.get())

    def _confirm(self):
        self.cfg["confirm"] = self.confvar.get()
        self._save()

    def _reset_icons(self):
        for n in ("cpu", "gpu", "ram"):
            self.cfg["icon_" + n] = ""
        self._apply()

    def _reset(self):
        self.cfg = dict(DEFAULTS)
        self.win.destroy()
        self._apply()

    # --- data / animation ---
    def _poll(self):
        psutil.cpu_percent(None)
        while True:
            gl, gt = self.s.gpu_stats()
            self.data = {
                "CPUl": psutil.cpu_percent(None), "CPUt": self.s.cpu_temp(),
                "GPUl": gl, "GPUt": gt,
                "RAMl": psutil.virtual_memory().percent,
            }
            time.sleep(1)

    def _refresh(self):
        fixed = self.cfg["color"]
        hot = []
        for key, lb in self.lbl.items():
            v = self.data.get(key)
            temp = key.endswith("t")
            if v is None:
                lb.config(text="--", fg=fixed or GRAY)
                self._tcolor(key, fixed or GRAY)
                continue
            lb.config(text=f"{v:.0f}°" if temp else f"{v:.0f}%")
            if temp:
                crit = self.cfg["crit_" + key[:3].lower()]
                if v >= crit:  # critical temperature: always red
                    col = RED
                    hot.append(key)
                else:
                    col = fixed or level_color(v, crit - 15, crit)
                lb.config(fg=col)
                self._tcolor(key, col)
            else:
                lb.config(fg=fixed or level_color(v, 60, 85))
        self._alarm(hot)
        self.root.after(500, self._refresh)

    def _tcolor(self, key, col):
        if key.endswith("t") and key[:3] in self.thermo:
            self.thermo[key[:3]].set_color(col)

    def _alarm(self, hot):
        """Beep while a temperature is critical (never for load)."""
        if not hot or not self.cfg["sound"] or winsound is None:
            self._last_beep = 0
            return
        now = time.time()
        if now - self._last_beep >= 10:
            self._last_beep = now
            threading.Thread(target=self._beep, daemon=True).start()

    @staticmethod
    def _beep():
        try:
            for _ in range(3):
                winsound.Beep(1200, 250)
                time.sleep(0.1)
        except Exception:
            pass

    def _spin(self):
        for name, icon in self.icons.items():
            icon.tick(self.data.get(name + "l"))
        self.root.after(40, self._spin)

    def _keep_on_top(self):
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.after(2000, self._keep_on_top)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if "--install" in sys.argv:
        install()
    elif "--uninstall" in sys.argv:
        uninstall()
    else:
        App().run()

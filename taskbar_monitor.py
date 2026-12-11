"""Taskbar monitor for Windows: CPU/GPU load+temp (with spinning fans), RAM load.

Install deps:   python -m pip install psutil nvidia-ml-py HardwareMonitor
Run:            python taskbar_monitor.py
Autostart on:   python taskbar_monitor.py --install     (asks for admin once)
Autostart off:  python taskbar_monitor.py --uninstall

Right click on the bar = menu: Закрепить / Настройки / Выход.
Settings: size, transparency, background color, values color.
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
from tkinter import colorchooser

import psutil

TASK = "TaskbarMonitor"
APPDATA = os.environ.get("APPDATA", ".")
CFG = os.path.join(APPDATA, "taskbar_monitor.json")
LOG = os.path.join(APPDATA, "taskbar_monitor.log")
GRAY = "#8a8a8a"
GREEN, YELLOW, RED = "#4ade80", "#facc15", "#f87171"
GROUPS = (("CPU", "#7dcfff", True), ("GPU", "#c4a7ff", True), ("RAM", "#9aa5b1", False))
DEFAULTS = {"size": 10, "alpha": 0.9, "bg": "#161616", "color": ""}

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


# ---------- spinning fan icon ----------
class Fan:
    def __init__(self, parent, size, color, bg):
        self.s = size
        self.cv = tk.Canvas(parent, width=size, height=size, bg=bg,
                            highlightthickness=0)
        self.cv.pack(side="left", padx=(0, 4))
        self.blades = [self.cv.create_polygon(0, 0, 0, 0, 0, 0, fill=color,
                                              outline="", smooth=True)
                       for _ in range(3)]
        c, hub = size / 2, size * 0.12
        self.cv.create_oval(c - hub, c - hub, c + hub, c + hub, fill=bg, outline="")
        self.draw(0)

    def draw(self, ang):
        c = self.s / 2
        r = c - 1
        for i, b in enumerate(self.blades):
            a = math.radians(ang + i * 120)
            pts = [c, c]
            for da, k in ((-0.55, 0.6), (-0.2, 0.95), (0.2, 0.95), (0.55, 0.6)):
                pts += [c + r * k * math.cos(a + da), c + r * k * math.sin(a + da)]
            self.cv.coords(b, *pts)


# ---------- UI ----------
class App:
    def __init__(self):
        try:
            open(LOG, "w").close()
        except Exception:
            pass
        self.s = Sensors()
        self.data = {}
        self.angle = {"CPU": 0.0, "GPU": 0.0}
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
    def _val(self, sz):
        lb = tk.Label(self.bar, text="--", fg=GRAY, bg=self.cfg["bg"], width=5,
                      anchor="e", font=("Segoe UI Semibold", sz))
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
        self.lbl, self.fans = {}, {}
        for i, (name, color, has_temp) in enumerate(GROUPS):
            if i:
                tk.Frame(self.bar, width=1, bg="#3a3a3a").pack(
                    side="left", fill="y", pady=5, padx=(sz + 2, 0))
            tk.Label(self.bar, text=name, fg=color, bg=bg,
                     font=("Segoe UI Semibold", max(sz - 1, 7))).pack(
                side="left", padx=(sz + 2, 4))
            if has_temp:
                self.fans[name] = Fan(self.bar, int(sz * 1.7), color, bg)
            self.lbl[name + "l"] = self._val(sz)
            if has_temp:
                self.lbl[name + "t"] = self._val(sz)
        tk.Frame(self.bar, width=8, bg=bg).pack(side="left")
        for w in [r, self.bar] + self.bar.winfo_children():
            w.bind("<Button-1>", self._start)
            w.bind("<B1-Motion>", self._drag)
            w.bind("<ButtonRelease-1>", self._save)
            w.bind("<Button-3>", self._popup)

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
        tk.Checkbutton(w, text="Цвет значений по нагрузке (зелёный/жёлтый/красный)",
                       variable=self.autovar, command=self._auto).grid(
            row=3, column=0, columnspan=2, sticky="w", **pad)
        tk.Button(w, text="Свой цвет значений…",
                  command=lambda: self._pick("color")).grid(
            row=4, column=0, columnspan=2, sticky="ew", **pad)
        tk.Button(w, text="Сбросить всё", command=self._reset).grid(
            row=5, column=0, columnspan=2, sticky="ew", **pad)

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
            self._apply()

    def _auto(self):
        self.cfg["color"] = "" if self.autovar.get() else (self.cfg["color"] or "#e6e6e6")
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
        for key, lb in self.lbl.items():
            v = self.data.get(key)
            temp = key.endswith("t")
            if v is None:
                lb.config(text="--", fg=fixed or GRAY)
            else:
                lb.config(text=f"{v:.0f}°" if temp else f"{v:.0f}%",
                          fg=fixed or level_color(v, 70 if temp else 60,
                                                  85))
        self.root.after(500, self._refresh)

    def _spin(self):
        for name, fan in self.fans.items():
            load = self.data.get(name + "l") or 0
            self.angle[name] = (self.angle[name] + 3 + load * 0.3) % 360
            fan.draw(self.angle[name])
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

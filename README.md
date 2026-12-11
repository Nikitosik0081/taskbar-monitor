# Taskbar Monitor

A small always-on-top bar for Windows that shows:
- CPU load and temperature
- GPU load and temperature (NVIDIA)
- RAM load
- spinning fan icons next to CPU and GPU (faster at higher load)
- reboot and shutdown buttons

Temperatures turn red at a critical value and a sound alert plays (temperature only, not load).
Size, transparency and colors are adjustable (right click, Settings).

## Requirements
- Windows 10/11
- Python 3.12+
- NVIDIA GPU for GPU stats
- Administrator rights for CPU temperature

## Install
```
python -m pip install psutil nvidia-ml-py HardwareMonitor
python taskbar_monitor.py
```

## Autostart
```
python taskbar_monitor.py --install
python taskbar_monitor.py --uninstall
```
Creates a Task Scheduler task that starts the bar at logon with admin rights.

## Notes
- Tested on Windows 11, Python 3.14, NVIDIA RTX 4060.
- CPU temperature is read through LibreHardwareMonitor (via the HardwareMonitor package).
- Settings are stored in %APPDATA%\taskbar_monitor.json.

## License
MIT

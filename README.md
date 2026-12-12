# Taskbar Monitor
<img width="754" height="40" alt="Снимок экрана 2026-12-12 122717" src="https://github.com/user-attachments/assets/da13524a-329a-49e0-8dd6-846944631c4a" />
[English](#english) | [Русский](#русский)

---

## English

A small always-on-top bar for Windows that shows:
- CPU load and temperature
- GPU load and temperature (NVIDIA)
- RAM load
- animated icons: the CPU chip, the GPU fan and the RAM stick react to load
- a thermometer icon next to each temperature
- reboot and shutdown buttons

Temperatures turn red at a critical value and a sound alert plays (temperature only, not load).

### Settings
Right click on the bar, then Settings:
- size and transparency
- colors of background, digits, letters, buttons and each icon separately
- critical temperature for CPU and GPU
- sound and confirmation before reboot/shutdown

"Закрепить" (Pin) locks the position so the bar cannot be moved by accident. Drag the bar with the left mouse button.

### Requirements
- Windows 10/11
- Python 3.12 or newer
- NVIDIA GPU for GPU stats
- Administrator rights for CPU temperature

### Install
```
python -m pip install psutil nvidia-ml-py HardwareMonitor
python taskbar_monitor.py
```

### Autostart
```
python taskbar_monitor.py --install
python taskbar_monitor.py --uninstall
```
Creates a Task Scheduler task that starts the bar at logon with admin rights. The second command removes it.

### Notes
- Tested on Windows 11, Python 3.14, NVIDIA RTX.
- CPU temperature is read through LibreHardwareMonitor (via the HardwareMonitor package).
- Settings are stored in `%APPDATA%\taskbar_monitor.json`.

---

## Русский

Небольшая полоса поверх панели задач Windows, которая показывает:
- загрузку и температуру процессора (CPU)
- загрузку и температуру видеокарты (GPU, NVIDIA)
- загрузку оперативной памяти (RAM)
- анимированные значки: процессор, вентилятор видеокарты и планка памяти реагируют на нагрузку
- значок градусника рядом с каждой температурой
- кнопки перезагрузки и выключения компьютера

При критической температуре цифры краснеют и звучит сигнал (только по температуре, не по нагрузке).

### Настройки
Правая кнопка мыши по полосе, пункт «Настройки»:
- размер и прозрачность
- цвет фона, цифр, букв, кнопок и каждого значка отдельно
- критическая температура для CPU и GPU
- звук и подтверждение перед перезагрузкой/выключением

Пункт «Закрепить» фиксирует положение полосы, чтобы её нельзя было случайно сдвинуть. Перетаскивать полосу можно левой кнопкой мыши.

### Требования
- Windows 10/11
- Python 3.12 или новее
- Видеокарта NVIDIA (для данных по GPU)
- Права администратора (для температуры процессора)

### Установка
```
python -m pip install psutil nvidia-ml-py HardwareMonitor
python taskbar_monitor.py
```

### Автозапуск вместе с Windows
```
python taskbar_monitor.py --install
python taskbar_monitor.py --uninstall
```
Команда создаёт задачу в планировщике, которая запускает полосу при входе в систему с правами администратора. Вторая команда убирает автозапуск.

### Примечания
- Проверялось на Windows 11, Python 3.14, видеокарте NVIDIA RTX.
- Температура процессора читается через LibreHardwareMonitor (пакет HardwareMonitor).
- Настройки хранятся в `%APPDATA%\taskbar_monitor.json`.

---

## License
MIT

# 💻 Laptop Hardware Status Monitor

# NOTE:   THIS SCRIPT IS ONLY FOR LINUX........

A Python hardware status monitoring script for laptops. Displays real-time **Battery Status**, **Cooling/Thermal Status**, and **Fan Speed & Status**.

## ✨ Features

- **🔋 Battery Status Monitor**: Real-time charge level percentage bar, power draw (Watts), voltage, battery health %, cycle count, time remaining, and AC power status.
- **❄️ Cooling & Thermal Status**: ACPI platform thermal profile monitoring, component temperature sensors, threshold warnings, and overall thermal state evaluation.
- **🌀 Fan Running Status & Speed**: Hardware fan RPM monitoring (via `psutil` & `sysfs`), vendor fan modes (Lenovo, ASUS, ThinkPad EC, Dell), and automatic EC control state detection.
- **📊 Interactive Live Dashboard**: Built-in auto-updating terminal UI powered by `rich`.
- **⚡ Single-shot & JSON Modes**: Easily capture snapshots or output JSON data for integration with scripts and status bars (Waybar, Polybar, tmux, i3blocks).

## 🚀 Installation & Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/xionai127/laptop-status.git
   cd laptop-status
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

## 📖 Usage

### Live Interactive Dashboard (Default)
```bash
python3 laptop_status.py
```

### Single-Shot / Snapshot Mode
```bash
python3 laptop_status.py --once
```

### JSON Output Mode
```bash
python3 laptop_status.py --json
```

### Custom Refresh Interval
```bash
python3 laptop_status.py --interval 1.0
```

## 📄 License

MIT License

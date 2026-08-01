#!/usr/bin/env python3
"""
Laptop Hardware Status Monitor
Displays Laptop Battery Status, Cooling/Thermal Status, and Fan Running Status & Speed.

Supports:
- CLI Live Dashboard Mode (auto-updating UI using 'rich')
- Single-shot / Snapshot mode
- JSON export mode for script integration
- Cross-platform hardware detection with psutil + sysfs/ACPI fallbacks
"""

import os
import sys
import glob
import time
import json
import argparse
import psutil

# Try importing Rich for enhanced terminal UI
try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.live import Live
    from rich.layout import Layout
    from rich.text import Text
    from rich.columns import Columns
    from rich.progress import BarColumn, Progress, TextColumn
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


def format_secs(seconds):
    """Format seconds into HH:MM:SS or string representation."""
    if seconds == psutil.POWER_TIME_UNLIMITED:
        return "Unlimited (AC Power)"
    if seconds == psutil.POWER_TIME_UNKNOWN or seconds is None or seconds < 0:
        return "Calculating..."
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m {secs:02d}s"


def get_battery_info():
    """Gather comprehensive laptop battery metrics."""
    info = {
        "present": False,
        "percent": 0.0,
        "plugged": False,
        "status": "Unknown",
        "secsleft": None,
        "formatted_time": "N/A",
        "power_draw_w": None,
        "health_percent": None,
        "energy_now_wh": None,
        "energy_full_wh": None,
        "energy_full_design_wh": None,
        "voltage_v": None,
        "cycle_count": None,
        "capacity_level": "N/A",
        "manufacturer": "N/A",
        "model_name": "N/A",
        "technology": "N/A"
    }

    psutil_batt = psutil.sensors_battery()
    if psutil_batt is not None:
        info["present"] = True
        info["percent"] = round(psutil_batt.percent, 1)
        info["plugged"] = psutil_batt.power_plugged
        info["secsleft"] = psutil_batt.secsleft
        info["formatted_time"] = format_secs(psutil_batt.secsleft)
        info["status"] = "Charging" if psutil_batt.power_plugged and psutil_batt.percent < 100 else (
            "Full" if psutil_batt.power_plugged else "Discharging"
        )

    # Inspect Linux sysfs for deeper battery metrics
    battery_paths = glob.glob("/sys/class/power_supply/BAT*")
    if battery_paths:
        bat_dir = battery_paths[0]
        info["present"] = True

        def read_sysfs(name):
            p = os.path.join(bat_dir, name)
            if os.path.exists(p):
                try:
                    with open(p, "r") as f:
                        return f.read().strip()
                except Exception:
                    pass
            return None

        status = read_sysfs("status")
        if status:
            info["status"] = status

        capacity = read_sysfs("capacity")
        if capacity:
            try:
                info["percent"] = float(capacity)
            except ValueError:
                pass

        # Power draw in Watts
        power_now = read_sysfs("power_now")
        current_now = read_sysfs("current_now")
        voltage_now = read_sysfs("voltage_now")

        if voltage_now:
            try:
                info["voltage_v"] = round(float(voltage_now) / 1e6, 2)
            except ValueError:
                pass

        if power_now:
            try:
                info["power_draw_w"] = round(float(power_now) / 1e6, 2)
            except ValueError:
                pass
        elif current_now and info["voltage_v"]:
            try:
                current_a = float(current_now) / 1e6
                info["power_draw_w"] = round(current_a * info["voltage_v"], 2)
            except ValueError:
                pass

        # Energy / Capacity Wh
        energy_now = read_sysfs("energy_now") or read_sysfs("charge_now")
        energy_full = read_sysfs("energy_full") or read_sysfs("charge_full")
        energy_full_design = read_sysfs("energy_full_design") or read_sysfs("charge_full_design")

        if energy_now:
            try:
                info["energy_now_wh"] = round(float(energy_now) / 1e6, 2)
            except ValueError:
                pass

        if energy_full:
            try:
                info["energy_full_wh"] = round(float(energy_full) / 1e6, 2)
            except ValueError:
                pass

        if energy_full_design:
            try:
                info["energy_full_design_wh"] = round(float(energy_full_design) / 1e6, 2)
            except ValueError:
                pass

        if info["energy_full_wh"] and info["energy_full_design_wh"] and info["energy_full_design_wh"] > 0:
            info["health_percent"] = round((info["energy_full_wh"] / info["energy_full_design_wh"]) * 100, 1)

        cycle_count = read_sysfs("cycle_count")
        if cycle_count:
            try:
                info["cycle_count"] = int(cycle_count)
            except ValueError:
                pass

        for key in ["capacity_level", "manufacturer", "model_name", "technology"]:
            val = read_sysfs(key)
            if val:
                info[key] = val

    # AC Adapter check
    ac_paths = glob.glob("/sys/class/power_supply/AD*") + glob.glob("/sys/class/power_supply/AC*")
    if ac_paths:
        online_file = os.path.join(ac_paths[0], "online")
        if os.path.exists(online_file):
            try:
                with open(online_file) as f:
                    info["plugged"] = (f.read().strip() == "1")
            except Exception:
                pass

    return info


def get_cooling_info():
    """Gather thermal zones, component temperatures, and cooling system profile."""
    cooling_info = {
        "platform_profile": "N/A",
        "profile_choices": [],
        "overall_state": "COOL",
        "max_temp": 0.0,
        "sensors": {},
        "cooling_devices": []
    }

    # ACPI Platform Profile (e.g. balanced, performance, low-power)
    profile_file = "/sys/firmware/acpi/platform_profile"
    if os.path.exists(profile_file):
        try:
            with open(profile_file) as f:
                cooling_info["platform_profile"] = f.read().strip()
        except Exception:
            pass

    choices_file = "/sys/firmware/acpi/platform_profile_choices"
    if os.path.exists(choices_file):
        try:
            with open(choices_file) as f:
                cooling_info["profile_choices"] = f.read().strip().split()
        except Exception:
            pass

    # Read Temperatures via psutil
    try:
        temps = psutil.sensors_temperatures()
        for chip_name, entries in temps.items():
            chip_sensors = []
            for entry in entries:
                label = entry.label or chip_name
                current = entry.current
                high = entry.high if (entry.high and entry.high < 150) else None
                critical = entry.critical if (entry.critical and entry.critical < 150) else None

                if current and current > cooling_info["max_temp"]:
                    cooling_info["max_temp"] = current

                chip_sensors.append({
                    "label": label,
                    "current": current,
                    "high": high,
                    "critical": critical
                })
            cooling_info["sensors"][chip_name] = chip_sensors
    except Exception:
        pass

    # Read thermal cooling devices (e.g. CPU throttlers, PCIe speed managers)
    for dev in sorted(glob.glob("/sys/class/thermal/cooling_device*")):
        t_file = os.path.join(dev, "type")
        c_file = os.path.join(dev, "cur_state")
        m_file = os.path.join(dev, "max_state")
        if os.path.exists(t_file):
            try:
                with open(t_file) as f:
                    dev_type = f.read().strip()
                cur_state = open(c_file).read().strip() if os.path.exists(c_file) else "0"
                max_state = open(m_file).read().strip() if os.path.exists(m_file) else "0"
                cooling_info["cooling_devices"].append({
                    "name": os.path.basename(dev),
                    "type": dev_type,
                    "cur_state": cur_state,
                    "max_state": max_state
                })
            except Exception:
                pass

    # Determine thermal state grade
    max_t = cooling_info["max_temp"]
    if max_t >= 90:
        cooling_info["overall_state"] = "CRITICAL (THROTTLING RISK)"
    elif max_t >= 80:
        cooling_info["overall_state"] = "HOT"
    elif max_t >= 65:
        cooling_info["overall_state"] = "WARM"
    else:
        cooling_info["overall_state"] = "OPTIMAL / COOL"

    return cooling_info


def get_fan_info():
    """Gather Fan Running Status, Fan Speed (RPM), and hardware fan modes."""
    fan_info = {
        "has_rpm_sensors": False,
        "fans": [],
        "overall_status": "Unknown",
        "vendor_mode": "N/A"
    }

    # Method 1: psutil.sensors_fans()
    try:
        psutil_fans = psutil.sensors_fans()
        for chip_name, entries in psutil_fans.items():
            for entry in entries:
                label = entry.label or chip_name
                current_rpm = entry.current
                fan_info["fans"].append({
                    "name": f"{chip_name} ({label})",
                    "rpm": current_rpm,
                    "status": "Running" if current_rpm > 0 else "Stopped"
                })
                fan_info["has_rpm_sensors"] = True
    except Exception:
        pass

    # Method 2: sysfs hwmon fan inputs
    if not fan_info["has_rpm_sensors"]:
        for hw in glob.glob("/sys/class/hwmon/hwmon*"):
            name_file = os.path.join(hw, "name")
            chip_name = open(name_file).read().strip() if os.path.exists(name_file) else os.path.basename(hw)
            fan_inputs = glob.glob(os.path.join(hw, "fan*_input"))
            for fi in fan_inputs:
                try:
                    rpm = int(open(fi).read().strip())
                    label_file = fi.replace("_input", "_label")
                    label = open(label_file).read().strip() if os.path.exists(label_file) else os.path.basename(fi)
                    fan_info["fans"].append({
                        "name": f"{chip_name} ({label})",
                        "rpm": rpm,
                        "status": "Running" if rpm > 0 else "Stopped"
                    })
                    fan_info["has_rpm_sensors"] = True
                except Exception:
                    pass

    # Method 3: ThinkPad /proc/acpi/ibm/fan
    thinkpad_fan = "/proc/acpi/ibm/fan"
    if os.path.exists(thinkpad_fan):
        try:
            with open(thinkpad_fan) as f:
                content = f.read()
                rpm = 0
                status = "Unknown"
                for line in content.splitlines():
                    if line.startswith("speed:"):
                        rpm = int(line.split(":")[1].strip())
                    elif line.startswith("status:"):
                        status = line.split(":")[1].strip()
                fan_info["fans"].append({
                    "name": "ThinkPad EC Fan",
                    "rpm": rpm,
                    "status": f"{status.capitalize()} ({rpm} RPM)"
                })
                fan_info["has_rpm_sensors"] = True
        except Exception:
            pass

    # Method 4: Check Lenovo / ASUS / Dell vendor fan modes
    vendor_paths = [
        "/sys/devices/platform/ideapad_acpi/fan_mode",
        "/sys/bus/platform/devices/ideapad_acpi/fan_mode",
    ] + glob.glob("/sys/devices/platform/*/fan_mode") + glob.glob("/sys/devices/pci*/**/fan_mode", recursive=False)

    for p in vendor_paths:
        if os.path.exists(p) and os.path.isfile(p):
            try:
                val = open(p).read().strip()
                mode_map = {"0": "Standard", "1": "Dust Cleaning / Super Silent", "2": "Efficient / Performance"}
                fan_info["vendor_mode"] = mode_map.get(val, f"Vendor Fan Mode ({val})")
                break
            except Exception:
                pass

    asus_fan_mode = "/sys/devices/platform/asus-nb-wmi/fan_boost_mode"
    if os.path.exists(asus_fan_mode):
        try:
            val = open(asus_fan_mode).read().strip()
            mode_map = {"0": "Normal", "1": "Overboost / Turbo", "2": "Silent"}
            fan_info["vendor_mode"] = mode_map.get(val, f"ASUS Mode ({val})")
        except Exception:
            pass

    # Determine overall fan status
    if fan_info["has_rpm_sensors"] and fan_info["fans"]:
        active_fans = [f for f in fan_info["fans"] if f["rpm"] > 0]
        if active_fans:
            rpms_str = ", ".join([f"{f['name']}: {f['rpm']} RPM" for f in active_fans])
            fan_info["overall_status"] = f"Running ({rpms_str})"
        else:
            fan_info["overall_status"] = "Stopped (0 RPM)"
    else:
        # Many modern laptops manage fans automatically via EC without exposing direct tachometer files
        fan_info["overall_status"] = "EC Auto-Controlled (Managed by Hardware/ACPI Profile)"

    return fan_info


def make_progress_bar(percent, length=20):
    """Generate a clean ASCII progress bar for terminal display."""
    percent = max(0.0, min(100.0, percent))
    filled = int(round(length * percent / 100.0))
    bar = "█" * filled + "░" * (length - filled)
    return f"[{bar}] {percent:.1f}%"


def print_plain_snapshot():
    """Print clean plain text summary for snapshot mode or non-Rich environments."""
    bat = get_battery_info()
    cool = get_cooling_info()
    fan = get_fan_info()

    print("=" * 65)
    print("        LAPTOP HARDWARE MONITORING REPORT")
    print("=" * 65)

    print("\n--- 🔋 BATTERY STATUS ---")
    if bat["present"]:
        plug_str = "🔌 Plugged In (AC)" if bat["plugged"] else "🔋 On Battery"
        print(f"  Level          : {make_progress_bar(bat['percent'])}")
        print(f"  Status         : {bat['status']} ({plug_str})")
        print(f"  Time Remaining : {bat['formatted_time']}")
        if bat['power_draw_w'] is not None:
            print(f"  Power Rate     : {bat['power_draw_w']} W")
        if bat['voltage_v'] is not None:
            print(f"  Voltage        : {bat['voltage_v']} V")
        if bat['health_percent'] is not None:
            print(f"  Battery Health : {bat['health_percent']}% ({bat['energy_full_wh']} Wh / {bat['energy_full_design_wh']} Wh design)")
        if bat['cycle_count'] is not None:
            print(f"  Cycle Count    : {bat['cycle_count']}")
        if bat['manufacturer'] != 'N/A' or bat['model_name'] != 'N/A':
            print(f"  Model          : {bat['manufacturer']} {bat['model_name']}")
    else:
        print("  Battery        : No battery detected or Desktop system.")

    print("\n--- ❄️ COOLING & THERMAL STATUS ---")
    print(f"  Thermal State  : {cool['overall_state']}")
    print(f"  ACPI Profile   : {cool['platform_profile'].upper()}")
    if cool['profile_choices']:
        print(f"  Available Modes: {', '.join(cool['profile_choices'])}")
    print(f"  Max Temperature: {cool['max_temp']} °C")
    print("  Sensors        :")
    for chip, sensors in cool["sensors"].items():
        for s in sensors:
            crit_str = f" (Crit: {s['critical']}°C)" if s['critical'] else ""
            print(f"    - {chip} [{s['label']}]: {s['current']} °C{crit_str}")

    print("\n--- 🌀 FAN RUNNING STATUS & SPEED ---")
    print(f"  Fan Status     : {fan['overall_status']}")
    if fan['vendor_mode'] != 'N/A':
        print(f"  Vendor Fan Mode: {fan['vendor_mode']}")

    if fan["has_rpm_sensors"]:
        for f in fan["fans"]:
            print(f"    - {f['name']}: {f['status']} ({f['rpm']} RPM)")
    else:
        print("    * Note: Modern Embedded Controller (EC) manages fan speed automatically")
        print("      based on ACPI Platform Profile and real-time temperatures.")

    print("=" * 65)


def create_rich_dashboard():
    """Construct Rich Panels for live dashboard."""
    bat = get_battery_info()
    cool = get_cooling_info()
    fan = get_fan_info()

    # 1. Battery Table
    bat_table = Table(show_header=False, box=None, padding=(0, 1))
    bat_table.add_column("Key", style="bold cyan")
    bat_table.add_column("Value", style="bold white")

    p_bar = make_progress_bar(bat['percent'], 18)
    color = "green" if bat['percent'] > 50 else ("yellow" if bat['percent'] > 20 else "red")

    bat_table.add_row("Charge Level", f"[{color}]{p_bar}[/{color}]")
    plug_text = "[bold green]🔌 AC Power Connected[/bold green]" if bat['plugged'] else "[bold yellow]🔋 On Battery[/bold yellow]"
    bat_table.add_row("State", f"{bat['status']} ({plug_text})")
    bat_table.add_row("Time Left", bat['formatted_time'])

    if bat['power_draw_w'] is not None:
        bat_table.add_row("Power Rate", f"{bat['power_draw_w']} W")
    if bat['voltage_v'] is not None:
        bat_table.add_row("Voltage", f"{bat['voltage_v']} V")
    if bat['health_percent'] is not None:
        bat_table.add_row("Health", f"[green]{bat['health_percent']}%[/green] ({bat['energy_full_wh']} / {bat['energy_full_design_wh']} Wh)")
    if bat['cycle_count'] is not None:
        bat_table.add_row("Cycles", str(bat['cycle_count']))
    if bat['manufacturer'] != 'N/A' or bat['model_name'] != 'N/A':
        bat_table.add_row("Hardware", f"{bat['manufacturer']} {bat['model_name']}")

    bat_panel = Panel(bat_table, title="🔋 [bold magenta]Laptop Battery Status[/bold magenta]", border_style="magenta")

    # 2. Cooling Table
    cool_table = Table(show_header=True, header_style="bold blue", box=None, padding=(0, 1))
    cool_table.add_column("Sensor / Component")
    cool_table.add_column("Temp (°C)", justify="right")
    cool_table.add_column("Threshold", justify="right")

    for chip, sensors in cool["sensors"].items():
        for s in sensors:
            t = s['current']
            t_color = "green" if t < 60 else ("yellow" if t < 80 else "red")
            crit = f"{s['critical']}°C" if s['critical'] else "N/A"
            cool_table.add_row(f"{chip} ({s['label']})", f"[{t_color}]{t:.1f} °C[/{t_color}]", crit)

    profile_text = f"[bold green]{cool['platform_profile'].upper()}[/bold green]"
    if cool['profile_choices']:
        profile_text += f" (Modes: {', '.join(cool['profile_choices'])})"

    cool_summary = (
        f"[bold]Thermal Profile:[/bold] {profile_text}\n"
        f"[bold]Thermal Status:[/bold] [bold green]{cool['overall_state']}[/bold green]\n"
        f"[bold]Peak Temperature:[/bold] [bold red]{cool['max_temp']} °C[/bold red]\n"
    )

    cool_layout = Table.grid(padding=1)
    cool_layout.add_row(Text.from_markup(cool_summary))
    cool_layout.add_row(cool_table)

    cool_panel = Panel(cool_layout, title="❄️ [bold blue]Cooling & Thermal Status[/bold blue]", border_style="blue")

    # 3. Fan Panel
    fan_table = Table(show_header=False, box=None, padding=(0, 1))
    fan_table.add_column("Key", style="bold cyan")
    fan_table.add_column("Value", style="bold white")

    fan_table.add_row("Overall Status", f"[bold green]{fan['overall_status']}[/bold green]")
    if fan['vendor_mode'] != 'N/A':
        fan_table.add_row("Hardware Profile", fan['vendor_mode'])

    if fan["has_rpm_sensors"]:
        for f in fan["fans"]:
            r_color = "green" if f['rpm'] > 0 else "dim"
            fan_table.add_row(f['name'], f"[{r_color}]{f['status']} ({f['rpm']} RPM)[/{r_color}]")
    else:
        fan_table.add_row(
            "RPM Hardware Sensor",
            "[dim]Auto EC Control (Fans active based on thermal load)[/dim]"
        )

    fan_panel = Panel(fan_table, title="🌀 [bold cyan]Fan Running Status & Speed[/bold cyan]", border_style="cyan")

    # Combine into top layout
    layout = Table.grid(expand=True)
    layout.add_row(bat_panel)
    layout.add_row(cool_panel)
    layout.add_row(fan_panel)

    return layout


def main():
    parser = argparse.ArgumentParser(
        description="Monitor Laptop Battery Status, Cooling/Thermal Status, and Fan Running Status & Speed."
    )
    parser.add_argument("--once", "--snapshot", action="store_true", help="Print status report once and exit.")
    parser.add_argument("--json", action="store_true", help="Output status data as JSON.")
    parser.add_argument("--interval", type=float, default=2.0, help="Refresh interval in seconds for live mode (default: 2.0).")
    args = parser.parse_args()

    if args.json:
        data = {
            "battery": get_battery_info(),
            "cooling": get_cooling_info(),
            "fan": get_fan_info()
        }
        print(json.dumps(data, indent=2))
        return

    if args.once or not RICH_AVAILABLE:
        print_plain_snapshot()
        return

    # Live Dashboard with Rich
    console = Console()
    console.print("[bold green]Starting Laptop Status Monitor Live Dashboard... (Press Ctrl+C to exit)[/bold green]\n")
    try:
        with Live(create_rich_dashboard(), refresh_per_second=1.0 / args.interval, console=console) as live:
            while True:
                time.sleep(args.interval)
                live.update(create_rich_dashboard())
    except KeyboardInterrupt:
        console.print("\n[bold yellow]Exited Laptop Status Monitor.[/bold yellow]")


if __name__ == "__main__":
    main()

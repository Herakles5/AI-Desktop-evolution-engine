#!/usr/bin/env python3
"""AION NEXUS Sensor- & Hardware-Telemetrie mit Schwellwerten und Alarm-Hinweisen.

Erfasst lokale Hardware-/OS-Sensoren (CPU-/GPU-Temperaturen, Lüfter, Load,
RAM, USB-HDD-Auslastung) sowie optional die aktuelle USGS-Erdbebenlage
(2.5+ Magnitude, 24h) und schreibt alles nach aion_sensor_telemetry.json.
aion-watch liest diese Datei und zeigt Status + Alarm-Hinweise live an.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_FILE = os.path.join(BASE, "aion_sensor_telemetry.json")
HDD_MOUNT = "/media/root/0EA84985A8496BF1"
USGS_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson"
SEISMIC_REFRESH_SEC = 300

THRESHOLDS = {
    "cpu_temp_warn_c": float(os.getenv("AION_SENSOR_CPU_TEMP_WARN_C", "80")),
    "cpu_temp_alarm_c": float(os.getenv("AION_SENSOR_CPU_TEMP_ALARM_C", "90")),
    "load_warn_factor": float(os.getenv("AION_SENSOR_LOAD_WARN_FACTOR", "1.15")),
    "load_alarm_factor": float(os.getenv("AION_SENSOR_LOAD_ALARM_FACTOR", "2.0")),
    "mem_avail_warn_pct": float(os.getenv("AION_SENSOR_MEM_WARN_PCT", "12")),
    "mem_avail_alarm_pct": float(os.getenv("AION_SENSOR_MEM_ALARM_PCT", "6")),
    "hdd_used_warn_pct": float(os.getenv("AION_SENSOR_HDD_WARN_PCT", "88")),
    "hdd_used_alarm_pct": float(os.getenv("AION_SENSOR_HDD_ALARM_PCT", "94")),
    "seismic_warn_mag": float(os.getenv("AION_SENSOR_SEISMIC_WARN_MAG", "6.0")),
}


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except Exception:
        return ""


def _read_temps():
    temps = []
    try:
        hwmons = sorted(
            d for d in os.listdir("/sys/class/hwmon")
            if d.startswith("hwmon")
        )
    except Exception:
        hwmons = []
    for hw in hwmons:
        hpath = os.path.join("/sys/class/hwmon", hw)
        source = _read_text(os.path.join(hpath, "name")) or hw
        for fname in sorted(os.listdir(hpath)) if os.path.isdir(hpath) else []:
            if not fname.startswith("temp") or not fname.endswith("_input"):
                continue
            raw = _read_text(os.path.join(hpath, fname))
            try:
                celsius = round(float(raw) / 1000.0, 1)
            except Exception:
                continue
            if celsius < -30 or celsius > 150:
                continue
            label = _read_text(os.path.join(hpath, fname.replace("_input", "_label")))
            temps.append({"source": source, "label": label or fname.replace("_input", ""), "celsius": celsius})
    return temps


def _read_fans():
    fans = []
    try:
        hwmons = sorted(d for d in os.listdir("/sys/class/hwmon") if d.startswith("hwmon"))
    except Exception:
        hwmons = []
    for hw in hwmons:
        hpath = os.path.join("/sys/class/hwmon", hw)
        source = _read_text(os.path.join(hpath, "name")) or hw
        for fname in sorted(os.listdir(hpath)) if os.path.isdir(hpath) else []:
            if not fname.startswith("fan") or not fname.endswith("_input"):
                continue
            raw = _read_text(os.path.join(hpath, fname))
            try:
                rpm = int(float(raw))
            except Exception:
                continue
            if rpm > 0:
                fans.append({"source": source, "label": fname.replace("_input", ""), "rpm": rpm})
    return fans


def _read_meminfo():
    info = {}
    for line in _read_text("/proc/meminfo").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            parts = v.strip().split()
            if parts:
                try:
                    info[k] = int(parts[0])  # kB
                except Exception:
                    pass
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", 0)
    return {
        "mem_total_mb": round(total / 1024.0, 1),
        "mem_available_mb": round(avail / 1024.0, 1),
        "mem_available_pct": round((avail / total * 100.0) if total else 0.0, 1),
    }


def _read_loadavg():
    try:
        parts = _read_text("/proc/loadavg").split()
        return [float(parts[0]), float(parts[1]), float(parts[2])]
    except Exception:
        return [0.0, 0.0, 0.0]


def _read_disk():
    mount = HDD_MOUNT if os.path.isdir(HDD_MOUNT) else "/"
    try:
        usage = shutil.disk_usage(mount)
        used_pct = round(usage.used / usage.total * 100.0, 1) if usage.total else 0.0
        return {
            "mount": mount,
            "used_pct": used_pct,
            "free_gb": round(usage.free / (1024 ** 3), 1),
            "total_gb": round(usage.total / (1024 ** 3), 1),
        }
    except Exception as e:
        return {"mount": mount, "used_pct": None, "free_gb": None, "total_gb": None, "error": str(e)}


def _read_seismic(previous: dict | None):
    prev = previous or {}
    now = time.time()
    last_attempt = float(prev.get("fetched_epoch", 0) or 0)
    if prev and now - last_attempt < SEISMIC_REFRESH_SEC:
        return prev
    result = {
        "available": False,
        "source": "USGS M2.5+ 24h",
        "fetched_epoch": now,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        req = urllib.request.Request(USGS_URL, headers={"User-Agent": "AionNexusSensorMonitor/1.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        features = data.get("features") or []
        mags = []
        latest = None
        for feat in features:
            props = feat.get("properties") or {}
            mag = props.get("mag")
            if isinstance(mag, (int, float)):
                mags.append(float(mag))
                if latest is None or (props.get("time") or 0) > (latest.get("time") or 0):
                    latest = {
                        "magnitude": round(float(mag), 1),
                        "place": props.get("place") or "unbekannt",
                        "time": props.get("time") or 0,
                    }
        result.update({
            "available": True,
            "count": len(features),
            "max_magnitude": round(max(mags), 1) if mags else None,
            "latest": latest,
        })
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
    return result


def evaluate_alarms(metrics: dict, thresholds: dict) -> list[dict]:
    """Reine Schwellwertprüfung (testbar ohne Hardwarezugriff)."""
    alarms = []

    def add(level, metric, value, threshold, message):
        alarms.append({
            "level": level,
            "metric": metric,
            "value": value,
            "threshold": threshold,
            "message": message,
        })

    cpu_temp = metrics.get("cpu_temp_c")
    if isinstance(cpu_temp, (int, float)):
        if cpu_temp >= thresholds["cpu_temp_alarm_c"]:
            add("ALARM", "cpu_temp", cpu_temp, thresholds["cpu_temp_alarm_c"],
                f"CPU-Temperatur {cpu_temp:.0f}°C (Alarm ab {thresholds['cpu_temp_alarm_c']:.0f}°C)")
        elif cpu_temp >= thresholds["cpu_temp_warn_c"]:
            add("WARN", "cpu_temp", cpu_temp, thresholds["cpu_temp_warn_c"],
                f"CPU-Temperatur {cpu_temp:.0f}°C (Warnung ab {thresholds['cpu_temp_warn_c']:.0f}°C)")

    load1 = (metrics.get("load") or [0.0])[0]
    cpus = max(1, int(metrics.get("cpu_count") or 1))
    load_norm = load1 / cpus
    if load_norm >= thresholds["load_alarm_factor"]:
        add("ALARM", "load", round(load_norm, 2), thresholds["load_alarm_factor"],
            f"Systemlast {load1:.1f} auf {cpus} CPUs (kritisch)")
    elif load_norm >= thresholds["load_warn_factor"]:
        add("WARN", "load", round(load_norm, 2), thresholds["load_warn_factor"],
            f"Systemlast {load1:.1f} auf {cpus} CPUs (hoch)")

    mem_pct = metrics.get("mem_available_pct")
    if isinstance(mem_pct, (int, float)):
        if mem_pct <= thresholds["mem_avail_alarm_pct"]:
            add("ALARM", "mem_available_pct", mem_pct, thresholds["mem_avail_alarm_pct"],
                f"RAM fast erschöpft: nur {mem_pct:.1f}% verfügbar")
        elif mem_pct <= thresholds["mem_avail_warn_pct"]:
            add("WARN", "mem_available_pct", mem_pct, thresholds["mem_avail_warn_pct"],
                f"RAM knapp: nur {mem_pct:.1f}% verfügbar")

    hdd_pct = (metrics.get("disk") or {}).get("used_pct")
    if isinstance(hdd_pct, (int, float)):
        if hdd_pct >= thresholds["hdd_used_alarm_pct"]:
            add("ALARM", "disk_used_pct", hdd_pct, thresholds["hdd_used_alarm_pct"],
                f"HDD belegt {hdd_pct:.0f}% (Alarm ab {thresholds['hdd_used_alarm_pct']:.0f}%)")
        elif hdd_pct >= thresholds["hdd_used_warn_pct"]:
            add("WARN", "disk_used_pct", hdd_pct, thresholds["hdd_used_warn_pct"],
                f"HDD belegt {hdd_pct:.0f}% (Warnung ab {thresholds['hdd_used_warn_pct']:.0f}%)")

    seismic = metrics.get("seismic") or {}
    max_mag = seismic.get("max_magnitude")
    if seismic.get("available") and isinstance(max_mag, (int, float)) and max_mag >= thresholds["seismic_warn_mag"]:
        add("WARN", "seismic_max_magnitude", max_mag, thresholds["seismic_warn_mag"],
            f"Starkes Erdbeben M{max_mag:.1f} in 24h (USGS)")

    return alarms


def _status_from_alarms(alarms: list[dict]) -> str:
    levels = {a.get("level") for a in alarms}
    if "ALARM" in levels:
        return "ALARM"
    if "WARN" in levels:
        return "WARN"
    return "OK"


def collect_telemetry(previous: dict | None = None) -> dict:
    temps = _read_temps()
    cpu_temps = [t["celsius"] for t in temps if any(k in (t["source"] + " " + t["label"]).lower() for k in ("coretemp", "k10temp", "cpu", "package", "core"))]
    cpu_temp = max(cpu_temps) if cpu_temps else (max((t["celsius"] for t in temps), default=None))
    load = _read_loadavg()
    mem = _read_meminfo()
    disk = _read_disk()
    seismic = _read_seismic((previous or {}).get("metrics", {}).get("seismic"))
    metrics = {
        "cpu_count": os.cpu_count() or 1,
        "load": load,
        "load_per_cpu": round(load[0] / max(1, os.cpu_count() or 1), 2),
        "cpu_temp_c": cpu_temp,
        "temps": temps,
        "fans": _read_fans(),
        **mem,
        "disk": disk,
        "seismic": seismic,
    }
    alarms = evaluate_alarms(metrics, THRESHOLDS)
    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": _status_from_alarms(alarms),
        "metrics": metrics,
        "thresholds": THRESHOLDS,
        "alarms": alarms,
    }


def _summary_line(data: dict) -> str:
    m = data.get("metrics", {})
    load = (m.get("load") or [0.0])[0]
    cpu_t = m.get("cpu_temp_c")
    disk = (m.get("disk") or {}).get("used_pct")
    seismic = m.get("seismic") or {}
    seis_txt = "n/a"
    if seismic.get("available"):
        max_mag = seismic.get("max_magnitude")
        seis_txt = f"{seismic.get('count', 0)} Beben" + (f" max M{max_mag:.1f}" if isinstance(max_mag, (int, float)) else "")
    parts = [
        f"Status={data.get('status')}",
        f"Load={load:.1f}/{m.get('cpu_count')}",
        f"CPU={'%.0f°C' % cpu_t if isinstance(cpu_t, (int, float)) else 'n/a'}",
        f"RAM frei={m.get('mem_available_pct')}%",
        f"HDD={disk}%" if disk is not None else "HDD=n/a",
        f"USGS={seis_txt}",
    ]
    return "[AION SENSORS] " + " | ".join(parts)


def run_once(verbose: bool = False) -> dict:
    previous = {}
    try:
        with open(OUT_FILE, "r", encoding="utf-8") as f:
            previous = json.load(f)
    except Exception:
        previous = {}
    data = collect_telemetry(previous)
    tmp = f"{OUT_FILE}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OUT_FILE)

    prev_sig = (previous.get("status"), [(a.get("metric"), a.get("level")) for a in previous.get("alarms", [])])
    new_sig = (data.get("status"), [(a.get("metric"), a.get("level")) for a in data.get("alarms", [])])
    if verbose or prev_sig != new_sig:
        print(_summary_line(data))
        for alarm in data.get("alarms", []):
            print(f"  [{alarm['level']}] {alarm['message']}")
    return data


def main() -> int:
    verbose = "--verbose" in sys.argv or "--print" in sys.argv
    if "--once" in sys.argv or not sys.stdout.isatty():
        run_once(verbose=verbose)
        return 0
    try:
        while True:
            data = run_once(verbose=True)
            print()
            time.sleep(20)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""
core.py - UI-independent RAID Lab logic
=======================================
Everything the web UI (server.py) needs: scanning a folder, RAID metrics,
the simulation itself, and building the virtual disks. It reuses the
existing modules in Modules/ unchanged. (run.py keeps its own copy of this
logic for the legacy Gradio UI.)
"""

import json
import math
import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                       # headless: safe inside server threads
from matplotlib.figure import Figure
import pandas as pd
from PIL import Image

APP_DIR = Path(__file__).parent.resolve()
REPORTS_DIR = APP_DIR / "reports"
REPORTS_DIR.mkdir(exist_ok=True)
DEMO_DIR = APP_DIR / "sample_media"         # bundled demo files
sys.path.insert(0, str(APP_DIR / "Modules"))

from Data_Analysis import append_run, save_report_csv, summary_statistics
from Raid_Calculation import (
    usable_capacity_percent, redundancy_percent, space_efficiency,
    calculate_capacity_breakdown_dict, get_write_penalty,
    calculate_disk_load_iops, fault_tolerance_level,
)
from Raid_Simulation import simulate_raid_read, simulate_raid_write, calculate_raid_iops
from Disk_Performance import (
    calculate_service_time, calculate_iops, calculate_total_disks_required,
)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
SUPPORTED_EXT = IMAGE_EXT | VIDEO_EXT
RAID_LEVELS = ["RAID 0", "RAID 1", "RAID 5"]
MIN_DISKS = {"RAID 0": 2, "RAID 1": 2, "RAID 5": 3}

# Typical 15K RPM enterprise drive (values from the course slides, sec-2-1.pdf)
DISK_SPECS = {"seek_time_ms": 5.0, "rpm": 15000, "transfer_rate_mbps": 40,
              "capacity_gb": 100, "io_size_kb": 4}

last_scan = {"folder": None, "files": [], "total_bytes": 0}
_lock = threading.Lock()


class UserError(ValueError):
    """A problem the user can fix (bad path, wrong disk count...)."""


# ----------------------------------------------------------------------------
# Scan
# ----------------------------------------------------------------------------

def scan_folder(folder_path):
    folder = os.path.normpath((folder_path or "").strip().strip('"').strip("'"))
    folder = os.path.expanduser(folder)
    if not folder_path or not os.path.isdir(folder):
        raise UserError("That folder doesn't exist. Check the path and try again.")

    files = [os.path.join(r, f) for r, _, names in os.walk(folder) for f in names
             if os.path.splitext(f)[1].lower() in SUPPORTED_EXT]
    if not files:
        raise UserError("No supported media files found in that folder.")

    rows, total, counts = [], 0, {}
    for p in sorted(files):
        size = os.path.getsize(p)
        total += size
        ext = os.path.splitext(p)[1].lower()
        counts[ext] = counts.get(ext, 0) + 1
        res = "-"
        if ext in IMAGE_EXT:
            try:
                with Image.open(p) as im:
                    res = f"{im.width}x{im.height}"
            except Exception:
                pass
        rows.append({"name": os.path.basename(p), "ext": ext, "size_kb": round(size / 1024, 1),
                     "resolution": res, "kind": "image" if ext in IMAGE_EXT else "video"})

    with _lock:
        last_scan.update({"folder": folder, "files": sorted(files), "total_bytes": total})

    return {
        "folder": folder,
        "files": len(files),
        "images": sum(1 for r in rows if r["kind"] == "image"),
        "videos": sum(1 for r in rows if r["kind"] == "video"),
        "total_mb": round(total / 1024**2, 2),
        "types": [{"ext": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])],
        "rows": rows[:200],
        "truncated": len(rows) > 200,
    }


# ----------------------------------------------------------------------------
# Quick metrics (no simulation)
# ----------------------------------------------------------------------------

def validate_config(num_disks, raid_level):
    if raid_level not in RAID_LEVELS:
        raise UserError(f"Unknown RAID level: {raid_level}")
    need = MIN_DISKS[raid_level]
    if not 2 <= int(num_disks) <= 12:
        raise UserError("Choose between 2 and 12 disks.")
    if int(num_disks) < need:
        raise UserError(f"{raid_level} needs at least {need} disks (you selected {int(num_disks)}).")


def quick_metrics(num_disks, raid_level):
    validate_config(num_disks, raid_level)
    n = int(num_disks)
    return {
        "raid_level": raid_level, "disks": n,
        "usable_pct": round(usable_capacity_percent(n, raid_level), 1),
        "efficiency_pct": round(space_efficiency(n, raid_level) * 100, 1),
        "redundancy_pct": round(redundancy_percent(n, raid_level), 1),
        "write_penalty": get_write_penalty(raid_level),
        "fault_tolerance": fault_tolerance_level(raid_level, n),
        "breakdown": calculate_capacity_breakdown_dict(n, raid_level),
    }


# ----------------------------------------------------------------------------
# Simulation
# ----------------------------------------------------------------------------

def _disk_metrics(total_gb, app_iops):
    ts = calculate_service_time(DISK_SPECS["seek_time_ms"], DISK_SPECS["rpm"],
                                DISK_SPECS["io_size_kb"], DISK_SPECS["transfer_rate_mbps"])
    iops = calculate_iops(ts, utilization=0.7)
    req = calculate_total_disks_required(total_gb, DISK_SPECS["capacity_gb"], app_iops, iops)
    return ts, iops, req


def _array_iops(num_disks, raid_level, iops_per_disk, read_pct=70, write_pct=30):
    if raid_level == "RAID 0":
        cap = iops_per_disk * num_disks
    elif raid_level == "RAID 1":
        cap = iops_per_disk * num_disks * 0.6
    else:
        cap = iops_per_disk * (num_disks - 1) * 0.7
    load = calculate_disk_load_iops(cap, read_pct, write_pct, raid_level)
    return int(cap), int(load)


def _plan_and_build(raid, num, files, ts, max_workers=4):
    """Decide which disk(s) get each file, copy them in parallel, zip the result."""
    base = REPORTS_DIR / f"virtual_disks_{ts}" / raid.replace(" ", "_")
    disks = {i: base / f"disk_{i}" for i in range(num)}
    for d in disks.values():
        d.mkdir(parents=True, exist_ok=True)

    loads = {i: 0 for i in range(num)}
    layout = {i: {"disk": i, "files": 0, "bytes": 0, "parity": 0, "items": []} for i in range(num)}
    plan, used = [], set()

    for idx, f in enumerate(files):
        size = os.path.getsize(f)
        if raid == "RAID 1":
            targets = list(disks)
        else:   # RAID 0 / 5: least-loaded disk (RAID 5 skips this file's parity disk)
            cands = [d for d in range(num) if raid != "RAID 5" or d != idx % num]
            targets = [min(cands, key=lambda x: loads[x])]
        for t in targets:
            loads[t] += size
        name = os.path.basename(f)
        if name in used:                       # same name in two subfolders
            name = f"{Path(f).stem}_{idx}{Path(f).suffix}"
        used.add(name)
        plan.append({"src": f, "name": name, "targets": targets, "idx": idx})

        for t in targets:
            L = layout[t]
            L["files"] += 1
            L["bytes"] += size
            if len(L["items"]) < 8:
                L["items"].append({"name": name, "parity": False})
        if raid == "RAID 5":
            L = layout[idx % num]
            L["parity"] += 1
            if len(L["items"]) < 8:
                L["items"].append({"name": f"{Path(name).stem}_PARITY", "parity": True})

    def copy_one(item):
        try:
            for t in item["targets"]:
                shutil.copy2(item["src"], disks[t] / item["name"])
            if raid == "RAID 5":
                pd_ = item["idx"] % num
                (disks[pd_] / f"{Path(item['name']).stem}_PARITY.txt").write_text(
                    f"Parity for {item['name']}\nData on disk {item['targets'][0]}")
        except Exception as e:
            print(f"Warning: could not copy {item['src']}: {e}")

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        list(ex.map(copy_one, plan))

    zip_path = shutil.make_archive(str(base.parent / base.name), "zip", base)
    return zip_path, [layout[i] for i in range(num)], max_workers


def _save_charts(files, raid_level, num_disks, breakdown, r_ms, w_ms):
    palette = {"usable": "#c72454", "parity": "#8b1739", "mirror": "#e9c7cf"}
    sl = [(k, v) for k, v in breakdown.items() if v > 0]
    f1 = Figure(figsize=(5, 5))
    f1.subplots().pie([v for _, v in sl], labels=[k.title() for k, _ in sl],
                      colors=[palette[k] for k, _ in sl], autopct="%1.1f%%", startangle=90,
                      wedgeprops={"edgecolor": "white", "linewidth": 2})
    f1.axes[0].set_title(f"Capacity - {raid_level}, {num_disks} disks")
    f1.savefig(files["pie"])
    f2 = Figure(figsize=(6, 4))
    ax = f2.subplots()
    bars = ax.bar(["Read", "Write", "Total"], [r_ms, w_ms, r_ms + w_ms],
                  color=["#c72454", "#8b1739", "#221417"])
    ax.bar_label(bars, fmt="%.0f ms")
    ax.set_ylabel("Time (ms) for 500 MB")
    ax.set_title(f"Simulated performance - {raid_level}")
    ax.spines[["top", "right"]].set_visible(False)
    f2.tight_layout()
    f2.savefig(files["bar"])


def _fmt_mb(b):
    return f"{b / 1024**2:.1f} MB"


def simulate(num_disks, raid_level, build=True):
    """Run the full simulation. build=False skips file copying/reports (used by compare)."""
    validate_config(num_disks, raid_level)
    with _lock:
        files, total_bytes, folder = list(last_scan["files"]), last_scan["total_bytes"], last_scan["folder"]
    if not files:
        raise UserError("Scan a folder first (step 1).")
    n = int(num_disks)

    total_gb = total_bytes / 1024**3
    app_iops = max(100, len(files) * 0.1)
    ts_ms, iops_disk, req = _disk_metrics(total_gb, app_iops)
    arr_iops, disk_load = _array_iops(n, raid_level, iops_disk)
    r_ms = simulate_raid_read(raid_level, n)
    w_ms = simulate_raid_write(raid_level, n)
    rw_iops = calculate_raid_iops(raid_level, n)
    qm = quick_metrics(n, raid_level)
    bottleneck = "Capacity" if req["disks_for_capacity"] > req["disks_for_performance"] else "Performance"

    result = {
        **qm,
        "files": len(files), "total_mb": round(total_bytes / 1024**2, 2),
        "read_ms": round(r_ms, 1), "write_ms": round(w_ms, 1), "total_ms": round(r_ms + w_ms, 1),
        "read_iops": rw_iops["read_iops"], "write_iops": rw_iops["write_iops"],
        "service_time_ms": round(ts_ms, 2), "iops_per_disk": int(iops_disk),
        "array_iops": arr_iops, "disk_load_iops": disk_load,
        "dc": req["disks_for_capacity"], "dp": req["disks_for_performance"],
        "disks_required": req["total_disks_required"], "bottleneck": bottleneck,
        "app_iops": round(app_iops, 1),
    }
    if not build:
        return result

    run_data = {
        "raid_level": raid_level, "disk_count": n, "total_files": len(files),
        "total_size_gb": total_gb, "read_time_ms": r_ms, "write_time_ms": w_ms,
        "total_time_ms": r_ms + w_ms, "read_iops": rw_iops["read_iops"],
        "write_iops": rw_iops["write_iops"], "service_time_ms": ts_ms,
        "iops_per_disk": int(iops_disk), "disks_for_capacity_Dc": req["disks_for_capacity"],
        "disks_for_performance_Dp": req["disks_for_performance"],
        "total_disks_required": req["total_disks_required"], "bottleneck": bottleneck,
        "array_iops_capacity": arr_iops, "disk_load_iops": disk_load,
        "write_penalty": qm["write_penalty"], "usable_%": qm["usable_pct"],
        "efficiency_%": qm["efficiency_pct"],
    }
    df = append_run(None, run_data)
    stats_df = summary_statistics(df)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = {"report": REPORTS_DIR / f"report_{ts}.csv", "stats": REPORTS_DIR / f"summary_{ts}.csv",
           "pie": REPORTS_DIR / f"pie_{ts}.png", "bar": REPORTS_DIR / f"bar_{ts}.png"}
    save_report_csv(df, out["report"].name)
    save_report_csv(stats_df, out["stats"].name)
    _save_charts(out, raid_level, n, qm["breakdown"], r_ms, w_ms)
    zip_path, layout, workers = _plan_and_build(raid_level, n, files, ts)

    downloads = [{"label": lbl, "path": str(Path(p).relative_to(REPORTS_DIR))}
                 for lbl, p in [("Run data (CSV)", out["report"]), ("Statistics (CSV)", out["stats"]),
                                ("Capacity chart (PNG)", out["pie"]), ("Performance chart (PNG)", out["bar"]),
                                ("Virtual disks (ZIP)", zip_path)]]

    result.update({
        "layout": layout, "workers": workers, "downloads": downloads, "timestamp": ts,
        "run_table": [{"metric": k, "value": (round(v, 3) if isinstance(v, float) else v)}
                      for k, v in run_data.items()],
        "stats_table": json.loads(stats_df.to_json(orient="records")),
        "steps": _explain(result, folder, workers, layout, zip_path),
    })
    return result


def compare(num_disks):
    """Quick side-by-side of all RAID levels for the same disk count (no file copying)."""
    rows = []
    for lvl in RAID_LEVELS:
        try:
            r = simulate(num_disks, lvl, build=False)
            rows.append({k: r[k] for k in ("raid_level", "usable_pct", "redundancy_pct", "fault_tolerance",
                                           "write_penalty", "read_ms", "write_ms", "array_iops")})
        except UserError as e:
            rows.append({"raid_level": lvl, "error": str(e)})
    return rows


def _explain(r, folder, workers, layout, zip_path):
    """Plain-English walkthrough of what the run actually did, with the real numbers."""
    lvl, n = r["raid_level"], r["disks"]
    how = {
        "RAID 0": "RAID 0 stripes: each file goes to whichever disk is least full. Fast, but there is no copy of anything.",
        "RAID 1": "RAID 1 mirrors: every file is copied to every disk, so any single disk holds the full data set.",
        "RAID 5": "RAID 5 stripes with parity: each file goes to one disk, and a parity marker for it is written to a different disk, so one failed disk can be rebuilt.",
    }[lvl]
    heaviest = max(layout, key=lambda d: d["bytes"])
    return [
        {"title": "Scanned your media",
         "text": f"Found {r['files']} files totalling {r['total_mb']} MB in {folder}. Total size drives the capacity maths below."},
        {"title": "Modelled one disk",
         "text": f"A 15K RPM drive (5 ms seek, 40 MB/s) takes Ts = seek + rotational latency + transfer = {r['service_time_ms']} ms per 4 KB I/O. "
                 f"At the recommended 70% utilisation that is about {r['iops_per_disk']} IOPS per disk."},
        {"title": "Worked out how many disks you need",
         "text": f"By capacity: {r['total_mb']} MB on 100 GB disks needs Dc = {r['dc']}. By performance: an assumed workload of {r['app_iops']} IOPS "
                 f"needs Dp = {r['dp']}. You need max(Dc, Dp) = {r['disks_required']} disks, so the bottleneck is {r['bottleneck'].lower()}."},
        {"title": f"Applied {lvl} with {n} disks",
         "text": f"Usable capacity is {r['usable_pct']}% and redundancy {r['redundancy_pct']}%. It survives {r['fault_tolerance']} disk failure(s). "
                 f"Every small write costs {r['write_penalty']} disk I/Os (the write penalty), so the array handles about {r['array_iops']} IOPS."},
        {"title": "Simulated reading and writing 500 MB",
         "text": f"Read takes {r['read_ms']} ms and write takes {r['write_ms']} ms. These come from per-disk speeds scaled by how many disks work in parallel and the RAID overhead; they are modelled, not measured."},
        {"title": "Laid the files out on virtual disks",
         "text": f"{how} {workers} threads copied the files into {n} disk folders. Disk {heaviest['disk']} ended up fullest with {heaviest['files']} files ({_fmt_mb(heaviest['bytes'])})."},
        {"title": "Saved the results",
         "text": f"Wrote two CSV reports, two charts and a ZIP of the virtual disks ({os.path.basename(zip_path)}) to the reports/ folder. Download them below."},
    ]

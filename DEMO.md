# Demo Guide: RAID Lab

> The UI is now a FastAPI + plain HTML/CSS/JS single page (`server.py`, `core.py`, `web/`) at **http://127.0.0.1:8000**. In the page, click **Use demo files** to load `sample_media` in one click, and use **Compare all levels** for a side-by-side table. The **What just happened** panel narrates each step of a run. The old Gradio UI still works with `.venv/bin/python run.py`. Where this guide mentions tabs ①②③, read them as sections 1·Load, 2·Configure, 3·Results.

## Before you start
```bash
cd /Users/pratyush/Documents/ism-el/repo && ./start.sh      # opens http://127.0.0.1:8000
```
**Input folder to use:** `/Users/pratyush/Documents/ism-el/repo/sample_media`
(14 files, ~18 MB: 9 images in `photos/holiday` and `photos/portraits`, 5 real videos in `videos/`.
Two files are both named `IMG_001.jpg`, on purpose, to show duplicate-name handling.)
You can also use any folder of your own photos/videos.

## What the project does (30-second pitch)
It simulates how multimedia files are stored on a RAID array. You point it at a folder of images and videos, pick a RAID level and a disk count, and it reports capacity, redundancy, IOPS and read/write times. It also builds a virtual set of disk folders showing where each file would physically live.

## Features to show

| Feature | Where | Say this |
|---|---|---|
| Media scan | Tab ① | Recursively finds jpg/png/bmp/gif/mp4/mov/mkv/avi/webm, reads image resolution, totals size |
| RAID 0 / 1 / 5 | Tab ② | Striping / mirroring / striping + parity |
| Instant capacity math | Tab ② | Usable %, efficiency, redundancy, write penalty |
| Disk-performance formulas | Tab ③ | Service time, IOPS per disk at 70% utilisation, disks needed for capacity (Dc) vs performance (Dp) |
| Charts | Tab ③ | Capacity pie + read/write/total time bars |
| Reports | Tab ③ downloads | Run CSV, stats CSV, both chart PNGs, virtual-disk ZIP |
| Virtual disks | `reports/virtual_disks_*/` | Real folders per disk; RAID 5 includes `_PARITY.txt` markers |
| Multi-threaded copying | Console log | 4 worker threads copy files into the virtual disks |

## Demo script (about 5 minutes)

**1. Load (Tab ①).** Paste the `sample_media` path, click **Scan folder**.
Expect: 14 files, 17.99 MB, the extension breakdown, and a table with image resolutions (videos show N/A).

**2. Configure (Tab ②).** Set 4 disks and click **Calculate metrics** for each level:
- RAID 0: usable 100%, no redundancy, write penalty 1x
- RAID 1: usable 25% (this is a 4-way mirror), penalty 2x
- RAID 5: usable 75%, redundancy 25%, penalty 4x

Point out the trade-off: more speed and capacity versus more safety.

**3. Simulate (Tab ③).** Click **Run simulation** for each level and compare. Numbers for 4 disks on this folder:

| Level | Usable | Read | Write | Write penalty | Array IOPS |
|---|---|---|---|---|---|
| RAID 0 | 100% | ~833 ms | ~1042 ms | 1x | 394 |
| RAID 1 | 25% | ~1042 ms | ~8333 ms | 2x | 236 |
| RAID 5 | 75% | ~1235 ms | ~1389 ms | 4x | 207 |

Takeaways:
- RAID 0 is fastest but has no protection.
- RAID 1 writes are slowest, because every write goes to every disk.
- RAID 5 is the balance: it survives one disk failure and keeps 75% of the space.
- The Disk Requirements block shows whether capacity or performance is the bottleneck. Here it is performance (2 disks needed), because 18 MB is tiny.

**4. Show the outputs.** Download from the file box, or open `reports/` in Finder:
- `report_*.csv` and `summary_*.csv`
- `pie_*.png` and `bar_*.png`
- `virtual_disks_*/RAID_5/disk_0..3/` shows files spread across disks, with `*_PARITY.txt` files. In RAID 1, every disk has every file.

**5. Edge cases (shows robustness).**
- Slider at 2 disks + RAID 5, then Run: a clear "needs at least 3 disks" message instead of a crash.
- Click Run before scanning: "Scan a folder first".
- Bad path in Tab ①: "Invalid folder".
- `IMG_001.jpg` appears twice in the virtual disks as `IMG_001.jpg` and `IMG_001_<n>.jpg`, so nothing is overwritten.

## Likely questions
- **"Are the times real?"** No. They are simulated for a fixed 500 MB workload using disk specs (15K RPM, 5 ms seek, 40 MB/s) and RAID speed and penalty models. The files are really copied into the virtual disks, but the timing is modelled, not measured.
- **"Why is RAID 1 only 25% with 4 disks?"** It is an n-way mirror, so every disk holds a full copy. A 2-disk mirror gives the classic 50%.
- **"Where do the formulas come from?"** `FORMULAS.md` and the PDFs in `docs/` (Ts = seek + rotational latency + transfer; IOPS = 0.7 × 1/Ts; Dc, Dp = ceil of capacity or IOPS ÷ per-disk value; total = max(Dc, Dp)).
- **"Which module does what?"** `Raid_Calculation` handles capacity and penalties. `Raid_Simulation` handles timing and IOPS. `Disk_Performance` has the disk formulas. `Data_Analysis` handles DataFrames, stats and CSV. `run.py` is the Gradio UI and the virtual-disk builder.

## Stop / reset
```bash
pkill -f "repo/.venv/bin/python server.py"
```
Generated output lives in `reports/` and is safe to delete between demos.

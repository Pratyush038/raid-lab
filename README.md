# RAID Lab

A RAID storage simulator for multimedia files. Point it at a folder of images and videos, pick a RAID level and a number of disks, and it reports capacity, redundancy, IOPS and read/write times. It also builds a set of virtual disk folders showing where each file would be stored.

## Features

- RAID 0, RAID 1 and RAID 5
- Scans a folder (including sub-folders) for images (jpg, jpeg, png, bmp, gif) and videos (mp4, mov, mkv, avi, webm)
- Usable capacity, efficiency, redundancy, fault tolerance and write penalty
- Disk performance maths: service time, IOPS per disk, and disks needed for capacity vs performance
- Simulated read/write time and array IOPS
- Virtual disks: files are copied into per-disk folders (with parity markers for RAID 5) and zipped
- Charts, CSV reports and a step-by-step explanation of each run
- Side-by-side comparison of all RAID levels

## Getting started

Requires Python 3.10+.

```bash
git clone https://github.com/Pratyush038/raid-lab.git
cd raid-lab
./start.sh
```

`start.sh` creates a `.venv`, installs `requirements.txt` and starts the web UI at http://127.0.0.1:8000.

To set it up by hand instead:

```bash
pip install -r requirements.txt
python server.py
```

The original Gradio interface is still available with `python run.py`.

## Usage

1. **Load:** enter a folder path and click Scan, or click "Use demo files" to load the bundled `sample_media` folder.
2. **Configure:** choose the number of disks (2 to 12) and a RAID level. The metrics update as you change them. RAID 5 needs at least 3 disks.
3. **Run:** click Run simulation for the full results, or Compare all levels for a quick table. Results include the disk layout, charts, the explanation of what happened, and downloads.

`DEMO.md` has a full walkthrough with the expected numbers for the demo files.

## RAID levels

| Level | Usable capacity | Fault tolerance | Write penalty |
|---|---|---|---|
| RAID 0 (striping) | 100% | none | 1 |
| RAID 1 (mirroring) | 1/n of raw capacity (50% with 2 disks) | n-1 disks | 2 |
| RAID 5 (striping + parity) | (n-1)/n | 1 disk | 4 |

RAID 1 is modelled as an n-way mirror, so every disk holds a full copy.

## Output

Each simulation writes to `reports/`:

- `report_<timestamp>.csv`: data for the run
- `summary_<timestamp>.csv`: summary statistics
- `pie_<timestamp>.png` and `bar_<timestamp>.png`: capacity and performance charts
- `virtual_disks_<timestamp>/`: the virtual disk folders and a ZIP of them

Read and write times are simulated for a fixed 500 MB workload using disk and RAID models. The files really are copied into the virtual disks, but the timings are calculated, not measured on hardware.

## Project structure

```
server.py            FastAPI server (web UI entry point)
core.py              Scan, metrics, simulation and virtual disk logic
web/                 Frontend: index.html, style.css, app.js
run.py               Original Gradio UI
Modules/
  Data_Analysis.py     DataFrames, summary statistics, CSV export
  Disk_Performance.py  Service time, IOPS, disk requirement formulas
  Raid_Calculation.py  Capacity, redundancy, write penalty, parity
  Raid_Simulation.py   Read/write time and IOPS simulation
sample_media/        Demo images and videos
docs/                Project documentation (PDF)
FORMULAS.md          Formulas used
```

Idea for this project taken from [sefffo/Information-Storage-Project](https://github.com/sefffo/Information-Storage-Project).

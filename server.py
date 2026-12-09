"""
server.py - RAID Lab web server
===============================
Small FastAPI app: a JSON API on top of core.py plus the static frontend in web/.
Run with:  python server.py   (opens http://127.0.0.1:8000)
"""
import json
import os
import threading
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import core

WEB_DIR = Path(__file__).parent / "web"
app = FastAPI(title="RAID Lab")


class ScanReq(BaseModel):
    path: str


class SimReq(BaseModel):
    disks: int
    raid: str


def ok(data):
    # numpy / NaN safe JSON
    return JSONResponse(json.loads(json.dumps(data, default=lambda o: o.item() if hasattr(o, "item") else str(o))))


def guard(fn, *a):
    try:
        return ok(fn(*a))
    except core.UserError as e:
        raise HTTPException(400, str(e))


@app.get("/api/demo")
def demo():
    return {"path": str(core.DEMO_DIR), "exists": core.DEMO_DIR.is_dir()}


@app.post("/api/scan")
def scan(req: ScanReq):
    return guard(core.scan_folder, req.path)


@app.get("/api/calc")
def calc(disks: int, raid: str):
    return guard(core.quick_metrics, disks, raid)


@app.post("/api/simulate")
def simulate(req: SimReq):
    return guard(core.simulate, req.disks, req.raid)


@app.post("/api/compare")
def compare(req: SimReq):
    return guard(core.compare, req.disks)


@app.get("/api/download")
def download(path: str = Query(...)):
    target = (core.REPORTS_DIR / path).resolve()
    if core.REPORTS_DIR.resolve() not in target.parents or not target.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(target, filename=target.name)


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

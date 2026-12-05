"""Rakit alat pelabelan perlintasan (satu berkas HTML) dari doors.json; prediksi sistem tertanam TETAPI disembunyikan."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from src.door_config import load_doors

TEMPLATE = Path(__file__).resolve().parents[1] / "tools" / "crossing_labeler" / "crossing_labeler_template.html"


def build_config(doors_path: str | Path, fps: float, events_csv: str | Path | None, pts_csv: str | Path | None = None) -> dict:
    cfg = load_doors(doors_path)
    # urutan WAJIB menurut door_id: tombol keyboard 1-4 = D1-D4 (jangan diurutkan menurut status aktif)
    doors = [{"id": d.door_id, "active": bool(d.enabled and d.validated), "line": d.threshold_line if d.enabled and d.validated else None,
              "corridor": d.corridor_zone if d.enabled and d.validated else None, "inside": d.inside_zone}
             for d in sorted(cfg.doors, key=lambda x: x.door_id)]
    pred = []
    if events_csv and Path(events_csv).is_file():
        with open(events_csv, newline="", encoding="utf-8") as f:
            pred = [{"t": float(r["timestamp_video_sec"]), "door": r["door_id"], "dir": r["direction"]} for r in csv.DictReader(f)]
    pts = None
    if pts_csv and Path(pts_csv).is_file():
        with open(pts_csv, newline="", encoding="utf-8") as f:
            pts = [round(float(r["pts_sec"]), 3) for r in csv.DictReader(f)]
    return {"fps": fps, "w": cfg.frame_width, "h": cfg.frame_height, "doors": doors, "pred": pred, "showPred": False, "pts": pts}


def build_labeler(doors_path: str | Path, fps: float, events_csv: str | Path | None, out_path: str | Path, pts_csv: str | Path | None = None) -> Path:
    html = TEMPLATE.read_text(encoding="utf-8")
    if "/*CONFIG_JSON*/null" not in html:
        raise ValueError("template tidak memuat penanda /*CONFIG_JSON*/null")
    html = html.replace("/*CONFIG_JSON*/null", json.dumps(build_config(doors_path, fps, events_csv, pts_csv), separators=(",", ":"), ensure_ascii=False))
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(html, encoding="utf-8")
    return p

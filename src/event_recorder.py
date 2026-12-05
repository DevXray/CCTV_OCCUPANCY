"""Klip kejadian untuk pemeriksaan manual (bukan proses utama): potong video sekitar tiap event dengan overlay.

Satu kali baca video; tiap event -> satu klip H.264 (ffmpeg, yuv420p) berisi zona pintu aktif, kotak track (ID lokal, hanya untuk tinjauan
internal), garis ambang, dan label event. Dipakai untuk memverifikasi IN/OUT/UNCERTAIN dan melabeli ground truth.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from src.door_config import DoorsConfig

COL = {"IN": (80, 200, 80), "OUT": (60, 60, 230), "UNCERTAIN": (0, 200, 255), "NO_CROSSING": (200, 200, 200)}


def _fmt(sec: float) -> str:
    return f"{int(sec // 60):02d}:{sec % 60:04.1f}"


def record_event_clips(video: str | Path, rows: list[dict], events: list[dict], doors: DoorsConfig, pts: list[float] | None, out_dir: str | Path,
                       pre_sec: float = 3.0, post_sec: float = 3.0, fps: float = 12.056) -> list[Path]:
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise FileNotFoundError(f"video tidak dapat dibuka: {video}")
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    pre, post = int(round(pre_sec * fps)), int(round(post_sec * fps))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    by_frame: dict[int, list[dict]] = {}
    for r in rows:
        by_frame.setdefault(r["frame_idx"], []).append(r)
    wins = []
    for e in sorted(events, key=lambda x: x["frame_idx"]):
        name = f"{e['door_id']}_{e['timestamp_video_sec']:07.1f}s_{e['direction']}_{e['event_id'][:6]}.mp4"
        wins.append({"e": e, "a": max(0, e["frame_idx"] - pre), "b": min(n - 1, e["frame_idx"] + post), "path": out_dir / name, "proc": None})
    procs: list[dict] = []
    active_doors = [d for d in doors.doors if d.enabled and d.validated and d.geometry_complete()]
    fi = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        for wdw in wins:
            if wdw["a"] <= fi <= wdw["b"]:
                if wdw["proc"] is None:
                    wdw["proc"] = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps}", "-i", "-",
                                                    "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-preset", "veryfast", str(wdw["path"])], stdin=subprocess.PIPE)
                e = wdw["e"]
                img = fr.copy()
                for d in active_doors:
                    sel = d.door_id == e["door_id"]
                    for z, c in ((d.corridor_zone, (255, 200, 0)), (d.inside_zone, (0, 215, 255))):
                        cv2.polylines(img, [np.round(np.asarray(z)).astype(np.int32)], True, c if sel else (120, 120, 120), 1, cv2.LINE_AA)
                    cv2.line(img, tuple(int(v) for v in d.threshold_line[0]), tuple(int(v) for v in d.threshold_line[1]), (0, 0, 255), 2)
                for r in by_frame.get(fi, []):
                    col = COL.get(e["direction"], (255, 255, 255)) if r["track_id"] == e["local_track_id"] else (200, 200, 200)
                    cv2.rectangle(img, (int(r["x1"]), int(r["y1"])), (int(r["x2"]), int(r["y2"])), col, 1)
                    cv2.circle(img, (int((r["x1"] + r["x2"]) / 2), int(r["y2"])), 3, col, -1)
                    cv2.putText(img, f"#{r['track_id']}", (int(r["x1"]), max(10, int(r["y1"]) - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, col, 1, cv2.LINE_AA)
                t = pts[fi] if pts else fi / fps
                at_event = abs(fi - e["frame_idx"]) <= 6
                lab = f"{e['door_id']} {e['direction']}" + (f" (dugaan {e['direction_hint']})" if e.get("direction_hint") else "") + (f" - {e['reason']}" if e["direction"] == "UNCERTAIN" else "")
                cv2.rectangle(img, (0, 0), (w, 22), (0, 0, 0), -1)
                cv2.putText(img, f"{lab}   t={_fmt(t)}  frame {fi}  {'<< EVENT' if at_event else ''}", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, COL[e["direction"]] if at_event else (255, 255, 255), 1, cv2.LINE_AA)
                wdw["proc"].stdin.write(img.tobytes())
            elif fi == wdw["b"] + 1 and wdw["proc"] is not None and wdw["proc"].poll() is None:
                wdw["proc"].stdin.close(); wdw["proc"].wait(); procs.append(wdw)
        fi += 1
    for wdw in wins:
        if wdw["proc"] is not None and wdw["proc"].stdin and not wdw["proc"].stdin.closed:
            wdw["proc"].stdin.close(); wdw["proc"].wait()
    cap.release()
    return [wd["path"] for wd in wins if wd["path"].is_file() and wd["path"].stat().st_size > 0]

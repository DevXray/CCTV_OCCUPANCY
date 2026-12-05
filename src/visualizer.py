"""Visualisasi: lintasan track + event di atas frame referensi (tanpa video) dan video beranotasi (bila video tersedia)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from src.door_config import DoorsConfig, render_preview

_COL = {"IN": (80, 200, 80), "OUT": (60, 60, 230), "UNCERTAIN": (0, 200, 255), "NO_CROSSING": (200, 200, 200)}


def _color(tid: int) -> tuple[int, int, int]:
    h = (tid * 47) % 180
    c = cv2.cvtColor(np.uint8([[[h, 200, 255]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return int(c[0]), int(c[1]), int(c[2])


def draw_tracks_on_frame(frame: np.ndarray, rows: list[dict], events: list[dict], doors: DoorsConfig, scale: float = 2.0) -> np.ndarray:
    img = render_preview(frame, doors, scale)
    by: dict[int, list[dict]] = {}
    for r in rows:
        by.setdefault(r["track_id"], []).append(r)
    for tid, rs in by.items():
        pts = np.array([[(r["x1"] + r["x2"]) / 2 * scale, r["y2"] * scale] for r in rs], np.int32)
        cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, _color(tid), 1, cv2.LINE_AA)
    fr2pt = {(r["track_id"], r["frame_idx"]): ((r["x1"] + r["x2"]) / 2, r["y2"]) for r in rows}
    for e in events:
        p = fr2pt.get((e["local_track_id"], e["frame_idx"]))
        if p is None:
            continue
        c = _COL[e["direction"]]
        x, y = int(p[0] * scale), int(p[1] * scale)
        cv2.circle(img, (x, y), 7, c, 2, cv2.LINE_AA)
        cv2.putText(img, f"{e['direction']} t{e['local_track_id']}", (x + 9, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, f"{e['direction']} t{e['local_track_id']}", (x + 9, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, c, 1, cv2.LINE_AA)
    return img


def render_annotated_video(video: str | Path, rows: list[dict], events: list[dict], doors: DoorsConfig, out: str | Path, fps: float | None = None,
                           max_frames: int | None = None) -> int:
    """Tulis video beranotasi (kotak track + ID lokal + event). Mengembalikan jumlah frame tertulis."""
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise FileNotFoundError(f"video tidak dapat dibuka: {video}")
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = fps or cap.get(cv2.CAP_PROP_FPS) or 12.0
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    by_frame: dict[int, list[dict]] = {}
    for r in rows:
        by_frame.setdefault(r["frame_idx"], []).append(r)
    ev_frames = sorted(events, key=lambda e: e["frame_idx"])
    shown: list[tuple[int, dict]] = []
    n = 0
    while True:
        ok, fr = cap.read()
        if not ok or (max_frames is not None and n >= max_frames):
            break
        for d in doors.doors:
            for z in (d.corridor_zone, d.inside_zone):
                if z:
                    cv2.polylines(fr, [np.round(np.asarray(z)).astype(np.int32)], True, (255, 200, 0) if d.enabled else (120, 120, 120), 1)
        for r in by_frame.get(n, []):
            c = _color(r["track_id"])
            cv2.rectangle(fr, (int(r["x1"]), int(r["y1"])), (int(r["x2"]), int(r["y2"])), c, 1)
            cv2.putText(fr, f"#{r['track_id']}", (int(r["x1"]), max(10, int(r["y1"]) - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, c, 1, cv2.LINE_AA)
        for e in ev_frames:
            if e["frame_idx"] == n:
                shown.append((n + int(2 * fps), e))
        shown = [(until, e) for until, e in shown if until >= n]
        for i, (_, e) in enumerate(shown[-3:]):
            cv2.putText(fr, f"{e['door_id']} {e['direction']}", (10, 30 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.55, _COL[e["direction"]], 2, cv2.LINE_AA)
        vw.write(fr)
        n += 1
    cap.release(); vw.release()
    return n

"""Deteksi perlintasan pintu dari track lokal dengan geometri tervalidasi.

Secara default hanya pintu enabled+validated+geometri lengkap yang diproses. Mode inferensi parsial hanya
berjalan bila ID pintu diberikan secara eksplisit, dan event-nya ditandai sebagai experimental inference.
Satu lintasan yang menyeberang ambang -> satu event. Event searah, pintu sama, track berbeda dalam cooldown ->
ditandai UNCERTAIN (kemungkinan track terpecah), bukan dibuang diam-diam.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from copy import deepcopy
from typing import Any

import numpy as np

from src.crossing_state_machine import DoorGeometry, Obs, RawEvent, run_machine
from src.door_config import DoorsConfig, point_in_polygon


def _anchor(r: dict, mode: str) -> tuple[float, float]:
    cx = (r["x1"] + r["x2"]) / 2
    return (cx, r["y2"]) if mode == "bottom_center" else (cx, (r["y1"] + r["y2"]) / 2)


def group_tracks(rows: list[dict]) -> dict[int, list[dict]]:
    g: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        g[int(r["track_id"])].append(r)
    for v in g.values():
        v.sort(key=lambda r: r["frame_idx"])
    return g


def make_event_id(source: str, door: str, track: int, direction: str, frame: int, tag: str) -> str:
    return hashlib.sha1(f"{source}|{tag}|{door}|{track}|{direction}|{frame}".encode()).hexdigest()[:16]


def _inference_geometry(door, corridor_depth: float) -> DoorGeometry:
    """Build temporary crossing geometry from the lowest edge of an inside-zone polygon."""
    if not door.inside_zone or len(door.inside_zone) < 3:
        raise ValueError(f"{door.door_id}: inside_zone diperlukan untuk inferensi eksperimen")
    polygon = np.asarray(door.inside_zone, dtype=float)
    edges = [(polygon[i], polygon[(i + 1) % len(polygon)]) for i in range(len(polygon))]
    a, b = max(edges, key=lambda edge: (float((edge[0][1] + edge[1][1]) / 2), float(np.linalg.norm(edge[1] - edge[0]))))
    delta = b - a
    length = float(np.linalg.norm(delta))
    if length < 5:
        raise ValueError(f"{door.door_id}: sisi bawah inside_zone terlalu pendek untuk inferensi")
    normal = np.array([-delta[1], delta[0]], dtype=float) / length
    midpoint = (a + b) / 2
    if np.dot(midpoint - polygon.mean(axis=0), normal) < 0:
        normal = -normal
    inferred = deepcopy(door)
    inferred.threshold_line = [a.tolist(), b.tolist()]
    inferred.corridor_zone = [a.tolist(), b.tolist(), (b + normal * corridor_depth).tolist(), (a + normal * corridor_depth).tolist()]
    inferred.enabled = True
    inferred.validated = True
    return DoorGeometry.build(inferred)


def detect_crossings(rows: list[dict], doors: DoorsConfig, cfg: dict, frame_h: int, source_video_id: str, tag: str,
                     pts: list[float] | None = None, experimental_infer_doors: tuple[str, ...] = ()) -> dict[str, Any]:
    """pts: waktu asli tiap frame (video VFR). Tanpa pts, waktu = frame_idx / fps (hanya perkiraan)."""
    t_of = (lambda fr: float(pts[fr])) if pts is not None else (lambda fr: fr / cfg["fps"])
    tracks = group_tracks(rows)
    geoms = [(DoorGeometry.build(d), False) for d in doors.doors if d.enabled and d.validated and d.geometry_complete()]
    for door_id in experimental_infer_doors:
        door = doors.door(door_id)
        if not any(g.door.door_id == door_id for g, _ in geoms):
            geoms.append((_inference_geometry(door, float(cfg["approach_px"])), True))
    machine_cfg = {**cfg, "infer_at_threshold_doors": list(set(cfg.get("infer_at_threshold_doors", ())) | set(experimental_infer_doors))}
    raw: list[RawEvent] = []
    for g, _ in geoms:
        for tid, rs in tracks.items():
            obs = []
            for r in rs:
                p = _anchor(r, cfg["anchor"])
                obs.append(Obs(r["frame_idx"], p, float(r["conf"]), r["y2"] >= frame_h - 2, g.classify(p, cfg)))
            raw += run_machine(g, tid, obs, machine_cfg)
    raw.sort(key=lambda e: (e.frame, e.door_id))
    # cooldown: searah + pintu sama + track berbeda
    last: dict[tuple[str, str], RawEvent] = {}
    events: list[dict] = []
    for e in raw:
        status = {"IN": "CONFIRMED", "OUT": "CONFIRMED", "UNCERTAIN": "UNCERTAIN", "NO_CROSSING": "NO_CROSSING"}[e.direction]
        direction, reason, hint = e.direction, e.reason, e.hint
        if e.door_id in experimental_infer_doors:
            reason = f"experimental_inference:{reason}"
        if e.direction in ("IN", "OUT"):
            prev = last.get((e.door_id, e.direction))
            if prev is not None and prev.track_id != e.track_id and t_of(e.frame) - t_of(prev.frame) <= cfg["cooldown_sec"]:
                direction, status, hint, reason = "UNCERTAIN", "UNCERTAIN", e.direction, "kemungkinan_duplikat_cooldown"
            else:
                last[(e.door_id, e.direction)] = e
        room = doors.door(e.door_id).room_id
        evidence = min(1.0, (e.n_before + e.n_after) / 8.0) * e.conf * (0.8 if e.clipped else 1.0)
        events.append({
            "event_id": make_event_id(source_video_id, e.door_id, e.track_id, direction, e.frame, tag),
            "source_video_id": source_video_id, "door_id": e.door_id, "room_id": room, "local_track_id": e.track_id,
            "direction": direction, "direction_hint": hint, "timestamp_video_sec": round(t_of(e.frame), 3),
            "frame_idx": e.frame, "confidence": round(float(evidence), 3), "event_status": status, "reason": reason,
            "review_status": "PENDING" if status == "UNCERTAIN" else ("NOT_REVIEWED" if status == "CONFIRMED" else "NA"),
            "n_before": e.n_before, "n_after": e.n_after, "anchor_clipped": int(e.clipped), "model_tag": tag})
    # ringkasan observasi untuk SEMUA pintu (informatif; pintu non-aktif tidak punya event)
    summary = []
    for d in doors.doors:
        touching = set()
        for tid, rs in tracks.items():
            for r in rs:
                p = _anchor(r, cfg["anchor"])
                if (d.inside_zone and point_in_polygon(p, d.inside_zone)) or (d.corridor_zone and point_in_polygon(p, d.corridor_zone)):
                    touching.add(tid); break
        summary.append({"door_id": d.door_id, "room_id": d.room_id, "visibility": d.visibility, "enabled": d.enabled,
                "validated": d.validated, "processed": d.enabled and d.validated and d.geometry_complete(),
                "experimental_inference": d.door_id in experimental_infer_doors,
                        "tracks_touching_zones": len(touching)})
    return {"events": events, "door_summary": summary, "n_tracks": len(tracks)}

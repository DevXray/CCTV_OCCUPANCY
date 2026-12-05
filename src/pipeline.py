"""PHASE 2-5 dari deteksi tersimpan: tracking -> perlintasan -> okupansi -> SQLite + berkas keluaran."""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import psutil
import yaml

from src.database import connect, save_run
from src.door_config import load_doors, scale_doors_to_frame, validate
from src.door_crossing import detect_crossings
from src.occupancy_manager import replay
from src.tracker import run_tracking
from src.video_loader import probe_video


def load_yaml(p: str | Path) -> dict:
    return yaml.safe_load(Path(p).read_text(encoding="utf-8"))


def _write_csv(path: Path, rows: list[dict], cols: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = cols or (list(rows[0].keys()) if rows else [])
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def run_model(tag: str, root: Path = Path("."), source_video_id: str | None = None,
              db_path: str = "database/occupancy.db", run_suffix: str = "", output_dir: str | Path | None = None,
              video_path: str | Path | None = None, doors_path: str | Path | None = None,
              scale_doors: bool = False, active_doors: tuple[str, ...] | None = None,
              infer_occluded_doors: tuple[str, ...] = ()) -> dict[str, Any]:
    out = Path(output_dir) if output_dir is not None else root / "outputs"
    info = probe_video(video_path) if video_path is not None else None
    source_video_id = source_video_id or (info.video_id if info else "set1")
    det_npz = out / "detections" / tag / "detections.npz"
    if not det_npz.is_file():
        raise FileNotFoundError(f"deteksi {tag} belum ada: {det_npz} (jalankan --stage detect)")
    z = np.load(det_npz, allow_pickle=True)
    stats = json.loads(str(z["stats"]))
    n_frames = int(stats["n_frames"])
    tcfg, ccfg, ocfg = (load_yaml(root / "configs" / f) for f in ("tracker.yaml", "crossing.yaml", "occupancy.yaml"))
    doors = load_doors(doors_path or root / "configs" / "doors.json")
    if info is not None:
        if (info.width, info.height) != (doors.frame_width, doors.frame_height):
            if not scale_doors:
                raise ValueError(f"ukuran video {info.width}x{info.height} berbeda dari geometri pintu "
                                 f"{doors.frame_width}x{doors.frame_height}; gunakan --scale-doors-to-input hanya untuk kamera yang sama")
            doors = scale_doors_to_frame(doors, info.width, info.height, str(video_path))
        else:
            doors.source_video = str(video_path)
        ccfg = {**ccfg, "fps": info.fps}
    if active_doors is not None:
        unknown = set(active_doors) - {d.door_id for d in doors.doors}
        if unknown:
            raise ValueError(f"ID pintu tidak dikenal: {sorted(unknown)}")
        for door in doors.doors:
            if door.door_id not in active_doors:
                door.enabled = False
    errs = [str(i) for i in validate(doors) if i.level == "ERROR"]
    if errs:
        raise ValueError(f"doors.json punya ERROR: {errs}")
    proc = psutil.Process()
    t0, cpu0 = time.perf_counter(), proc.cpu_times()
    rows = run_tracking(z["rows"], n_frames, tcfg)
    t_track = time.perf_counter() - t0
    pts_path = root / "data" / "input" / f"{source_video_id}_pts.csv"
    pts = None
    if pts_path.is_file():
        with pts_path.open(encoding="utf-8") as f:
            pts = [float(r["pts_sec"]) for r in csv.DictReader(f)]
        if len(pts) != n_frames:
            raise ValueError(f"{pts_path}: {len(pts)} baris != {n_frames} frame deteksi")
    res = detect_crossings(rows, doors, ccfg, doors.frame_height, source_video_id, tag, pts,
                           experimental_infer_doors=infer_occluded_doors)
    wall = time.perf_counter() - t0
    cpu1 = proc.cpu_times()
    events = res["events"]
    room_ids = [d.room_id for d in doors.doors]
    t_end = (pts[-1] + 1 / ccfg["fps"]) if pts else n_frames / ccfg["fps"]
    om = replay(events, room_ids, {k: int(v) for k, v in ocfg["initial_occupancy"].items()}, bool(ocfg["initial_set_by_user"]), t_end)
    # track ringkas
    tr: dict[int, list[int]] = {}
    for r in rows:
        tr.setdefault(r["track_id"], []).append(r["frame_idx"])
    tracks = [{"local_track_id": k, "first_frame": min(v), "last_frame": max(v), "n_obs": len(v)} for k, v in sorted(tr.items())]
    det_timing = json.loads((out / "detections" / tag / "timing.json").read_text(encoding="utf-8"))
    results = {
        "n_frames": n_frames, "n_detections_stored": int(len(z["rows"])), "n_tracks": len(tracks),
        "tracking_wall_sec": round(t_track, 3), "tracking_plus_crossing_wall_sec": round(wall, 3),
        "cpu_user_sec": round(cpu1.user - cpu0.user, 3), "rss_mb": round(proc.memory_info().rss / 1e6, 1),
        "detector_fps_end_to_end": det_timing["fps_end_to_end"], "detector_mean_inference_ms": det_timing["mean_inference_ms"],
        "events_by_door_direction": {f"{e['door_id']}:{e['direction']}": sum(1 for x in events if x["door_id"] == e["door_id"] and x["direction"] == e["direction"]) for e in events},
        "door_summary": res["door_summary"], "alerts": om.alerts,
        "experimental_inference_doors": list(infer_occluded_doors),
        "time_base": "pts_asli_video" if pts else "frame_idx/fps (perkiraan; video VFR)",
        "caveat": "tanpa ground truth perlintasan: angka ini keluaran sistem, BUKAN akurasi",
    }
    run_id = f"{tag}_bytetrack{run_suffix}"
    run = {"run_id": run_id, "model_tag": tag, "tracker": "bytetrack(own)", "source_video_id": source_video_id,
           "created_at": datetime.now().isoformat(timespec="seconds"),
           "params_json": json.dumps({"tracker": tcfg, "crossing": ccfg, "occupancy": ocfg,
                          "experimental_inference_doors": list(infer_occluded_doors)}, ensure_ascii=False), "is_demo": 0,
           "note": "dari deteksi tersimpan; waktu = waktu relatif video" +
               (f"; inferensi pintu eksperimen: {', '.join(infer_occluded_doors)}" if infer_occluded_doors else "")}
    video = {"source_video_id": source_video_id, "path": str(video_path) if video_path is not None else doors.source_video,
             "width": info.width if info else doors.frame_width, "height": info.height if info else doors.frame_height,
             "fps": info.fps if info else ccfg["fps"], "n_frames": n_frames, "duration_sec": round(t_end, 2),
             "note": "gabungan segmen rekaman; kontinuitas antarsegmen tidak dijamin; batas segmen belum dikonfigurasi" if not ccfg["segment_breaks_frames"] else "segmen: " + str(ccfg["segment_breaks_frames"])}
    con = connect(root / db_path)
    save_run(con, run, video, doors, tracks, events, om, results)
    con.close()
    d = out / "tracking" / tag
    _write_csv(d / "tracks.csv", rows, ["frame_idx", "track_id", "conf", "x1", "y1", "x2", "y2"])
    _write_csv(out / "events" / f"{tag}_events.csv", events)
    (out / "events" / f"{tag}_occupancy.json").write_text(json.dumps({"snapshot": om.snapshot(), "history": om.history, "alerts": om.alerts, "intervals": om.intervals}, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "evaluations" / f"phase2_5_{tag}.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "evaluations" / f"phase2_5_{tag}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"run_id": run_id, "rows": rows, "events": events, "om": om, "results": results}


def track_only(tag: str, root: Path = Path("."), output_dir: str | Path | None = None) -> list[dict]:
    """PHASE 2 saja: ByteTrack pada deteksi tersimpan; tulis outputs/tracking/<tag>/tracks.csv."""
    out = Path(output_dir) if output_dir is not None else root / "outputs"
    z = np.load(out / "detections" / tag / "detections.npz", allow_pickle=True)
    n_frames = int(json.loads(str(z["stats"]))["n_frames"])
    rows = run_tracking(z["rows"], n_frames, load_yaml(root / "configs" / "tracker.yaml"))
    _write_csv(out / "tracking" / tag / "tracks.csv", rows, ["frame_idx", "track_id", "conf", "x1", "y1", "x2", "y2"])
    return rows

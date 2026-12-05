"""Menjalankan satu model YOLO26 pada video, menyimpan deteksi (CSV + cache npz) dan statistik waktu.

Deteksi disimpan pada conf_store (rendah, 0.10) agar dapat dipakai tracker dan difilter ulang tanpa inferensi ulang.
Timestamp = waktu RELATIF video (frame/FPS). Waktu nyata (jam OSD) tidak diketahui.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np
from tqdm import tqdm

from src.detector import PersonDetector
from src.video_loader import VideoInfo, batched, file_fingerprint, iter_frames, probe_video

log = logging.getLogger(__name__)
CSV_COLS = ["frame_idx", "timestamp_video_sec", "class_id", "class_name", "conf", "x1", "y1", "x2", "y2"]


@dataclass
class RunStats:
    model: str
    device: str
    imgsz: int
    conf_store: float
    n_frames: int
    n_detections: int
    wall_sec: float
    mean_preprocess_ms: float
    mean_inference_ms: float
    mean_postprocess_ms: float
    fps_end_to_end: float        # termasuk dekode video, throughput batch
    fps_model_only: float        # 1000 / (pre+inf+post) rata-rata per frame
    batch_size: int
    from_cache: bool = False


def _key(info: VideoInfo, det: PersonDetector, stride: int, max_frames: int | None) -> str:
    blob = json.dumps({"v": file_fingerprint(info.path), "w": det.weights_name, "conf": det.conf, "imgsz": det.imgsz,
                       "cls": det.cls, "stride": stride, "max": max_frames}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def load_detections(npz: Path) -> tuple[np.ndarray, dict]:
    z = np.load(npz, allow_pickle=False)
    return z["rows"], json.loads(str(z["stats"]))


def _save_partial(path: Path, key: str, rows: list, next_idx: int, n: int, pre: float, inf: float, post: float, wall: float) -> None:
    tmp = path.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, key=np.array(key), rows=np.asarray(rows, dtype=np.float32).reshape(-1, 6), next_idx=next_idx,
                        n=n, pre=pre, inf=inf, post=post, wall=wall)
    tmp.replace(path)  # atomik: berkas parsial tidak pernah setengah tertulis


def run_detection(video: str | Path, det: PersonDetector, tag: str, out_root: Path, batch_size: int = 8,
                  stride: int = 1, max_frames: int | None = None, write_video: bool = False,
                  force: bool = False, checkpoint_every: int = 1000) -> RunStats:
    """Deteksi seluruh video. Setiap `checkpoint_every` frame hasil parsial disimpan; bila proses terhenti
    (mati, restart, mesin mati) menjalankan ulang perintah yang sama MELANJUTKAN dari checkpoint terakhir."""
    info = probe_video(video)
    out_dir = out_root / "detections" / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    npz = out_dir / "detections.npz"
    key = _key(info, det, stride, max_frames)
    if npz.is_file() and not force:
        try:
            z = np.load(npz, allow_pickle=False)
            if str(z["key"]) == key:
                s = RunStats(**{**json.loads(str(z["stats"])), "from_cache": True})
                log.info("%s: cache dipakai (%d frame)", tag, s.n_frames)
                return s
        except Exception as e:
            log.warning("Cache %s tidak terbaca (%s), dihitung ulang.", npz, e)

    end = None if max_frames is None else max_frames - 1
    total = (info.frame_count if max_frames is None else min(max_frames, info.frame_count))
    rows: list[list[float]] = []
    pre = inf = post = 0.0
    n = 0
    start, wall0 = 0, 0.0
    writer = None
    partial = out_dir / "detections.partial.npz"
    if partial.is_file() and not force and not write_video:  # lanjutkan dari checkpoint (video anotasi tidak dilanjutkan)
        try:
            z = np.load(partial, allow_pickle=False)
            if str(z["key"]) == key:
                rows = z["rows"].tolist()
                start, n, pre, inf, post, wall0 = int(z["next_idx"]), int(z["n"]), float(z["pre"]), float(z["inf"]), float(z["post"]), float(z["wall"])
                log.info("%s: melanjutkan dari frame %d (%d frame sudah selesai)", tag, start, n)
        except Exception as e:
            log.warning("Checkpoint %s tidak terbaca (%s), mulai dari awal.", partial, e)
            rows, start, n, pre, inf, post, wall0 = [], 0, 0, 0.0, 0.0, 0.0, 0.0
    t0 = time.perf_counter()
    since_ckpt = 0
    with tqdm(total=-(-total // stride), initial=n, desc=f"detect {tag}", unit="frm") as bar:
        for batch in batched(iter_frames(info.path, start, end, stride), batch_size):
            dets, speeds = det.detect_batch([f for _, f in batch])
            for (i, frame), d, sp in zip(batch, dets, speeds):
                rows.extend([i, x.x1, x.y1, x.x2, x.y2, x.conf] for x in d)
                pre, inf, post = pre + sp.get("preprocess", 0.0), inf + sp.get("inference", 0.0), post + sp.get("postprocess", 0.0)
                n += 1
                if write_video:
                    if writer is None:
                        vp = out_dir / f"{tag}_annotated.mp4"
                        writer = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), info.fps / stride, (info.width, info.height))
                    img = frame.copy()
                    for x in d:
                        if x.conf >= 0.25:
                            cv2.rectangle(img, (int(x.x1), int(x.y1)), (int(x.x2), int(x.y2)), (0, 220, 0), 2)
                            cv2.putText(img, f"person {x.conf:.2f}", (int(x.x1), max(12, int(x.y1) - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 0), 1, cv2.LINE_AA)
                    cv2.putText(img, f"{tag} f={i} t={i / info.fps:.1f}s", (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2, cv2.LINE_AA)
                    writer.write(img)
            bar.update(len(batch))
            since_ckpt += len(batch)
            if since_ckpt >= checkpoint_every and not write_video:
                _save_partial(partial, key, rows, batch[-1][0] + stride, n, pre, inf, post, wall0 + time.perf_counter() - t0)
                since_ckpt = 0
    if writer is not None:
        writer.release()
    wall = wall0 + time.perf_counter() - t0
    arr = np.asarray(rows, dtype=np.float32).reshape(-1, 6)
    per = max(n, 1)
    stats = RunStats(tag, det.device, det.imgsz, det.conf, n, int(len(arr)), wall, pre / per, inf / per, post / per,
                     n / wall if wall > 0 else 0.0, 1000.0 / max((pre + inf + post) / per, 1e-9), batch_size)
    np.savez_compressed(npz, key=np.array(key), rows=arr, stats=np.array(json.dumps(asdict(stats))))
    with (out_dir / "detections.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        for r in arr:
            w.writerow([int(r[0]), round(float(r[0]) / info.fps, 3), det.cls, "person", round(float(r[5]), 4),
                        round(float(r[1]), 1), round(float(r[2]), 1), round(float(r[3]), 1), round(float(r[4]), 1)])
    (out_dir / "timing.json").write_text(json.dumps(asdict(stats), indent=2), encoding="utf-8")
    partial.unlink(missing_ok=True)
    return stats


def benchmark_latency(det: PersonDetector, frames: list[np.ndarray], warmup: int = 3) -> dict[str, float]:
    """Latensi per frame pada batch=1 (skenario real-time/stream), ms."""
    for f in frames[:warmup]:
        det.detect_batch([f])
    tot = []
    for f in frames[warmup:]:
        t = time.perf_counter()
        det.detect_batch([f])
        tot.append((time.perf_counter() - t) * 1000)
    a = np.asarray(tot)
    return {"n": int(len(a)), "mean_ms": float(a.mean()), "p50_ms": float(np.percentile(a, 50)),
            "p95_ms": float(np.percentile(a, 95)), "fps_batch1": float(1000.0 / a.mean())}

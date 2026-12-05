"""Pemilihan frame untuk ground truth deteksi (bertingkat) + ekspor JPEG + template CSV.

Frame dipilih BUKAN acak murni, supaya kasus sulit terwakili:
  near_door  : ada deteksi yang tumpang tindih dengan poligon pintu
  disagree   : YOLO26n dan YOLO26s tidak sepakat (kasus ambigu / salah satu salah)
  lowconf    : ada deteksi ber-confidence rendah (kandidat orang tertutup/jauh)
  person     : orang jelas (conf tinggi), sebagai pembanding kasus mudah
  empty      : tidak ada deteksi sama sekali (untuk mengukur False Positive / orang yang terlewat)
Jarak minimum antar frame terpilih mencegah banyak frame hampir identik. Strata ditetapkan dari keluaran model,
sehingga sampel ini TIDAK mewakili distribusi video secara statistik; laporkan itu bila dipakai di tulisan ilmiah
dan lengkapi dengan sampel acak seragam untuk estimasi tak bias.
"""
from __future__ import annotations

import csv
from pathlib import Path

import cv2
import numpy as np

from src.door_config import DoorsConfig
from src.evaluator import Preds, compare_models, match_greedy
from src.video_loader import iter_frames

QUOTA = {"near_door": 0.30, "disagree": 0.25, "lowconf": 0.15, "person": 0.15, "empty": 0.15}


def door_masks(cfg: DoorsConfig, w: int, h: int) -> dict[str, np.ndarray]:
    out = {}
    for d in cfg.doors:
        if d.inside_zone:
            m = np.zeros((h, w), np.uint8)
            cv2.fillPoly(m, [np.round(np.asarray(d.inside_zone)).astype(np.int32)], 1)
            out[d.door_id] = m
    return out


def box_door_overlap(box: np.ndarray, masks: dict[str, np.ndarray]) -> dict[str, float]:
    """Fraksi luas box yang berada di dalam poligon tiap pintu."""
    x1, y1, x2, y2 = [int(round(v)) for v in box[:4]]
    out = {}
    for did, m in masks.items():
        H, W = m.shape
        a, b, c, d = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
        area = max(1, (x2 - x1) * (y2 - y1))
        out[did] = float(m[b:d, a:c].sum()) / area if (c > a and d > b) else 0.0
    return out


def near_doors(box: np.ndarray, masks: dict[str, np.ndarray], min_frac: float = 0.15) -> list[str]:
    return [d for d, f in box_door_overlap(box, masks).items() if f >= min_frac]


def classify_frames(pn: Preds, ps: Preds, masks: dict[str, np.ndarray], n_frames: int, conf_hi: float = 0.25,
                    conf_lo: float = 0.10, iou: float = 0.5) -> dict[str, list[int]]:
    cand: dict[str, list[int]] = {k: [] for k in QUOTA}
    for f in range(n_frames):
        a = np.asarray(pn.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        b = np.asarray(ps.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        allb = np.vstack([a, b])
        if len(allb) == 0 or allb[:, 4].max() < conf_lo:
            cand["empty"].append(f)
            continue
        hi = allb[allb[:, 4] >= conf_hi]
        if len(hi) and any(near_doors(x, masks) for x in hi):
            cand["near_door"].append(f)
        ah, bh = a[a[:, 4] >= conf_hi], b[b[:, 4] >= conf_hi]
        am, bm = match_greedy(ah[:, :4], ah[:, 4], bh[:, :4], iou)
        if (~am).any() or (~bm).any():
            cand["disagree"].append(f)
        if ((allb[:, 4] >= conf_lo) & (allb[:, 4] < 0.40)).any():
            cand["lowconf"].append(f)
        if (allb[:, 4] >= 0.60).any():
            cand["person"].append(f)
    return cand


def sample_gt_frames(cand: dict[str, list[int]], fps: float, total: int = 120, spacing_sec: float = 2.0,
                     seed: int = 0) -> list[dict]:
    rng = np.random.default_rng(seed)
    gap = max(1, int(round(spacing_sec * fps)))
    chosen: list[dict] = []
    taken: list[int] = []

    def ok(f: int) -> bool:
        return all(abs(f - t) >= gap for t in taken)

    def pull(stratum: str, quota: int) -> int:
        pool = list(cand.get(stratum, []))
        rng.shuffle(pool)
        n = 0
        for f in pool:
            if n >= quota:
                break
            if ok(f):
                chosen.append({"frame_idx": int(f), "stratum": stratum})
                taken.append(f)
                n += 1
        return n

    short = 0
    for s, q in QUOTA.items():
        got = pull(s, int(round(total * q)))
        short += int(round(total * q)) - got
    for s in QUOTA:  # kekurangan kuota diisi dari strata lain, berurutan prioritas
        if short <= 0:
            break
        short -= pull(s, short)
    return sorted(chosen, key=lambda r: r["frame_idx"])


def export_frames(video: str | Path, frames: list[int], out_dir: Path) -> int:
    """Simpan JPEG frame terpilih (hanya untuk pelabelan lokal; berisi gambar orang: jangan dibagikan)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    want, last, n = set(frames), max(frames), 0
    for i, fr in iter_frames(video, 0, last, 1):
        if i in want:
            cv2.imwrite(str(out_dir / f"frame_{i:05d}.jpg"), fr, [cv2.IMWRITE_JPEG_QUALITY, 95])
            n += 1
    return n


def write_templates(sel: list[dict], frames_csv: Path, gt_csv: Path, overwrite: bool = False) -> bool:
    if frames_csv.is_file() and not overwrite:
        return False  # lindungi hasil pelabelan yang sudah ada
    frames_csv.parent.mkdir(parents=True, exist_ok=True)
    with frames_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["frame_idx", "stratum", "status", "labeling_mode"])
        for r in sel:
            w.writerow([r["frame_idx"], r["stratum"], "pending", ""])
    if not gt_csv.is_file() or overwrite:
        gt_csv.write_text("frame_idx,x1,y1,x2,y2,label,attrs,source\n", encoding="utf-8")
    return True

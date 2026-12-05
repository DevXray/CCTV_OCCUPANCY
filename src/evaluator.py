"""Evaluasi deteksi (PHASE 1): Precision, Recall, F1 terhadap ground truth manual, dan perbandingan antar model.

TIDAK ADA angka akurasi yang dihasilkan tanpa GT. Evaluasi hanya pada frame yang berstatus `done` di
data/ground_truth/detection_gt_frames.csv (frame kosong yang sudah ditinjau tetap dihitung: itulah cara FP terukur).

Format GT:
  detection_gt_frames.csv : frame_idx, stratum, status(pending|done)
  detection_gt.csv        : frame_idx, x1, y1, x2, y2, label(person|ignore), attrs (opsional: occluded|truncated|small)
  label `ignore` = area ambigu: GT ini tidak dihitung FN dan prediksi yang cocok dengannya tidak dihitung FP.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

Boxes = np.ndarray  # (n,4) xyxy


# ------------------------------------------------------------------ geometri
def iou_matrix(a: Boxes, b: Boxes) -> np.ndarray:
    a, b = np.asarray(a, dtype=np.float64).reshape(-1, 4), np.asarray(b, dtype=np.float64).reshape(-1, 4)
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    ix1 = np.maximum(a[:, None, 0], b[None, :, 0])
    iy1 = np.maximum(a[:, None, 1], b[None, :, 1])
    ix2 = np.minimum(a[:, None, 2], b[None, :, 2])
    iy2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.clip(aa[:, None] + ab[None, :] - inter, 1e-9, None)


def match_greedy(pred: Boxes, conf: np.ndarray, gt: Boxes, iou_thr: float) -> tuple[np.ndarray, np.ndarray]:
    """Pencocokan greedy menurun menurut confidence. Return (pred_matched[n], gt_matched[m]) boolean."""
    pm, gm = np.zeros(len(pred), bool), np.zeros(len(gt), bool)
    if len(pred) == 0 or len(gt) == 0:
        return pm, gm
    m = iou_matrix(pred, gt)
    for i in np.argsort(-np.asarray(conf), kind="stable"):
        cand = np.where(~gm & (m[i] >= iou_thr))[0]
        if len(cand):
            j = cand[np.argmax(m[i, cand])]
            pm[i], gm[j] = True, True
    return pm, gm


@dataclass
class DetMetrics:
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if (self.tp + self.fp) else float("nan")

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if (self.tp + self.fn) else float("nan")

    @property
    def f1(self) -> float:
        """F1 = 2TP / (2TP + FP + FN). Tetap terdefinisi (=0) bila model tidak menemukan apa pun padahal ada GT,
        sementara presisi pada kasus itu tidak terdefinisi (NaN)."""
        d = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / d if d else float("nan")

    def as_dict(self) -> dict[str, float]:
        return {"tp": self.tp, "fp": self.fp, "fn": self.fn, "precision": self.precision, "recall": self.recall, "f1": self.f1}


# ------------------------------------------------------------------ evaluasi terhadap GT
Preds = dict[int, np.ndarray]            # frame -> (k,5) [x1,y1,x2,y2,conf]
GT = dict[int, tuple[Boxes, Boxes]]      # frame -> (person_boxes, ignore_boxes)


def evaluate_detection(preds: Preds, gt: GT, frames: list[int], conf_thr: float, iou_thr: float = 0.5,
                       region_fn=None) -> DetMetrics:
    """region_fn(boxes[n,4]) -> bool mask[n]: batasi evaluasi pada box yang lolos (mis. dekat pintu). Dipakai pada
    prediksi, GT person, dan GT ignore sekaligus."""
    tp = fp = fn = 0
    for f in frames:
        p = np.asarray(preds.get(f, np.zeros((0, 5))), dtype=np.float64).reshape(-1, 5)
        p = p[p[:, 4] >= conf_thr]
        g, ig = gt.get(f, (np.zeros((0, 4)), np.zeros((0, 4))))
        g, ig = np.asarray(g, dtype=np.float64).reshape(-1, 4), np.asarray(ig, dtype=np.float64).reshape(-1, 4)
        if region_fn is not None:
            p = p[region_fn(p[:, :4])] if len(p) else p
            g = g[region_fn(g)] if len(g) else g
            ig = ig[region_fn(ig)] if len(ig) else ig
        pm, gm = match_greedy(p[:, :4], p[:, 4], g, iou_thr)
        # prediksi yang tidak cocok dengan person tetapi cocok dengan area ignore: bukan FP
        rest = ~pm
        if rest.any() and len(ig):
            im, _ = match_greedy(p[rest, :4], p[rest, 4], ig, iou_thr)
            ignored = np.zeros(len(p), bool)
            ignored[np.where(rest)[0][im]] = True
        else:
            ignored = np.zeros(len(p), bool)
        tp += int(pm.sum())
        fp += int((~pm & ~ignored).sum())
        fn += int((~gm).sum())
    return DetMetrics(tp, fp, fn)


def pr_sweep(preds: Preds, gt: GT, frames: list[int], thresholds: list[float], iou_thr: float = 0.5,
             region_fn=None) -> list[dict[str, float]]:
    """Precision/Recall/F1 pada beberapa conf threshold (untuk memilih titik operasi dengan GT, bukan menebak)."""
    return [{"conf": t, **evaluate_detection(preds, gt, frames, t, iou_thr, region_fn).as_dict()} for t in thresholds]


# ------------------------------------------------------------------ I/O GT
def load_gt(gt_csv: str | Path, frames_csv: str | Path) -> tuple[GT, list[int]]:
    fp, gp = Path(frames_csv), Path(gt_csv)
    if not fp.is_file():
        raise FileNotFoundError(f"{fp} tidak ada. Jalankan --stage sample-gt dulu.")
    with fp.open(newline="", encoding="utf-8-sig") as f:
        done = sorted({int(r["frame_idx"]) for r in csv.DictReader(f) if r["status"].strip().lower() == "done"})
    gt: GT = {}
    if gp.is_file():
        per: dict[int, tuple[list, list]] = {}
        with gp.open(newline="", encoding="utf-8-sig") as f:
            for i, r in enumerate(csv.DictReader(f), start=2):
                fr = int(r["frame_idx"])
                if fr not in done:
                    continue
                box = [float(r[k]) for k in ("x1", "y1", "x2", "y2")]
                if not (box[2] > box[0] and box[3] > box[1]):
                    raise ValueError(f"{gp} baris {i}: box tidak valid {box}")
                lab = (r.get("label") or "person").strip().lower()
                if lab not in ("person", "ignore"):
                    raise ValueError(f"{gp} baris {i}: label '{lab}' tidak dikenal (person|ignore)")
                per.setdefault(fr, ([], []))[0 if lab == "person" else 1].append(box)
        gt = {fr: (np.array(a, dtype=np.float64).reshape(-1, 4), np.array(b, dtype=np.float64).reshape(-1, 4)) for fr, (a, b) in per.items()}
    return gt, done


def rows_to_preds(rows: np.ndarray) -> Preds:
    """rows (n,6) [frame,x1,y1,x2,y2,conf] -> dict frame -> (k,5)."""
    out: Preds = {}
    if len(rows) == 0:
        return out
    fi = rows[:, 0].astype(np.int64)
    order = np.argsort(fi, kind="stable")
    rows, fi = rows[order], fi[order]
    uniq, start = np.unique(fi, return_index=True)
    for u, s, e in zip(uniq, start, list(start[1:]) + [len(fi)]):
        out[int(u)] = rows[s:e, 1:6].astype(np.float64)
    return out


# ------------------------------------------------------------------ perbandingan model tanpa GT
def compare_models(pa: Preds, pb: Preds, frames: list[int], conf: float, iou_thr: float = 0.5) -> dict[str, float]:
    """Kesepakatan dua model (BUKAN akurasi): deteksi yang cocok, hanya-A, hanya-B."""
    both = only_a = only_b = 0
    for f in frames:
        a = np.asarray(pa.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        b = np.asarray(pb.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        a, b = a[a[:, 4] >= conf], b[b[:, 4] >= conf]
        am, bm = match_greedy(a[:, :4], a[:, 4], b[:, :4], iou_thr)
        both += int(am.sum())
        only_a += int((~am).sum())
        only_b += int((~bm).sum())
    tot = both + only_a + only_b
    return {"matched": both, "only_a": only_a, "only_b": only_b, "agreement": both / tot if tot else float("nan")}


# ------------------------------------------------------------------ ketidakpastian (bootstrap per frame)
def per_frame_counts(preds: Preds, gt: GT, frames: list[int], conf_thr: float, iou_thr: float = 0.5,
                     region_fn=None) -> np.ndarray:
    """(n_frames, 3) berisi TP, FP, FN per frame, agar bootstrap bisa me-resample FRAME (bukan kotak)."""
    out = np.zeros((len(frames), 3), dtype=np.int64)
    for k, f in enumerate(frames):
        m = evaluate_detection(preds, gt, [f], conf_thr, iou_thr, region_fn)
        out[k] = (m.tp, m.fp, m.fn)
    return out


def _prf(tp: np.ndarray, fp: np.ndarray, fn: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        p = np.where(tp + fp > 0, tp / (tp + fp), np.nan)
        r = np.where(tp + fn > 0, tp / (tp + fn), np.nan)
        f1 = np.where(2 * tp + fp + fn > 0, 2 * tp / (2 * tp + fp + fn), np.nan)
    return np.stack([p, r, f1], axis=-1)


def bootstrap_prf(counts: np.ndarray, n_boot: int = 2000, seed: int = 0) -> dict[str, dict[str, float]]:
    """Titik taksir + interval persentil 95% untuk Precision/Recall/F1 dengan me-resample frame."""
    rng = np.random.default_rng(seed)
    n = len(counts)
    idx = rng.integers(0, n, size=(n_boot, n))
    s = counts[idx].sum(axis=1)
    boot = _prf(s[:, 0], s[:, 1], s[:, 2])
    point = _prf(*counts.sum(axis=0).astype(float))
    out = {}
    for j, name in enumerate(("precision", "recall", "f1")):
        col = boot[:, j][~np.isnan(boot[:, j])]
        out[name] = {"value": float(point[j]), "ci95_low": float(np.percentile(col, 2.5)) if len(col) else float("nan"),
                     "ci95_high": float(np.percentile(col, 97.5)) if len(col) else float("nan")}
    return out


def bootstrap_diff(counts_a: np.ndarray, counts_b: np.ndarray, n_boot: int = 2000, seed: int = 0) -> dict[str, dict[str, float]]:
    """Selisih berpasangan (A - B) pada frame yang SAMA. Bila interval 95% memuat 0, selisihnya tidak dapat
    dibedakan dari kebetulan pada ukuran sampel ini."""
    assert counts_a.shape == counts_b.shape, "kedua model harus dievaluasi pada frame yang sama"
    rng = np.random.default_rng(seed)
    n = len(counts_a)
    idx = rng.integers(0, n, size=(n_boot, n))
    sa, sb = counts_a[idx].sum(axis=1), counts_b[idx].sum(axis=1)
    d = _prf(sa[:, 0], sa[:, 1], sa[:, 2]) - _prf(sb[:, 0], sb[:, 1], sb[:, 2])
    point = _prf(*counts_a.sum(axis=0).astype(float)) - _prf(*counts_b.sum(axis=0).astype(float))
    out = {}
    for j, name in enumerate(("precision", "recall", "f1")):
        col = d[:, j][~np.isnan(d[:, j])]
        lo = float(np.percentile(col, 2.5)) if len(col) else float("nan")
        hi = float(np.percentile(col, 97.5)) if len(col) else float("nan")
        out[name] = {"diff": float(point[j]), "ci95_low": lo, "ci95_high": hi,
                     "distinguishable": bool(lo > 0 or hi < 0) if len(col) else False}
    return out

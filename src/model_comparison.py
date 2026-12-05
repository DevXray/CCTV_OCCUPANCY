"""Perbandingan YOLO26n vs YOLO26s TANPA ground truth: waktu, jumlah deteksi, kesepakatan, dan statistik di pintu.

Semua angka di sini deskriptif. Kesepakatan dua model BUKAN akurasi: dua model bisa sepakat pada kesalahan yang sama.
Precision/Recall/F1 hanya tersedia setelah ground truth manual diisi (lihat src/evaluator.py).
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from src.detection_runner import load_detections
from src.door_config import DoorsConfig
from src.evaluator import Preds, match_greedy, rows_to_preds
from src.gt_sampler import box_door_overlap, door_masks
from src.video_loader import iter_frames

TAGS = ("yolo26n", "yolo26s")


def load_preds(out_root: Path, tag: str) -> tuple[Preds, dict, np.ndarray]:
    npz = out_root / "detections" / tag / "detections.npz"
    if not npz.is_file():
        raise FileNotFoundError(f"{npz} tidak ada. Jalankan --stage detect --model {tag} dulu.")
    rows, stats = load_detections(npz)
    return rows_to_preds(rows), stats, rows


def _per_model(preds: Preds, stats: dict, masks: dict, conf: float) -> dict:
    n_det = n_frames_with = 0
    door_det = {d: 0 for d in masks}
    door_frames = {d: set() for d in masks}
    confs = []
    for f, p in preds.items():
        p = p[p[:, 4] >= conf]
        if len(p):
            n_frames_with += 1
            n_det += len(p)
            confs += p[:, 4].tolist()
            for box in p:
                for d, frac in box_door_overlap(box, masks).items():
                    if frac >= 0.15:
                        door_det[d] += 1
                        door_frames[d].add(f)
    return {"detections": n_det, "frames_with_person": n_frames_with, "mean_conf": float(np.mean(confs)) if confs else float("nan"),
            "door_detections": door_det, "door_frames": {d: len(s) for d, s in door_frames.items()},
            "detections_conf010": int(sum(len(p) for p in preds.values())), "timing": {
                k: stats[k] for k in ("device", "n_frames", "mean_preprocess_ms", "mean_inference_ms", "mean_postprocess_ms",
                                      "fps_end_to_end", "fps_model_only", "wall_sec", "batch_size")}}


def build_report(out_root: Path, doors: DoorsConfig, w: int, h: int, conf: float = 0.25, iou: float = 0.5) -> dict:
    pn, sn, _ = load_preds(out_root, "yolo26n")
    ps, ss, _ = load_preds(out_root, "yolo26s")
    masks = door_masks(doors, w, h)
    n_frames = min(sn["n_frames"], ss["n_frames"])
    both = only_n = only_s = 0
    door_both = {d: 0 for d in masks}
    door_only_n = {d: 0 for d in masks}
    door_only_s = {d: 0 for d in masks}
    unmatched: list[dict] = []
    for f in range(n_frames):
        a = np.asarray(pn.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        b = np.asarray(ps.get(f, np.zeros((0, 5)))).reshape(-1, 5)
        a, b = a[a[:, 4] >= conf], b[b[:, 4] >= conf]
        am, bm = match_greedy(a[:, :4], a[:, 4], b[:, :4], iou)
        both += int(am.sum())
        only_n += int((~am).sum())
        only_s += int((~bm).sum())
        for arr, mk, key, store in ((a, am, "only_n", door_only_n), (b, bm, "only_s", door_only_s)):
            for box, m in zip(arr, mk):
                near = [d for d, fr in box_door_overlap(box, masks).items() if fr >= 0.15]
                if not m:
                    unmatched.append({"frame": f, "kind": key, "conf": float(box[4]), "box": box[:4].tolist(), "doors": near})
                    for d in near:
                        store[d] += 1
        for box in a[am]:
            for d, fr in box_door_overlap(box, masks).items():
                if fr >= 0.15:
                    door_both[d] += 1
    tot = both + only_n + only_s
    rep = {
        "conf_report": conf, "iou_match": iou, "frames_compared": n_frames,
        "yolo26n": _per_model(pn, sn, masks, conf), "yolo26s": _per_model(ps, ss, masks, conf),
        "agreement": {"matched": both, "only_yolo26n": only_n, "only_yolo26s": only_s, "agreement": both / tot if tot else float("nan")},
        "agreement_per_door": {d: {"matched": door_both[d], "only_yolo26n": door_only_n[d], "only_yolo26s": door_only_s[d]} for d in masks},
        "note": "Deskriptif. Kesepakatan model BUKAN akurasi; P/R/F1 membutuhkan ground truth manual.",
    }
    ev = out_root / "evaluations"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "phase1_model_comparison.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=float), encoding="utf-8")
    (ev / "phase1_disagreements.json").write_text(json.dumps(unmatched, indent=1, default=float), encoding="utf-8")
    return rep


def disagreement_sheet(video: str | Path, out_root: Path, k_each: int = 6, seed: int = 0, min_gap: int = 36) -> Path:
    """Lembar visual kasus tidak sepakat. Oranye = kotak YOLO26n, biru = kotak YOLO26s (conf>=0.25),
    kotak merah tipis = deteksi yang TIDAK dicocokkan oleh model lain."""
    un = json.loads((out_root / "evaluations" / "phase1_disagreements.json").read_text(encoding="utf-8"))
    pn, _, _ = load_preds(out_root, "yolo26n")
    ps, _, _ = load_preds(out_root, "yolo26s")
    rng = np.random.default_rng(seed)
    pick: list[dict] = []
    for kind in ("only_s", "only_n"):
        pool = [u for u in un if u["kind"] == kind and u["conf"] >= 0.35]
        rng.shuffle(pool)
        got: list[dict] = []
        for u in pool:
            if all(abs(u["frame"] - g["frame"]) >= min_gap for g in got):
                got.append(u)
            if len(got) >= k_each:
                break
        pick += got
    want = {u["frame"] for u in pick}
    frames = {i: fr for i, fr in iter_frames(video, 0, max(want), 1) if i in want} if want else {}
    tiles = []
    for u in sorted(pick, key=lambda r: r["frame"]):
        img = frames[u["frame"]].copy()
        for tag, preds, col in (("n", pn, (0, 150, 255)), ("s", ps, (255, 120, 0))):
            for b in preds.get(u["frame"], np.zeros((0, 5))):
                if b[4] >= 0.25:
                    cv2.rectangle(img, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), col, 2)
                    cv2.putText(img, f"{tag}{b[4]:.2f}", (int(b[0]), max(12, int(b[1]) - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
        x1, y1, x2, y2 = [int(v) for v in u["box"]]
        cv2.rectangle(img, (x1 - 3, y1 - 3), (x2 + 3, y2 + 3), (0, 0, 255), 1)
        cv2.putText(img, f"f={u['frame']} hanya {'YOLO26s' if u['kind'] == 'only_s' else 'YOLO26n'} conf={u['conf']:.2f}", (6, 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2, cv2.LINE_AA)
        tiles.append(cv2.resize(img, None, fx=0.6, fy=0.6))
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)])
    out = out_root / "evaluations" / "phase1_disagreement_sheet.jpg"
    cv2.imwrite(str(out), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return out

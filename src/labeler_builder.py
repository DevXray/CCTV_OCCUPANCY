"""Membangun alat pelabelan HTML (outputs/labeler/): data frame + proposal model + aset statis.

Proposal = gabungan deteksi YOLO26n dan YOLO26s (conf >= conf_report) yang IoU-nya >= iou_merge digabung.
Alat memakai MODE BUTA secara bawaan (proposal disembunyikan) agar GT tidak membiaskan evaluasi model.
Folder keluaran berisi gambar orang: hanya untuk pelabelan lokal, jangan dibagikan.
"""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np

from src.door_config import DoorsConfig
from src.evaluator import Preds, iou_matrix
from src.gt_sampler import export_frames
from src.video_loader import file_fingerprint

ASSETS = ("labeler.html", "labeler.css", "labeler_core.js", "labeler_ui.js")


def merge_proposals(pn: Preds, ps: Preds, frame: int, conf: float, iou_merge: float = 0.6) -> list[dict]:
    items: list[dict] = []
    for tag, preds in (("yolo26n", pn), ("yolo26s", ps)):
        for b in np.asarray(preds.get(frame, np.zeros((0, 5)))).reshape(-1, 5):
            if b[4] < conf:
                continue
            hit = -1
            if items:
                m = iou_matrix(b[None, :4], np.array([it["box"] for it in items]))[0]
                if m.max() >= iou_merge:
                    hit = int(m.argmax())
            if hit < 0:
                items.append({"box": [float(v) for v in b[:4]], "conf": float(b[4]), "sources": [tag]})
            else:
                it = items[hit]
                if tag not in it["sources"]:
                    it["sources"].append(tag)
                if b[4] > it["conf"]:
                    it["box"], it["conf"] = [float(v) for v in b[:4]], float(b[4])
    for it in items:
        it["box"] = [round(v, 1) for v in it["box"]]
        it["conf"] = round(it["conf"], 3)
    return sorted(items, key=lambda r: -r["conf"])


def _read_frames(frames_csv: Path) -> list[dict]:
    with frames_csv.open(newline="", encoding="utf-8-sig") as f:
        return [{"frame_idx": int(r["frame_idx"]), "stratum": r["stratum"], "status": (r.get("status") or "pending").strip().lower(),
                 "labeling_mode": (r.get("labeling_mode") or "").strip()} for r in csv.DictReader(f)]


def _existing_progress(dataset_id: str, frames: list[dict], gt_csv: Path | None) -> dict | None:
    """Ubah CSV GT yang sudah ada menjadi format progres alat, agar membangun ulang tidak menghilangkan label."""
    done = {f["frame_idx"]: f for f in frames if f["status"] == "done"}
    boxes: dict[int, list] = {}
    if gt_csv and gt_csv.is_file():
        with gt_csv.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                fi = int(r["frame_idx"])
                if fi in {x["frame_idx"] for x in frames}:
                    boxes.setdefault(fi, []).append(r)
    if not done and not boxes:
        return None
    ann, nid = {}, 1
    for fi in sorted(set(done) | set(boxes)):
        bl = []
        for r in boxes.get(fi, []):
            attrs = [a for a in (r.get("attrs") or "").split("|") if a]
            bl.append({"id": nid, "box": [float(r[k]) for k in ("x1", "y1", "x2", "y2")], "label": (r.get("label") or "person").strip().lower(),
                       "attrs": attrs, "source": (r.get("source") or "manual").strip() or "manual"})
            nid += 1
        st = "done" if fi in done else "pending"
        ann[str(fi)] = {"status": st, "boxes": bl, "revealed": False, "consumed": [],
                        "labeling_mode": (done[fi]["labeling_mode"] or "imported") if st == "done" else ""}
    return {"version": 1, "dataset_id": dataset_id, "mode": "blind", "nextId": nid, "annotations": ann}


def build_labeler(video: str | Path, frames_csv: Path, gt_csv: Path | None, out_dir: Path, pn: Preds, ps: Preds,
                  doors: DoorsConfig, fps: float, conf: float, tools_dir: Path = Path("tools/labeler"),
                  blind: bool = False) -> Path:
    """blind=True: alat AUDIT BUTA. Proposal tidak dimasukkan sama sekali (tidak mungkin diintip), dataset_id terpisah,
    dan CSV ekspor diberi akhiran _blind agar tidak menimpa label bantuan."""
    frames = _read_frames(frames_csv)
    if not frames:
        raise ValueError(f"{frames_csv} kosong. Jalankan --stage sample-gt dulu.")
    ids = sorted(f["frame_idx"] for f in frames)
    dataset_id = hashlib.sha1((file_fingerprint(video) + json.dumps(ids) + ("|blind" if blind else "")).encode()).hexdigest()[:12]
    out_dir.mkdir(parents=True, exist_ok=True)
    n = export_frames(video, ids, out_dir / "frames")
    if n != len(ids):
        raise RuntimeError(f"Hanya {n} dari {len(ids)} frame berhasil diekspor (indeks di luar video?)")
    data = {
        "version": 1, "dataset_id": dataset_id, "video": Path(video).name, "frame_width": doors.frame_width,
        "frame_height": doors.frame_height, "fps": fps, "conf_report": conf,
        "doors": [{"door_id": d.door_id, "visibility": d.visibility, "polygon": d.inside_zone} for d in doors.doors if d.inside_zone],
        "frames": [{"frame_idx": f["frame_idx"], "stratum": f["stratum"], "image": f"frames/frame_{f['frame_idx']:05d}.jpg",
                    "proposals": [] if blind else merge_proposals(pn, ps, f["frame_idx"], conf)} for f in sorted(frames, key=lambda r: r["frame_idx"])],
    }
    if blind:
        data["blind_only"] = True
    ex = _existing_progress(dataset_id, frames, gt_csv)
    if ex:
        data["existing"] = ex
    (out_dir / "labeler_data.js").write_text("window.LABELER_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
    for a in ASSETS:
        src = tools_dir / a
        if not src.is_file():
            raise FileNotFoundError(f"Aset alat pelabelan tidak ditemukan: {src}")
        shutil.copyfile(src, out_dir / a)
    return out_dir / "labeler.html"


def pick_blind_subset(frames_csv: Path, per_stratum: int = 8, seed: int = 0) -> list[dict]:
    """Subset bertingkat dari daftar frame yang sudah ada (sama banyak per strata) untuk audit buta."""
    rows = _read_frames(frames_csv)
    rng = np.random.default_rng(seed)
    out: list[dict] = []
    for st in sorted({r["stratum"] for r in rows}):
        pool = [r for r in rows if r["stratum"] == st]
        k = min(per_stratum, len(pool))
        for i in sorted(rng.choice(len(pool), size=k, replace=False)):
            out.append({"frame_idx": pool[int(i)]["frame_idx"], "stratum": st})
    return sorted(out, key=lambda r: r["frame_idx"])

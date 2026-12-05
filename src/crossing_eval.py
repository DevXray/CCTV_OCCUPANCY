"""Evaluasi perlintasan terhadap ground truth MANUAL (tidak dikarang). Tanpa GT -> hanya lembar tinjauan, tanpa metrik."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

GT_DIRS = ("IN", "OUT", "NO_CROSSING", "UNCERTAIN")
GT_COLS = ["timestamp", "door_id", "ground_truth_direction", "person_count"]


def parse_ts(s: str) -> float:
    """'HH:MM:SS', 'MM:SS', atau detik (waktu relatif video)."""
    s = s.strip()
    if ":" not in s:
        return float(s)
    parts = [float(x) for x in s.split(":")]
    t = 0.0
    for x in parts:
        t = t * 60 + x
    return t


def fmt_ts(sec: float) -> str:
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def load_crossing_gt(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(p)
    rows = []
    with p.open(newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        miss = [c for c in GT_COLS if c not in (rd.fieldnames or [])]
        if miss:
            raise ValueError(f"kolom GT hilang: {miss}")
        for i, r in enumerate(rd, 2):
            d = r["ground_truth_direction"].strip().upper()
            if d not in GT_DIRS:
                raise ValueError(f"baris {i}: arah GT '{d}' tidak dikenal {GT_DIRS}")
            rows.append({"t": parse_ts(r["timestamp"]), "door_id": r["door_id"].strip(), "dir": d, "n": int(r["person_count"] or 1)})
    return rows


def write_templates(gt_dir: Path) -> None:
    gt_dir.mkdir(parents=True, exist_ok=True)
    t = gt_dir / "crossing_gt_TEMPLATE.csv"
    if not t.exists():
        t.write_text(",".join(GT_COLS) + "\n", encoding="utf-8")


def review_sheet(events: list[dict], path: Path) -> None:
    """Daftar event untuk diperiksa manual pada waktu video yang tertera (bukan ground truth)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["event_id", "door_id", "timestamp", "timestamp_video_sec", "predicted_direction", "direction_hint", "event_status", "reason",
            "local_track_id", "confidence", "reviewer_verdict (IN/OUT/NO_CROSSING/UNCERTAIN/SALAH)", "catatan"]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for e in sorted(events, key=lambda x: x["timestamp_video_sec"]):
            w.writerow([e["event_id"], e["door_id"], fmt_ts(e["timestamp_video_sec"]), e["timestamp_video_sec"], e["direction"], e["direction_hint"] or "",
                        e["event_status"], e["reason"], e["local_track_id"], e["confidence"], "", ""])


def _f1(p: float, r: float) -> float:
    return 2 * p * r / (p + r) if p + r else 0.0


def evaluate_crossing(events: list[dict], gt: list[dict], tol_sec: float, doors: list[str] | None = None) -> dict[str, Any]:
    """Pencocokan serakah per pintu berdasarkan selisih waktu terkecil dalam toleransi.

    Prediksi yang DIHITUNG = event CONFIRMED IN/OUT. GT yang dihitung = IN/OUT (person_count dihitung sebagai 1 baris = 1 event).
    """
    doors = doors or sorted({g["door_id"] for g in gt} | {e["door_id"] for e in events})
    per_door: dict[str, Any] = {}
    for d in doors:
        pred = sorted([e for e in events if e["door_id"] == d and e["event_status"] == "CONFIRMED" and e["direction"] in ("IN", "OUT")], key=lambda e: e["timestamp_video_sec"])
        g_all = [g for g in gt if g["door_id"] == d]
        g_cnt = sorted([g for g in g_all if g["dir"] in ("IN", "OUT")], key=lambda g: g["t"])
        g_non = [g for g in g_all if g["dir"] == "NO_CROSSING"]
        used_g: set[int] = set()
        tp = dir_ok = false_cnt = dup = 0
        for e in pred:
            cands = [(abs(g["t"] - e["timestamp_video_sec"]), i) for i, g in enumerate(g_cnt) if abs(g["t"] - e["timestamp_video_sec"]) <= tol_sec]
            free = [c for c in cands if c[1] not in used_g]
            if free:
                _, i = min(free)
                used_g.add(i); tp += 1
                dir_ok += int(g_cnt[i]["dir"] == e["direction"])
            elif cands:
                dup += 1            # sudah ada prediksi lain yang dicocokkan ke GT ini: hitung ganda
            else:
                false_cnt += 1      # tidak ada GT IN/OUT di sekitar (termasuk melintas saja / NO_CROSSING)
        n_pred, n_gt = len(pred), len(g_cnt)
        prec = dir_ok / n_pred if n_pred else 0.0
        rec = dir_ok / n_gt if n_gt else 0.0
        per_door[d] = {"n_pred_counted": n_pred, "n_gt_counted": n_gt, "matched_in_time": tp, "direction_correct": dir_ok,
                       "direction_accuracy": (dir_ok / tp) if tp else None, "event_precision": prec, "event_recall": rec, "event_f1": _f1(prec, rec),
                       "false_counting_rate": (false_cnt / n_pred) if n_pred else None, "duplicate_counting_rate": (dup / n_pred) if n_pred else None,
                       "false_counts": false_cnt, "duplicates": dup, "gt_no_crossing_rows": len(g_non),
                       "abs_counting_error": abs(n_pred - n_gt),
                       "uncertain_events": sum(1 for e in events if e["door_id"] == d and e["event_status"] == "UNCERTAIN")}
    return {"tolerance_sec": tol_sec, "per_door": per_door,
            "note": "Laporkan per pintu. Pintu non-aktif tidak punya prediksi; jangan digabung ke statistik pintu lain."}


def occupancy_mae(events: list[dict], gt: list[dict], room_of_door: dict[str, str], initial: dict[str, int], t_end: float, step: float = 30.0) -> dict[str, Any]:
    """MAE okupansi per interval waktu, memakai okupansi awal yang SAMA untuk prediksi dan GT."""
    out: dict[str, Any] = {}
    for room in sorted(set(room_of_door.values())):
        ds = [d for d, r in room_of_door.items() if r == room]
        ev = sorted([(e["timestamp_video_sec"], 1 if e["direction"] == "IN" else -1) for e in events if e["door_id"] in ds and e["event_status"] == "CONFIRMED" and e["direction"] in ("IN", "OUT")])
        gg = sorted([(g["t"], 1 if g["dir"] == "IN" else -1) for g in gt if g["door_id"] in ds and g["dir"] in ("IN", "OUT")])
        errs, t = [], 0.0
        while t <= t_end:
            p = initial.get(room, 0) + sum(v for ts, v in ev if ts <= t)
            q = initial.get(room, 0) + sum(v for ts, v in gg if ts <= t)
            errs.append(abs(p - q)); t += step
        out[room] = {"mae": sum(errs) / len(errs), "accuracy_exact": sum(1 for e in errs if e == 0) / len(errs), "n_intervals": len(errs)}
    return out

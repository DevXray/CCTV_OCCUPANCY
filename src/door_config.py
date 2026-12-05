"""Skema, validasi, dan render preview geometri pintu (configs/doors.json).

Semua koordinat dalam piksel video ASLI (mis. 854x480). Tidak ada koordinat pintu di source code.
Aturan keselamatan:
  - Pintu hanya boleh `enabled` bila `validated` DAN geometri lengkap (threshold_line + corridor_zone + inside_zone).
  - `validated` hanya diubah oleh tindakan eksplisit pengguna (annotator), tidak pernah otomatis.
Arah: IN = koridor -> ambang -> inside; OUT = kebalikannya.
"""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

VISIBILITY = ("full", "limited", "partial_occlusion")
# full              : pintu dan ambang bawahnya terlihat utuh
# limited           : daun pintu jelas, tetapi sebagian ambang di luar frame atau sangat kecil di citra
# partial_occlusion : sebagian pintu tertutup perabot (mis. lemari)
DOOR_IDS = ("D1", "D2", "D3", "D4")
Point = list[float]


@dataclass
class Door:
    door_id: str
    room_id: str
    visibility: str = "full"
    enabled: bool = False
    threshold_line: list[Point] | None = None
    corridor_zone: list[Point] | None = None
    inside_zone: list[Point] | None = None
    room_name: str | None = None          # pemetaan nama kamar: manual oleh pengguna
    validated: bool = False               # hanya diubah oleh pengguna
    validated_at: str | None = None       # waktu pengguna menyatakan geometri benar
    geometry_source: str = "none"         # none | candidate_visual_inspection | annotator
    notes: list[str] = field(default_factory=list)

    def geometry_complete(self) -> bool:
        return self.threshold_line is not None and self.corridor_zone is not None and self.inside_zone is not None


@dataclass
class DoorsConfig:
    source_video: str
    frame_width: int
    frame_height: int
    reference_frame_index: int
    doors: list[Door]
    unassigned_structures: list[dict[str, Any]] = field(default_factory=list)
    version: int = 1
    notes: list[str] = field(default_factory=list)

    def door(self, door_id: str) -> Door:
        for d in self.doors:
            if d.door_id == door_id:
                return d
        raise KeyError(door_id)


# ------------------------------------------------------------------ I/O
def load_doors(path: str | Path) -> DoorsConfig:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"doors.json tidak ditemukan: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        doors = [Door(**d) for d in raw["doors"]]
        return DoorsConfig(
            source_video=raw["source_video"], frame_width=int(raw["frame_width"]), frame_height=int(raw["frame_height"]),
            reference_frame_index=int(raw["reference_frame_index"]), doors=doors,
            unassigned_structures=raw.get("unassigned_structures", []), version=int(raw.get("version", 1)),
            notes=list(raw.get("notes", [])))
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as e:
        raise ValueError(f"doors.json tidak valid ({p}): {e}") from e


def save_doors(cfg: DoorsConfig, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")


def scale_doors_to_frame(cfg: DoorsConfig, width: int, height: int, source_video: str | None = None) -> DoorsConfig:
    """Return a proportionally scaled copy of a door config for the same camera view."""
    if width <= 0 or height <= 0:
        raise ValueError("ukuran frame harus positif")
    out = deepcopy(cfg)
    sx, sy = width / cfg.frame_width, height / cfg.frame_height
    for door in out.doors:
        for field_name in ("threshold_line", "corridor_zone", "inside_zone"):
            points = getattr(door, field_name)
            if points is not None:
                setattr(door, field_name, [[x * sx, y * sy] for x, y in points])
    out.frame_width, out.frame_height = width, height
    if source_video is not None:
        out.source_video = source_video
    return out


def new_empty_config(source_video: str, w: int, h: int, ref_frame: int) -> DoorsConfig:
    """Konfigurasi awal: empat pintu, semua nonaktif, tanpa geometri, tanpa pemetaan nama kamar."""
    doors = [Door(door_id=f"D{i}", room_id=f"ROOM_{i:02d}") for i in range(1, 5)]
    return DoorsConfig(source_video, w, h, ref_frame, doors)


# ------------------------------------------------------------------ geometri
def polygon_area(pts: list[Point]) -> float:
    a = np.asarray(pts, dtype=np.float64)
    x, y = a[:, 0], a[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)


def _ccw(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(p1, p2, p3, p4) -> bool:
    d1, d2, d3, d4 = _ccw(p3, p4, p1), _ccw(p3, p4, p2), _ccw(p1, p2, p3), _ccw(p1, p2, p4)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def polygon_self_intersects(pts: list[Point]) -> bool:
    n = len(pts)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # sisi bertetangga
            if _segments_cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                return True
    return False


def _mask(pts: list[Point], w: int, h: int) -> np.ndarray:
    m = np.zeros((h, w), np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(pts)).astype(np.int32)], 1)
    return m


def point_in_polygon(pt: tuple[float, float], pts: list[Point]) -> bool:
    c = np.round(np.asarray(pts, dtype=np.float32)).astype(np.int32).reshape(-1, 1, 2)
    return cv2.pointPolygonTest(c, (float(pt[0]), float(pt[1])), False) >= 0


def dist_to_polygon(pt: tuple[float, float], pts: list[Point]) -> float:
    c = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
    return abs(float(cv2.pointPolygonTest(c, (float(pt[0]), float(pt[1])), True)))


def side_of_line(pt: tuple[float, float], line: list[Point]) -> float:
    """Tanda posisi relatif terhadap garis (positif/negatif = dua sisi berbeda; 0 = tepat di garis)."""
    (x1, y1), (x2, y2) = line
    return (x2 - x1) * (pt[1] - y1) - (y2 - y1) * (pt[0] - x1)


# ------------------------------------------------------------------ validasi
@dataclass
class Issue:
    level: str  # ERROR | WARN
    door_id: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.door_id}: {self.message}"


def validate(cfg: DoorsConfig, line_zone_tol_px: float = 15.0, max_zone_overlap: float = 0.2) -> list[Issue]:
    out: list[Issue] = []
    w, h = cfg.frame_width, cfg.frame_height
    ids = [d.door_id for d in cfg.doors]
    if len(set(ids)) != len(ids):
        out.append(Issue("ERROR", "-", f"door_id ganda: {ids}"))
    if sorted(ids) != sorted(DOOR_IDS):
        out.append(Issue("WARN", "-", f"proyek ini memakai tepat {DOOR_IDS}; ditemukan {ids}"))
    if len({d.room_id for d in cfg.doors}) != len(cfg.doors):
        out.append(Issue("ERROR", "-", "room_id ganda"))

    def inb(pts: list[Point]) -> bool:
        return all(0 <= x <= w and 0 <= y <= h for x, y in pts)

    for d in cfg.doors:
        if d.visibility not in VISIBILITY:
            out.append(Issue("ERROR", d.door_id, f"visibility '{d.visibility}' tidak dikenal {VISIBILITY}"))
        if d.threshold_line is not None:
            tl = d.threshold_line
            if len(tl) != 2:
                out.append(Issue("ERROR", d.door_id, "threshold_line harus tepat 2 titik"))
            else:
                if not inb(tl):
                    out.append(Issue("ERROR", d.door_id, "threshold_line di luar frame"))
                if np.hypot(tl[1][0] - tl[0][0], tl[1][1] - tl[0][1]) < 5:
                    out.append(Issue("ERROR", d.door_id, "threshold_line terlalu pendek (<5 px)"))
        for name in ("corridor_zone", "inside_zone"):
            z = getattr(d, name)
            if z is None:
                continue
            if len(z) < 3:
                out.append(Issue("ERROR", d.door_id, f"{name} butuh >= 3 titik"))
                continue
            if not inb(z):
                out.append(Issue("ERROR", d.door_id, f"{name} memiliki titik di luar frame"))
            if polygon_area(z) < 50:
                out.append(Issue("ERROR", d.door_id, f"{name} luasnya hampir nol"))
            if polygon_self_intersects(z):
                out.append(Issue("ERROR", d.door_id, f"{name} berpotongan sendiri"))
        if d.corridor_zone and d.inside_zone and len(d.corridor_zone) >= 3 and len(d.inside_zone) >= 3:
            a, b = _mask(d.corridor_zone, w, h), _mask(d.inside_zone, w, h)
            ov = float((a & b).sum()) / max(1.0, float(min(a.sum(), b.sum())))
            if ov > max_zone_overlap:
                out.append(Issue("WARN", d.door_id, f"corridor_zone dan inside_zone tumpang tindih {ov:.0%}"))
        if d.threshold_line and len(d.threshold_line) == 2:
            for name in ("corridor_zone", "inside_zone"):
                z = getattr(d, name)
                if z and len(z) >= 3:
                    dmin = min(dist_to_polygon(tuple(p), z) for p in d.threshold_line)
                    if dmin > line_zone_tol_px:
                        out.append(Issue("WARN", d.door_id, f"threshold_line jauh dari {name} (>{line_zone_tol_px:.0f} px)"))
        if d.enabled and not d.validated:
            out.append(Issue("ERROR", d.door_id, "enabled=true tetapi validated=false"))
        if d.enabled and not d.geometry_complete():
            out.append(Issue("ERROR", d.door_id, "enabled=true tetapi geometri belum lengkap (threshold_line, corridor_zone, inside_zone)"))
        if d.validated and not d.geometry_complete():
            out.append(Issue("ERROR", d.door_id, "validated=true tetapi geometri belum lengkap"))
        if d.visibility == "partial_occlusion" and d.enabled:
            out.append(Issue("WARN", d.door_id, "pintu partial_occlusion diaktifkan: laporkan hasilnya TERPISAH dari pintu lain"))
    return out


# ------------------------------------------------------------------ preview
_COLORS = {"D1": (60, 180, 255), "D2": (80, 220, 80), "D3": (255, 160, 60), "D4": (200, 90, 255)}  # BGR


def _poly(img: np.ndarray, pts: list[Point], color, alpha: float) -> None:
    ov = img.copy()
    cv2.fillPoly(ov, [np.round(np.asarray(pts)).astype(np.int32)], color)
    cv2.addWeighted(ov, alpha, img, 1 - alpha, 0, dst=img)
    cv2.polylines(img, [np.round(np.asarray(pts)).astype(np.int32)], True, color, 1, cv2.LINE_AA)


def render_preview(frame: np.ndarray, cfg: DoorsConfig, scale: float = 2.0) -> np.ndarray:
    """Gambar seluruh geometri di atas frame. Ukuran dalam koordinat asli; hasil di-scale agar mudah dibaca."""
    img = frame.copy()
    for s in cfg.unassigned_structures:  # struktur mirip pintu yang BELUM dipetakan: abu-abu
        if s.get("polygon"):
            bad = "BUKAN" in s.get("label", "")
            col = (60, 60, 255) if bad else (235, 235, 235)  # merah = dikoreksi bukan pintu; putih = kandidat belum dipetakan
            cv2.polylines(img, [np.round(np.asarray(s["polygon"])).astype(np.int32)], True, col, 2, cv2.LINE_AA)
            x, y = s["polygon"][0]
            lab = s.get("label", "?")
            cv2.putText(img, lab, (int(x) + 3, int(y) + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(img, lab, (int(x) + 3, int(y) + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1, cv2.LINE_AA)
    for d in cfg.doors:
        c = _COLORS.get(d.door_id, (0, 255, 255))
        if d.inside_zone:
            _poly(img, d.inside_zone, c, 0.30)
        if d.corridor_zone:
            _poly(img, d.corridor_zone, (255, 255, 255), 0.18)
            cv2.polylines(img, [np.round(np.asarray(d.corridor_zone)).astype(np.int32)], True, c, 1, cv2.LINE_AA)
        if d.threshold_line:
            p1, p2 = [tuple(int(round(v)) for v in p) for p in d.threshold_line]
            cv2.line(img, p1, p2, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.line(img, p1, p2, c, 2, cv2.LINE_AA)
            if d.corridor_zone and d.inside_zone:  # panah arah IN: pusat koridor -> pusat inside
                ca = np.asarray(d.corridor_zone).mean(0)
                ia = np.asarray(d.inside_zone).mean(0)
                mid = (np.asarray(d.threshold_line[0]) + np.asarray(d.threshold_line[1])) / 2
                v = ia - ca
                v = v / (np.linalg.norm(v) + 1e-9)
                cv2.arrowedLine(img, tuple((mid - v * 14).astype(int)), tuple((mid + v * 14).astype(int)), (0, 0, 255), 2, cv2.LINE_AA, tipLength=0.4)
        anchor = None
        for z in (d.inside_zone, d.corridor_zone, d.threshold_line):
            if z:
                anchor = np.asarray(z).mean(0)
                break
        if anchor is not None:
            tag = f"{d.door_id} {d.visibility}" + ("" if d.enabled else " OFF") + ("" if d.validated else " ?")
            x, y = int(anchor[0]), int(anchor[1])
            cv2.putText(img, tag, (x - 30, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(img, tag, (x - 30, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, c, 1, cv2.LINE_AA)
    big = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    n_ok = sum(d.validated for d in cfg.doors)
    cv2.putText(big, f"referensi f={cfg.reference_frame_index} | tervalidasi pengguna: {n_ok}/4 | '?'=belum tervalidasi, OFF=nonaktif",
                (8, big.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
    return big

"""State machine perlintasan satu track terhadap satu pintu (tidak ada identitas, hanya Local Track ID).

State per observasi: CORRIDOR, APPROACHING_DOOR, THRESHOLD, INSIDE, OUTSIDE (di luar wilayah gerbang pintu).
Arah: IN = koridor -> ambang -> inside; OUT = kebalikannya (konvensi door_config).
Peristiwa TERKONFIRMASI hanya bila sisi asal dan sisi tujuan masing-masing punya observasi cukup. Jika track hilang
sebelum terkonfirmasi, hasilnya UNCERTAIN (dengan direction_hint) dan TIDAK mengubah okupansi.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from src.door_config import Door, point_in_polygon

CORRIDOR, APPROACH, THRESHOLD, INSIDE, OUTSIDE = "CORRIDOR", "APPROACHING_DOOR", "THRESHOLD", "INSIDE", "OUTSIDE"


@dataclass
class DoorGeometry:
    door: Door
    a: np.ndarray
    b: np.ndarray
    normal: np.ndarray      # satuan, menunjuk ke sisi KORIDOR
    length: float

    @classmethod
    def build(cls, door: Door) -> "DoorGeometry":
        if not (door.enabled and door.validated and door.geometry_complete()):
            raise ValueError(f"{door.door_id}: pintu belum enabled+validated+lengkap")
        a, b = (np.asarray(p, float) for p in door.threshold_line)
        d = b - a
        n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
        cen = np.asarray(door.corridor_zone, float).mean(0)
        if np.dot(cen - a, n) < 0:
            n = -n
        return cls(door, a, b, n, float(np.linalg.norm(d)))

    def signed_dist(self, p) -> float:
        return float(np.dot(np.asarray(p, float) - self.a, self.normal))

    def lateral_t(self, p) -> float:
        d = self.b - self.a
        return float(np.dot(np.asarray(p, float) - self.a, d) / np.dot(d, d))

    def inside_dist(self, p) -> float:
        c = np.round(np.asarray(self.door.inside_zone, np.float32)).astype(np.int32).reshape(-1, 1, 2)
        return float(cv2.pointPolygonTest(c, (float(p[0]), float(p[1])), True))  # >=0 di dalam

    def classify(self, p, cfg: dict) -> str:
        s, t = self.signed_dist(p), self.lateral_t(p)
        margin_t = cfg["line_margin_px"] / max(self.length, 1e-6)
        within_line = -margin_t <= t <= 1 + margin_t
        if abs(s) <= cfg["threshold_tol_px"] and within_line:
            return THRESHOLD
        if s > cfg["threshold_tol_px"]:
            if point_in_polygon(p, self.door.corridor_zone):
                return APPROACH if s <= cfg["approach_px"] else CORRIDOR
            return OUTSIDE
        if s < -cfg["threshold_tol_px"] and self.inside_dist(p) >= -cfg["inside_margin_px"]:
            return INSIDE
        return OUTSIDE


@dataclass
class Obs:
    frame: int
    p: tuple[float, float]
    conf: float
    clipped: bool
    state: str


@dataclass
class RawEvent:
    door_id: str
    track_id: int
    direction: str          # IN | OUT | UNCERTAIN | NO_CROSSING
    hint: str | None        # arah dugaan untuk UNCERTAIN
    reason: str
    frame: int
    n_before: int
    n_after: int
    conf: float
    clipped: bool


def _side(state: str) -> str | None:
    return {CORRIDOR: "C", APPROACH: "C", INSIDE: "I"}.get(state)


def run_machine(geom: DoorGeometry, track_id: int, obs: list[Obs], cfg: dict) -> list[RawEvent]:
    """Proses satu track terurut waktu. Mengembalikan 0..n event (satu per perlintasan yang diselesaikan)."""
    # lintasan dipecah pada celah observasi besar (tracker kehilangan objek lama)
    segs: list[list[Obs]] = []
    for o in obs:
        if not segs or o.frame - segs[-1][-1].frame > cfg["max_gap_frames"]:
            segs.append([])
        segs[-1].append(o)
    out: list[RawEvent] = []
    for seg in segs:
        out += _segment_events(geom, track_id, seg, cfg)
    return out


def _segment_events(geom: DoorGeometry, tid: int, seg: list[Obs], cfg: dict) -> list[RawEvent]:
    did, mb, ma = geom.door.door_id, cfg["min_obs_before"], cfg["min_obs_after"]
    gated = [o for o in seg if o.state != OUTSIDE]
    # runs sisi C / I (THRESHOLD diabaikan: hanya zona penyangga, bukan sisi)
    runs: list[list] = []  # [side, [obs...]]
    for o in gated:
        sd = _side(o.state)
        if sd is None:
            continue
        if runs and runs[-1][0] == sd:
            runs[-1][1].append(o)
        else:
            runs.append([sd, [o]])
    events: list[RawEvent] = []
    if len(runs) >= 2:
        # perlintasan = pergantian run; terkonfirmasi bila kedua run cukup panjang
        for i in range(len(runs) - 1):
            (s1, o1), (s2, o2) = runs[i], runs[i + 1]
            direction = "IN" if (s1, s2) == ("C", "I") else "OUT"
            mid = o2[0]
            conf = float(np.mean([x.conf for x in o1[-3:] + o2[:3]]))
            clipped = any(x.clipped for x in o1[-2:] + o2[:2])
            ok = len(o1) >= mb and len(o2) >= ma
            # perlintasan pertama tanpa 'sebelum' yang cukup / terakhir tanpa 'sesudah' yang cukup -> tidak pasti
            if ok:
                events.append(RawEvent(did, tid, direction, None, "terkonfirmasi", mid.frame, len(o1), len(o2), conf, clipped))
            else:
                why = "muncul_di_dekat_ambang" if len(o1) < mb else "hilang_setelah_menyeberang"
                events.append(RawEvent(did, tid, "UNCERTAIN", direction, why, mid.frame, len(o1), len(o2), conf, clipped))
        return events
    # tidak ada pergantian sisi: track mungkin hilang/muncul tepat di ambang -> UNCERTAIN; atau hanya melintas -> NO_CROSSING
    if gated and runs:
        touched = [o for o in gated if o.state in (THRESHOLD, APPROACH)]
        corr_obs = [o for o in seg if point_in_polygon(o.p, geom.door.corridor_zone)]
        side0 = runs[0][0]
        infer = did in cfg.get("infer_at_threshold_doors", [])
        conf_t = float(np.mean([x.conf for x in touched])) if touched else float(np.mean([x.conf for x in gated]))
        if side0 == "C" and seg[-1].state == THRESHOLD:
            # menghilang tepat di ambang setelah mendekat dari koridor
            if infer and len(runs[0][1]) >= mb:
                events.append(RawEvent(did, tid, "IN", None, "inferensi_menghilang_di_ambang", seg[-1].frame, len(runs[0][1]), 0, conf_t, seg[-1].clipped))
            else:
                events.append(RawEvent(did, tid, "UNCERTAIN", "IN", "hilang_di_ambang_tanpa_menyeberang", seg[-1].frame,
                                       len(runs[0][1]), 0, conf_t, seg[-1].clipped))
        elif side0 == "C" and seg[0].state == THRESHOLD:
            # muncul tepat di ambang lalu berjalan ke koridor
            if infer and len(runs[0][1]) >= ma:
                events.append(RawEvent(did, tid, "OUT", None, "inferensi_muncul_di_ambang", seg[0].frame, 0, len(runs[0][1]), conf_t, seg[0].clipped))
            else:
                events.append(RawEvent(did, tid, "UNCERTAIN", "OUT", "muncul_di_ambang_tanpa_menyeberang", seg[0].frame, 0, len(runs[0][1]), conf_t, seg[0].clipped))
        elif side0 == "I" and seg[0].state == THRESHOLD:
            events.append(RawEvent(did, tid, "UNCERTAIN", "OUT", "muncul_di_ambang_tanpa_menyeberang", seg[0].frame,
                                   0, len(runs[0][1]), conf_t, seg[0].clipped))
        elif len(corr_obs) >= cfg["min_corridor_obs_no_crossing"] and not any(o.state in (THRESHOLD, INSIDE) for o in gated):
            events.append(RawEvent(did, tid, "NO_CROSSING", None, "melintas_di_koridor_tanpa_menyentuh_ambang", corr_obs[0].frame,
                                   len(corr_obs), 0, float(np.mean([x.conf for x in corr_obs])), False))
    return events

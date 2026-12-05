"""ByteTrack (implementasi sendiri) untuk deteksi manusia tersimpan -> Local Tracking ID.

Bukan pembungkus Ultralytics: algoritma mengikuti makalah ByteTrack (Zhang dkk. 2022):
Kalman filter (cx, cy, aspek, tinggi + kecepatan), asosiasi dua tahap (deteksi skor tinggi lalu rendah),
track 'unconfirmed' hanya cocok dengan deteksi tinggi. Belum diverifikasi terhadap implementasi resmi;
hasilnya HANYA dipakai bersama bukti visual/GT. Tidak ada identitas global: ID hanya lokal per sesi.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

NEW, TRACKED, LOST = 0, 1, 2


def _xyxy_to_xyah(b: np.ndarray) -> np.ndarray:
    w, h = b[2] - b[0], b[3] - b[1]
    return np.array([b[0] + w / 2, b[1] + h / 2, w / max(h, 1e-6), h], dtype=np.float64)


def _xyah_to_xyxy(x: np.ndarray) -> np.ndarray:
    w = x[2] * x[3]
    return np.array([x[0] - w / 2, x[1] - x[3] / 2, x[0] + w / 2, x[1] + x[3] / 2])


class Kalman:
    """Kalman filter kecepatan konstan, ruang keadaan 8-D (konfigurasi standar DeepSORT/ByteTrack)."""
    def __init__(self) -> None:
        self.F = np.eye(8)
        for i in range(4):
            self.F[i, 4 + i] = 1.0
        self.H = np.eye(4, 8)
        self.wp, self.wv = 1 / 20, 1 / 160

    def initiate(self, z: np.ndarray):
        mean = np.r_[z, np.zeros(4)]
        h = z[3]
        std = [2 * self.wp * h, 2 * self.wp * h, 1e-2, 2 * self.wp * h, 10 * self.wv * h, 10 * self.wv * h, 1e-5, 10 * self.wv * h]
        return mean, np.diag(np.square(std))

    def predict(self, mean, cov):
        h = mean[3]
        q = np.diag(np.square([self.wp * h, self.wp * h, 1e-2, self.wp * h, self.wv * h, self.wv * h, 1e-5, self.wv * h]))
        return self.F @ mean, self.F @ cov @ self.F.T + q

    def update(self, mean, cov, z):
        h = mean[3]
        r = np.diag(np.square([self.wp * h, self.wp * h, 1e-1, self.wp * h]))
        s = self.H @ cov @ self.H.T + r
        k = np.linalg.solve(s, self.H @ cov).T
        return mean + k @ (z - self.H @ mean), cov - k @ s @ k.T


_KF = Kalman()


@dataclass
class Track:
    tid: int
    box: np.ndarray        # xyxy observasi terakhir
    score: float
    mean: np.ndarray
    cov: np.ndarray
    state: int
    start_frame: int
    last_frame: int
    n_obs: int = 1
    activated: bool = False

    def predict(self) -> None:
        m = self.mean.copy()
        if self.state != TRACKED:
            m[7] = 0  # standar ByteTrack: jangan ekstrapolasi tinggi saat lost
        self.mean, self.cov = _KF.predict(m, self.cov)

    @property
    def pred_box(self) -> np.ndarray:
        return _xyah_to_xyxy(self.mean[:4])

    def update(self, box: np.ndarray, score: float, frame: int) -> None:
        self.mean, self.cov = _KF.update(self.mean, self.cov, _xyxy_to_xyah(box))
        self.box, self.score, self.last_frame, self.state, self.activated = box, score, frame, TRACKED, True
        self.n_obs += 1


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); bb = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(aa[:, None] + bb[None, :] - inter, 1e-9)


def associate(tracks: list[Track], boxes: np.ndarray, thresh: float):
    if not tracks or len(boxes) == 0:
        return [], list(range(len(tracks))), list(range(len(boxes)))
    cost = 1.0 - iou_matrix(np.array([t.pred_box for t in tracks]), boxes)
    r, c = linear_sum_assignment(cost)
    m = [(i, j) for i, j in zip(r, c) if cost[i, j] <= thresh]
    mi, mj = {i for i, _ in m}, {j for _, j in m}
    return m, [i for i in range(len(tracks)) if i not in mi], [j for j in range(len(boxes)) if j not in mj]


class ByteTracker:
    def __init__(self, cfg: dict) -> None:
        self.c = cfg
        self.tracked: list[Track] = []
        self.lost: list[Track] = []
        self.next_id = 1

    def update(self, frame: int, boxes: np.ndarray, scores: np.ndarray) -> list[Track]:
        """Satu frame. Mengembalikan track yang DIAMATI (cocok dengan deteksi) pada frame ini."""
        c = self.c
        hi = scores >= c["track_high_thresh"]
        lo = (scores >= c["track_low_thresh"]) & ~hi
        bh, sh, bl, sl = boxes[hi], scores[hi], boxes[lo], scores[lo]
        confirmed = [t for t in self.tracked if t.activated]
        unconf = [t for t in self.tracked if not t.activated]
        pool = confirmed + self.lost
        for t in pool + unconf:
            t.predict()
        observed: list[Track] = []
        # tahap 1: deteksi tinggi vs track terkonfirmasi + lost
        m, u_tr, u_det = associate(pool, bh, c["match_thresh"])
        for i, j in m:
            pool[i].update(bh[j], float(sh[j]), frame); observed.append(pool[i])
        # tahap 2: deteksi rendah vs track yang masih TRACKED tetapi belum cocok
        rem = [pool[i] for i in u_tr if pool[i].state == TRACKED]
        m2, u_tr2, _ = associate(rem, bl, c["low_match_thresh"])
        for i, j in m2:
            rem[i].update(bl[j], float(sl[j]), frame); observed.append(rem[i])
        for i in u_tr2:
            rem[i].state = LOST
        for i in u_tr:  # pool yang sudah lost tetap lost
            if pool[i].state != TRACKED:
                pool[i].state = LOST
        # track unconfirmed vs deteksi tinggi sisa
        rest_boxes = bh[u_det]
        m3, u_un, u_det2 = associate(unconf, rest_boxes, c["unconfirmed_match_thresh"])
        for i, j in m3:
            unconf[i].update(rest_boxes[j], float(sh[u_det[j]]), frame); observed.append(unconf[i])
        removed_unconf = {id(unconf[i]) for i in u_un}
        # track baru
        new_tracks = []
        for j in u_det2:
            k = u_det[j]
            if sh[k] < c["new_track_thresh"]:
                continue
            mean, cov = _KF.initiate(_xyxy_to_xyah(bh[k]))
            t = Track(self.next_id, bh[k].copy(), float(sh[k]), mean, cov, TRACKED, frame, frame, 1, activated=(frame == 0))
            self.next_id += 1
            new_tracks.append(t)
            observed.append(t)
        # perbarui daftar
        alive = [t for t in pool + [x for x in unconf if id(x) not in removed_unconf] if True]
        self.tracked = [t for t in alive if t.state == TRACKED] + new_tracks
        self.lost = [t for t in alive if t.state == LOST and frame - t.last_frame <= c["track_buffer"]]
        return observed


def run_tracking(rows: np.ndarray, n_frames: int, cfg: dict) -> list[dict]:
    """rows: [frame, x1, y1, x2, y2, conf]. Mengembalikan baris observasi per track."""
    order = np.argsort(rows[:, 0], kind="stable")
    rows = rows[order]
    frames = rows[:, 0].astype(int)
    tr = ByteTracker(cfg)
    out: list[dict] = []
    ptr = 0
    for f in range(n_frames):
        e = ptr
        while e < len(rows) and frames[e] == f:
            e += 1
        obs = tr.update(f, rows[ptr:e, 1:5].astype(np.float64), rows[ptr:e, 5].astype(np.float64))
        ptr = e
        for t in obs:
            # ByteTrack: track baru pada frame > 0 aktif pada pengamatan kedua; frame 0 langsung aktif
            if not t.activated and t.n_obs >= 2:
                t.activated = True
            out.append({"frame_idx": f, "track_id": t.tid, "conf": round(t.score, 4),
                        "x1": round(float(t.box[0]), 1), "y1": round(float(t.box[1]), 1),
                        "x2": round(float(t.box[2]), 1), "y2": round(float(t.box[3]), 1)})
    # buang tracklet pendek / tidak pernah terkonfirmasi
    cnt: dict[int, int] = {}
    for r in out:
        cnt[r["track_id"]] = cnt.get(r["track_id"], 0) + 1
    return [r for r in out if cnt[r["track_id"]] >= int(cfg["min_track_len"])]

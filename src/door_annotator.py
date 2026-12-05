"""Annotator geometri pintu (OpenCV, klik mouse). Menulis configs/doors.json.

Logika status (AnnotatorState) dipisah dari GUI sehingga dapat diuji tanpa layar.

Tombol:
  1-4        pilih pintu D1..D4
  l          mode garis ambang (2 klik)
  c          mode corridor_zone (klik titik; Enter atau f = selesai)
  i          mode inside_zone   (klik titik; Enter atau f = selesai)
  klik-kanan / u   batalkan titik terakhir
  x          hapus elemen pada mode aktif untuk pintu terpilih
  v          ganti visibility (full -> limited -> partial_occlusion)
  m          isi nama kamar (diketik di konsol)
  g          NYATAKAN geometri pintu terpilih sudah benar (validated)
  e          aktifkan/nonaktifkan pintu (hanya bila validated)
  a / d      mundur / maju 12 frame        [ / ]   mundur / maju 120 frame
  s          simpan doors.json             h   bantuan        q / Esc   keluar
Mengubah geometri pintu otomatis membatalkan validated dan enabled pintu tersebut.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

import cv2
import numpy as np

from src.door_config import (DOOR_IDS, VISIBILITY, DoorsConfig, Issue, Point, load_doors, new_empty_config,
                             render_preview, save_doors, validate)
from src.video_loader import probe_video

log = logging.getLogger(__name__)

STEP_SMALL, STEP_LARGE = 12, 120
HELP = ("1-4 pilih pintu | l garis | c koridor | i inside | Enter selesai poligon | u undo | x hapus | v visibility | "
        "m nama kamar | g validasi | e aktifkan | a/d +-12f  [/] +-120f | s simpan | q keluar")


class Mode(Enum):
    NONE = "none"
    LINE = "garis ambang"
    CORRIDOR = "corridor_zone"
    INSIDE = "inside_zone"


@dataclass
class AnnotatorState:
    cfg: DoorsConfig
    selected: str = "D1"
    mode: Mode = Mode.NONE
    pending: list[Point] = field(default_factory=list)
    dirty: bool = False
    message: str = ""

    # ------------------------------------------------------------ util
    @property
    def door(self):
        return self.cfg.door(self.selected)

    def _clamp(self, x: float, y: float) -> Point:
        return [float(min(max(x, 0), self.cfg.frame_width)), float(min(max(y, 0), self.cfg.frame_height))]

    def _geometry_changed(self) -> None:
        """Geometri berubah -> validasi pengguna dan status aktif TIDAK boleh terbawa."""
        d = self.door
        d.validated, d.validated_at, d.enabled = False, None, False
        d.geometry_source = "annotator"
        self.dirty = True

    # ------------------------------------------------------------ aksi
    def select(self, door_id: str) -> None:
        if door_id not in DOOR_IDS:
            self.message = f"Pintu tidak dikenal: {door_id}"
            return
        self.selected, self.pending = door_id, []
        self.message = f"Pintu {door_id} dipilih"

    def set_mode(self, mode: Mode) -> None:
        self.mode, self.pending = mode, []
        self.message = f"Mode: {mode.value}" + (" (2 klik)" if mode == Mode.LINE else " (klik titik, Enter = selesai)" if mode != Mode.NONE else "")

    def click(self, x: float, y: float) -> None:
        if self.mode == Mode.NONE:
            self.message = "Pilih mode dulu (l / c / i)"
            return
        self.pending.append(self._clamp(x, y))
        if self.mode == Mode.LINE and len(self.pending) == 2:
            if np.hypot(self.pending[1][0] - self.pending[0][0], self.pending[1][1] - self.pending[0][1]) < 5:
                self.pending = self.pending[:1]
                self.message = "Garis terlalu pendek (<5 px), klik titik kedua lagi"
                return
            self.door.threshold_line = [list(p) for p in self.pending]
            self.pending = []
            self._geometry_changed()
            self.message = f"{self.selected}: garis ambang diset"

    def finish_polygon(self) -> None:
        if self.mode not in (Mode.CORRIDOR, Mode.INSIDE):
            self.message = "Tidak ada poligon yang sedang digambar"
            return
        if len(self.pending) < 3:
            self.message = "Poligon butuh >= 3 titik"
            return
        setattr(self.door, self.mode.value, [list(p) for p in self.pending])
        self.pending = []
        self._geometry_changed()
        issues = [i for i in validate(self.cfg) if i.door_id == self.selected and i.level == "ERROR"]
        self.message = f"{self.selected}: {self.mode.value} diset" + (f" | PERIKSA: {issues[0].message}" if issues else "")

    def undo(self) -> None:
        if self.pending:
            self.pending.pop()
            self.message = "Titik terakhir dibatalkan"
        else:
            self.message = "Tidak ada titik untuk dibatalkan"

    def clear_element(self) -> None:
        if self.mode == Mode.NONE:
            self.message = "Pilih mode dulu (l / c / i)"
            return
        attr = "threshold_line" if self.mode == Mode.LINE else self.mode.value
        if getattr(self.door, attr) is None:
            self.message = f"{attr} sudah kosong"
            return
        setattr(self.door, attr, None)
        self.pending = []
        self._geometry_changed()
        self.message = f"{self.selected}: {attr} dihapus"

    def cycle_visibility(self) -> None:
        d = self.door
        d.visibility = VISIBILITY[(VISIBILITY.index(d.visibility) + 1) % len(VISIBILITY)]
        self.dirty = True
        self.message = f"{d.door_id}: visibility = {d.visibility}"

    def set_room_name(self, name: str) -> None:
        self.door.room_name = name.strip() or None
        self.dirty = True
        self.message = f"{self.selected}: nama kamar = {self.door.room_name}"

    def mark_validated(self) -> None:
        d = self.door
        if not d.geometry_complete():
            self.message = f"{d.door_id}: TIDAK bisa divalidasi, geometri belum lengkap (garis + koridor + inside)"
            return
        errs = [i for i in validate(self.cfg) if i.door_id == d.door_id and i.level == "ERROR"]
        if errs:
            self.message = f"{d.door_id}: TIDAK bisa divalidasi: {errs[0].message}"
            return
        d.validated, d.validated_at = True, datetime.now().isoformat(timespec="seconds")
        self.dirty = True
        self.message = f"{d.door_id}: geometri dinyatakan valid oleh pengguna"

    def toggle_enabled(self) -> None:
        d = self.door
        if not d.enabled and not d.validated:
            self.message = f"{d.door_id}: belum validated, tidak bisa diaktifkan"
            return
        d.enabled = not d.enabled
        self.dirty = True
        self.message = f"{d.door_id}: enabled = {d.enabled}" + (
            " (partial_occlusion: laporkan TERPISAH)" if d.enabled and d.visibility == "partial_occlusion" else "")

    def issues(self) -> list[Issue]:
        return validate(self.cfg)

    # ------------------------------------------------------------ tombol
    def key(self, k: int) -> str | None:
        """Proses kode tombol. Return aksi untuk loop GUI: 'save', 'quit', 'help', 'name', 'seek:<delta>' atau None."""
        ch = chr(k) if 0 <= k < 256 else ""
        if ch in "1234" and ch:
            self.select(f"D{ch}")
        elif ch == "l":
            self.set_mode(Mode.LINE)
        elif ch == "c":
            self.set_mode(Mode.CORRIDOR)
        elif ch == "i":
            self.set_mode(Mode.INSIDE)
        elif k in (13, 10) or ch == "f":
            self.finish_polygon()
        elif ch == "u":
            self.undo()
        elif ch == "x":
            self.clear_element()
        elif ch == "v":
            self.cycle_visibility()
        elif ch == "g":
            self.mark_validated()
        elif ch == "e":
            self.toggle_enabled()
        elif ch == "m":
            return "name"
        elif ch == "s":
            return "save"
        elif ch == "h":
            return "help"
        elif k == 27 or ch == "q":
            return "quit"
        elif ch == "a":
            return f"seek:-{STEP_SMALL}"
        elif ch == "d":
            return f"seek:{STEP_SMALL}"
        elif ch == "[":
            return f"seek:-{STEP_LARGE}"
        elif ch == "]":
            return f"seek:{STEP_LARGE}"
        return None


# ---------------------------------------------------------------- sumber frame
class FrameSource:
    """Frame EXACT via dekode sekuensial. Maju murah; mundur membuka ulang video (lebih lambat)."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self.n = probe_video(path).frame_count
        self._open()

    def _open(self) -> None:
        self.cap = cv2.VideoCapture(self.path)
        if not self.cap.isOpened():
            raise RuntimeError(f"Gagal membuka video: {self.path}")
        self.pos, self.last = -1, None

    def get(self, idx: int) -> tuple[int, np.ndarray]:
        idx = int(min(max(idx, 0), self.n - 1))
        if idx == self.pos and self.last is not None:
            return idx, self.last
        if idx < self.pos:
            self.cap.release()
            self._open()
        while self.pos < idx - 1:
            if not self.cap.grab():
                raise IndexError(f"Video berakhir sebelum frame {idx}")
            self.pos += 1
        ok, frame = self.cap.read()
        if not ok:
            raise IndexError(f"Gagal membaca frame {idx}")
        self.pos, self.last = idx, frame
        return idx, frame

    def close(self) -> None:
        self.cap.release()


# ---------------------------------------------------------------- GUI
def _draw_overlay(base: np.ndarray, st: AnnotatorState, scale: float, frame_idx: int) -> np.ndarray:
    img = base.copy()
    for i, p in enumerate(st.pending):
        c = (int(p[0] * scale), int(p[1] * scale))
        cv2.circle(img, c, 4, (0, 0, 255), -1)
        if i:
            q = st.pending[i - 1]
            cv2.line(img, (int(q[0] * scale), int(q[1] * scale)), c, (0, 0, 255), 1, cv2.LINE_AA)
    bar = np.zeros((58, img.shape[1], 3), np.uint8)
    d = st.door
    l1 = f"f={frame_idx}  pintu={d.door_id} [{d.visibility}] enabled={d.enabled} validated={d.validated}  mode={st.mode.value}  {'*BELUM DISIMPAN*' if st.dirty else ''}"
    cv2.putText(bar, l1, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(bar, st.message[:140], (6, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(bar, "h = bantuan", (6, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (160, 160, 160), 1, cv2.LINE_AA)
    return np.vstack([img, bar])


def load_or_create(doors_path: str | Path, video: str | Path, ref_frame: int, reset: bool = False) -> DoorsConfig:
    info = probe_video(video)
    p = Path(doors_path)
    if reset and p.is_file():
        bak = p.with_suffix(f".bak_{datetime.now():%Y%m%d_%H%M%S}.json")
        p.rename(bak)
        log.warning("doors.json lama dipindahkan ke %s", bak)
    if p.is_file():
        cfg = load_doors(p)
        if (cfg.frame_width, cfg.frame_height) != (info.width, info.height):
            raise ValueError(f"Ukuran frame doors.json {cfg.frame_width}x{cfg.frame_height} != video {info.width}x{info.height}")
        return cfg
    return new_empty_config(str(video), info.width, info.height, ref_frame)


def run_annotator(video: str | Path, doors_path: str | Path, frame_index: int, scale: float = 2.0,
                  reset: bool = False) -> None:
    cfg = load_or_create(doors_path, video, frame_index, reset)
    st = AnnotatorState(cfg)
    try:
        cv2.namedWindow("door_annotator", cv2.WINDOW_AUTOSIZE)
    except cv2.error as e:
        raise RuntimeError("OpenCV GUI tidak tersedia (mungkin terpasang 'opencv-python-headless'). "
                           "Pasang 'opencv-python' biasa untuk annotator interaktif. Preview tanpa GUI: --stage preview-doors") from e
    src = FrameSource(video)
    idx, frame = src.get(frame_index if frame_index >= 0 else cfg.reference_frame_index)

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            st.click(x / scale, y / scale)
        elif event == cv2.EVENT_RBUTTONDOWN:
            st.undo()

    cv2.setMouseCallback("door_annotator", on_mouse)
    try:
        while True:
            cfg.reference_frame_index = idx
            view = _draw_overlay(render_preview(frame, cfg, scale), st, scale, idx)
            cv2.imshow("door_annotator", view)
            k = cv2.waitKey(30) & 0xFF
            if k == 255:
                continue
            act = st.key(k)
            if act == "save":
                errs = [i for i in st.issues() if i.level == "ERROR"]
                if errs:
                    st.message = f"TIDAK disimpan: {errs[0]}"
                else:
                    save_doors(cfg, doors_path)
                    st.dirty = False
                    warns = [str(i) for i in st.issues() if i.level == "WARN"]
                    st.message = f"Tersimpan: {doors_path}" + (f" | {len(warns)} peringatan" if warns else "")
            elif act == "help":
                print(__doc__)
            elif act == "name":
                st.set_room_name(input(f"Nama kamar untuk {st.selected} (kosong = hapus): "))
            elif act and act.startswith("seek:"):
                idx, frame = src.get(idx + int(act.split(":")[1]))
            elif act == "quit":
                if st.dirty and input("Ada perubahan belum disimpan. Keluar tanpa menyimpan? (y/N) ").strip().lower() != "y":
                    continue
                break
    finally:
        src.close()
        cv2.destroyAllWindows()

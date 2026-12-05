"""Pembacaan video: probe metadata dan iterasi frame sekuensial (tanpa memuat semua frame ke RAM)."""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Iterable, Iterator

import cv2
import numpy as np

VIDEO_EXTS = {".mp4", ".avi", ".mkv", ".mov"}


@dataclass(frozen=True)
class VideoInfo:
    path: str
    video_id: str
    width: int
    height: int
    fps: float
    frame_count: int  # dari header container; bisa meleset pada file tertentu

    @property
    def duration_sec(self) -> float:
        return self.frame_count / self.fps if self.fps > 0 else 0.0


def sanitize_id(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "video"


def probe_video(path: str | Path) -> VideoInfo:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Video tidak ditemukan: {p}")
    cap = cv2.VideoCapture(str(p))
    try:
        if not cap.isOpened():
            raise RuntimeError(f"OpenCV gagal membuka video (codec tidak didukung?): {p}")
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        cap.release()
    if not math.isfinite(fps) or fps <= 0:
        raise RuntimeError(f"FPS tidak valid ({fps}) pada {p}")
    if w <= 0 or h <= 0 or n <= 0:
        raise RuntimeError(f"Metadata video tidak valid (w={w}, h={h}, frames={n}) pada {p}")
    return VideoInfo(str(p), sanitize_id(p.stem), w, h, fps, n)


def iter_frames(
    path: str | Path, start: int = 0, end: int | None = None, stride: int = 1
) -> Iterator[tuple[int, np.ndarray]]:
    """Yield (frame_idx, frame BGR).

    Dekode sekuensial agar indeks frame EXACT (seek H.264 lewat CAP_PROP_POS_FRAMES
    tidak presisi). Frame yang dilewati hanya di-grab, tidak di-retrieve.
    """
    if stride < 1:
        raise ValueError("stride harus >= 1")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV gagal membuka video: {path}")
    try:
        idx = 0
        while end is None or idx <= end:
            if not cap.grab():
                break
            if idx >= start and (idx - start) % stride == 0:
                ok, frame = cap.retrieve()
                if ok:
                    yield idx, frame
            idx += 1
    finally:
        cap.release()


def batched(it: Iterable, n: int) -> Iterator[list]:
    it = iter(it)
    while chunk := list(islice(it, n)):
        yield chunk


def list_video_files(folder: str | Path) -> list[Path]:
    f = Path(folder)
    if not f.is_dir():
        raise NotADirectoryError(f"Folder tidak ditemukan: {f}")
    return sorted(p for p in f.iterdir() if p.suffix.lower() in VIDEO_EXTS)


def file_fingerprint(path: str | Path) -> str:
    """Sidik jari stabil lintas mesin/ekstrak zip: nama + ukuran + hash 64 KB awal & akhir (tanpa mtime)."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha1()
    with p.open("rb") as f:
        h.update(f.read(65536))
        if size > 131072:
            f.seek(-65536, 2)
            h.update(f.read(65536))
    return f"{p.name}|{size}|{h.hexdigest()[:12]}"


def read_frame_exact(path: str | Path, index: int) -> np.ndarray:
    """Frame ke-`index` secara EXACT lewat dekode sekuensial (CAP_PROP_POS_FRAMES tidak presisi untuk H.264)."""
    if index < 0:
        raise ValueError("index frame tidak boleh negatif")
    for i, frame in iter_frames(path, start=index, end=index):
        return frame
    raise IndexError(f"Frame {index} tidak ada di {path}")

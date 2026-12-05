"""Person detection YOLO26 (Ultralytics, pretrained COCO). Modul terpisah dari tracker."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Detection:
    x1: float
    y1: float
    x2: float
    y2: float
    conf: float


def resolve_device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import torch
        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


class PersonDetector:
    def __init__(self, weights: str, models_dir: str | Path = "models/detector", conf: float = 0.10,
                 imgsz: int = 640, device: str = "auto", class_id: int = 0) -> None:
        from ultralytics import YOLO

        self.conf, self.imgsz, self.cls = conf, imgsz, class_id
        self.device = resolve_device(device)
        w = Path(weights)
        explicit = w.parent != Path(".")
        target = w if explicit else Path(models_dir) / w.name
        if explicit and not target.is_file():
            raise FileNotFoundError(f"Bobot detektor tidak ditemukan: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.model = YOLO(str(target))  # nama resmi yang belum ada diunduh ke path ini
        except Exception as e:
            raise RuntimeError(f"Gagal memuat bobot '{target}': {e}\nUnduh manual {w.name} dari rilis Ultralytics "
                               f"(github.com/ultralytics/assets/releases) ke {target}.") from e
        self.weights_name = target.name
        log.info("Detektor %s | device=%s | imgsz=%d | conf=%.2f", self.weights_name, self.device, imgsz, conf)

    def detect_batch(self, frames: list[np.ndarray]) -> tuple[list[list[Detection]], list[dict[str, float]]]:
        """frames: list BGR. Return (deteksi per frame, kecepatan ms per frame: preprocess/inference/postprocess)."""
        results = self.model.predict(frames, classes=[self.cls], conf=self.conf, imgsz=self.imgsz,
                                     device=self.device, verbose=False)
        dets, speeds = [], []
        for r in results:
            xyxy, conf = r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()
            dets.append([Detection(*map(float, b), float(c)) for b, c in zip(xyxy, conf)])
            speeds.append({k: float(v) for k, v in r.speed.items()})
        return dets, speeds

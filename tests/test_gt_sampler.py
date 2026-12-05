"""Uji sampler frame GT (sintetis). Jalankan: py tests/test_gt_sampler.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.door_config import new_empty_config
from src.gt_sampler import QUOTA, classify_frames, door_masks, near_doors, sample_gt_frames

cfg = new_empty_config("v", 854, 480, 0)
cfg.doors[0].inside_zone = [[100, 100], [200, 100], [200, 300], [100, 300]]
mk = door_masks(cfg, 854, 480)
assert list(mk) == ["D1"], "hanya pintu yang punya poligon mendapat mask"
assert near_doors(np.array([120, 150, 180, 290]), mk) == ["D1"] and near_doors(np.array([500, 50, 560, 200]), mk) == []
pn = {0: np.array([[120, 150, 180, 290, .9]]), 1: np.array([[500, 50, 560, 200, .9]]), 2: np.array([[500, 50, 560, 200, .3]])}
ps = {0: np.array([[120, 150, 180, 290, .8]]), 1: np.array([[500, 50, 560, 200, .8], [10, 10, 60, 120, .7]])}
c = classify_frames(pn, ps, mk, 6)
assert 0 in c["near_door"] and 1 in c["disagree"] and 2 in c["lowconf"] and {3, 4, 5} <= set(c["empty"]) and 0 in c["person"]
print("ok   klasifikasi strata (near_door, disagree, lowconf, person, empty)")
big = {k: list(range(i * 7, 10000, 50 + i)) for i, k in enumerate(QUOTA)}
sel = sample_gt_frames(big, 12.0556, total=100, spacing_sec=2.0, seed=1)
fr = [r["frame_idx"] for r in sel]; gap = int(round(2 * 12.0556))
assert len(sel) == 100 and len(set(fr)) == 100
assert all(b - a >= gap for a, b in zip(fr, fr[1:])), "jarak minimum dilanggar"
print("ok   100 frame unik dengan jarak minimum 2 detik")
assert sel == sample_gt_frames(big, 12.0556, total=100, spacing_sec=2.0, seed=1), "tidak deterministik"
print("ok   deterministik untuk seed sama")
short = sample_gt_frames({"near_door": [0, 5, 1000], "empty": []}, 12.0556, total=10)
assert [r["frame_idx"] for r in short] == [0, 1000], "frame berdekatan harus ditolak"
print("ok   frame berdekatan ditolak, tanpa duplikat")
print("\nSEMUA 4 UJI LULUS")

"""Uji skema/validasi/preview doors.json. Jalankan: py tests/test_door_config.py"""
import copy, sys, tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.door_config import (DoorsConfig, load_doors, new_empty_config, point_in_polygon, polygon_area,
                             polygon_self_intersects, render_preview, save_doors, scale_doors_to_frame,
                             side_of_line, validate)

n_ok = 0
def check(name, cond):
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print("ok  ", name)

def errs(cfg): return [i for i in validate(cfg) if i.level == "ERROR"]
def good_cfg():
    c = new_empty_config("v.mp4", 854, 480, 0)
    d = c.doors[0]
    d.threshold_line = [[100, 100], [100, 200]]
    d.corridor_zone = [[100, 100], [100, 200], [180, 200], [180, 100]]
    d.inside_zone = [[20, 100], [20, 200], [100, 200], [100, 100]]
    return c

# --- skema awal
c = new_empty_config("v.mp4", 854, 480, 0)
check("empat pintu D1-D4", [d.door_id for d in c.doors] == ["D1", "D2", "D3", "D4"])
check("semua nonaktif & belum tervalidasi", all(not d.enabled and not d.validated for d in c.doors))
check("tanpa geometri & tanpa nama kamar", all(d.threshold_line is None and d.room_name is None for d in c.doors))
check("konfigurasi kosong tanpa ERROR", errs(c) == [])
# --- aturan keselamatan enabled/validated
c = good_cfg(); c.doors[0].enabled = True
check("enabled tanpa validated => ERROR", any("validated=false" in i.message for i in errs(c)))
c = new_empty_config("v.mp4", 854, 480, 0); c.doors[0].enabled = True; c.doors[0].validated = True
check("enabled+validated tanpa geometri => ERROR", len(errs(c)) >= 1)
c = good_cfg(); c.doors[0].validated = True; c.doors[0].enabled = True
check("geometri lengkap + validated + enabled => lolos", errs(c) == [])
c = good_cfg(); d = c.doors[3]; d.visibility = "partial_occlusion"; d.inside_zone = [[500, 50], [540, 50], [540, 130], [500, 130]]
check("pintu partial tanpa ambang: validated => ERROR", (setattr(d, "validated", True) or True) and len(errs(c)) >= 1)
# --- geometri
check("luas persegi 10x10", abs(polygon_area([[0, 0], [10, 0], [10, 10], [0, 10]]) - 100) < 1e-9)
check("bowtie berpotongan sendiri", polygon_self_intersects([[0, 0], [10, 10], [10, 0], [0, 10]]))
check("persegi tidak berpotongan", not polygon_self_intersects([[0, 0], [10, 0], [10, 10], [0, 10]]))
sq = [[0, 0], [10, 0], [10, 10], [0, 10]]
check("titik dalam/luar poligon", point_in_polygon((5, 5), sq) and not point_in_polygon((20, 5), sq))
ln = [[0, 0], [0, 10]]
check("side_of_line: dua sisi berlawanan tanda", side_of_line((5, 5), ln) * side_of_line((-5, 5), ln) < 0)
c = good_cfg(); c.doors[0].inside_zone = [[0, 0], [10, 10], [10, 0], [0, 10]]
check("poligon bowtie => ERROR", any("berpotongan" in i.message for i in errs(c)))
c = good_cfg(); c.doors[0].threshold_line = [[100, 100], [900, 100]]
check("garis di luar frame => ERROR", any("luar frame" in i.message for i in errs(c)))
c = good_cfg(); c.doors[0].threshold_line = [[100, 100], [101, 100]]
check("garis terlalu pendek => ERROR", any("pendek" in i.message for i in errs(c)))
c = good_cfg(); c.doors[1].door_id = "D1"
check("door_id ganda => ERROR", any("ganda" in i.message for i in errs(c)))
c = good_cfg(); c.doors[0].visibility = "setengah"
check("visibility tak dikenal => ERROR", any("visibility" in i.message for i in errs(c)))
c = good_cfg(); c.doors[0].inside_zone = copy.deepcopy(c.doors[0].corridor_zone)
check("zona tumpang tindih => WARN", any(i.level == "WARN" and "tumpang" in i.message for i in validate(c)))
c = good_cfg(); c.doors[0].threshold_line = [[400, 400], [400, 450]]
check("garis jauh dari zona => WARN", any(i.level == "WARN" and "jauh" in i.message for i in validate(c)))
# --- I/O
c = good_cfg(); c.doors[0].notes = ["catatan"]; c.notes = ["n"]
t = Path(tempfile.mkdtemp()) / "d.json"; save_doors(c, t); r = load_doors(t)
check("roundtrip JSON identik", r == c)
t.write_text("{rusak"); 
try: load_doors(t); check("JSON rusak ditolak", False)
except ValueError: check("JSON rusak ditolak", True)
try: load_doors(t.parent / "tidak_ada.json"); check("file hilang ditolak", False)
except FileNotFoundError: check("file hilang ditolak", True)
# --- preview
img = render_preview(np.zeros((480, 854, 3), np.uint8), good_cfg(), 2.0)
check("preview berukuran 2x", img.shape == (960, 1708, 3))
# --- file kandidat nyata
cfg = load_doors(ROOT / "configs" / "doors.json")
scaled = scale_doors_to_frame(cfg, 848, 478, "videos/set2.mp4")
check("scale geometri ke resolusi klip tanpa mengubah sumber", (scaled.frame_width, scaled.frame_height, scaled.source_video) == (848, 478, "videos/set2.mp4") and (cfg.frame_width, cfg.frame_height) == (854, 480))
check("scale mempertahankan status aktif dan validasi D2/D3", scaled.door("D2").enabled and scaled.door("D2").validated and scaled.door("D3").enabled and scaled.door("D3").validated)
check("scale menjaga titik ambang proporsional", np.allclose(scaled.door("D3").threshold_line[0], [272 * 848 / 854, 242 * 478 / 480]))
check("doors.json: ukuran frame 854x480", (cfg.frame_width, cfg.frame_height) == (854, 480))
check("doors.json: tepat 4 pintu", [d.door_id for d in cfg.doors] == ["D1", "D2", "D3", "D4"])
check("doors.json: enabled => validated; validated => geometri lengkap (aturan keselamatan)", all((not d.enabled or d.validated) and (not d.validated or d.geometry_complete()) for d in cfg.doors))
check("doors.json: pintu partial_occlusion hanya enabled bila validated dan geometri lengkap", all((not d.enabled) or (d.validated and d.geometry_complete()) for d in cfg.doors if d.visibility == "partial_occlusion"))
check("doors.json: D1-D4 aktif dan tervalidasi", [d.door_id for d in cfg.doors if d.enabled and d.validated] == ["D1", "D2", "D3", "D4"])
check("doors.json: partial_occlusion = D2 (R4) dan D4 (R1)", [d.door_id for d in cfg.doors if d.visibility == "partial_occlusion"] == ["D2", "D4"])
check("doors.json: D2 tervalidasi memiliki geometri; D4 aktif memiliki geometri", cfg.door("D2").geometry_complete() and cfg.door("D2").validated and cfg.door("D4").threshold_line is not None and cfg.door("D4").corridor_zone is not None)
check("doors.json: D2 tervalidasi pengguna dan aktif", cfg.door("D2").validated and cfg.door("D2").enabled)
check("doors.json: nama kamar belum diisi (pemetaan manual)", all(d.room_name is None for d in cfg.doors))
check("doors.json: tanpa ERROR", errs(cfg) == [])
check("doors.json: geometri kandidat lengkap D1-D4", [d.door_id for d in cfg.doors if d.geometry_complete()] == ["D1", "D2", "D3", "D4"])
check("doors.json: setiap pintu punya poligon inside_zone", all(d.inside_zone is not None for d in cfg.doors))
check("doors.json: D2 (R4) punya inside_zone serta garis/zona kandidat", cfg.door("D2").inside_zone is not None and cfg.door("D2").threshold_line is not None and cfg.door("D2").corridor_zone is not None)
r1 = [u for u in cfg.unassigned_structures if u["label"].startswith("R1")]
check("doors.json: R1 tercatat BUKAN PINTU (koreksi pengguna)", len(r1) == 1 and "BUKAN PINTU" in r1[0]["label"])
from src.door_config import point_in_polygon
check("doors.json: tidak ada inside_zone pintu yang berada di lokasi R1 (penjaga regresi)", not any(point_in_polygon(tuple(np.asarray(d.inside_zone).mean(0)), r1[0]["polygon"]) for d in cfg.doors if d.inside_zone))
check("doors.json: D4 = R3 (x 468-482, dinding kanan jauh)", all(465 <= x <= 485 for x, _ in cfg.door("D4").inside_zone))
check("doors.json: D2 (R4) tervalidasi, geometri lengkap, dan enabled", cfg.door("D2").geometry_complete() and cfg.door("D2").validated and cfg.door("D2").enabled)
check("doors.json: R4 tidak lagi di struktur tak terpetakan", not any(u["label"].startswith("R4") for u in cfg.unassigned_structures))
check("doors.json: L3 tercatat BUKAN pintu di struktur tak terpetakan", any("BUKAN PINTU" in u["label"] for u in cfg.unassigned_structures))
print(f"\nSEMUA {n_ok} UJI LULUS")

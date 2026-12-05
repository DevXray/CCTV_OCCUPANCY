"""Uji subset & pembangun AUDIT BUTA. Jalankan: py tests/test_blind_audit.py"""
import json, sys, tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.door_config import load_doors
from src.labeler_builder import build_labeler, pick_blind_subset

n_ok = 0
def check(name, cond):
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print("ok  ", name)

tmp = Path(tempfile.mkdtemp())
src = tmp / "f.csv"
rows = [("empty", i) for i in range(100, 110)] + [("near_door", i) for i in range(200, 203)] + [("person", i) for i in range(300, 320)]
src.write_text("frame_idx,stratum,status,labeling_mode\n" + "\n".join(f"{i},{s},done,assisted" for s, i in rows) + "\n")
sel = pick_blind_subset(src, per_stratum=8, seed=0)
cnt = {s: sum(1 for r in sel if r["stratum"] == s) for s in ("empty", "near_door", "person")}
check("subset: 8 per strata, strata kecil diambil semua (3)", cnt == {"empty": 8, "near_door": 3, "person": 8})
check("subset: semua frame berasal dari daftar sumber, terurut, tanpa duplikat", {r["frame_idx"] for r in sel} <= {i for _, i in rows} and [r["frame_idx"] for r in sel] == sorted({r["frame_idx"] for r in sel}))
check("subset: deterministik untuk seed sama, berbeda untuk seed lain", sel == pick_blind_subset(src, 8, 0) and sel != pick_blind_subset(src, 8, 1))

video = ROOT / "data" / "input" / "set1.mp4"
if video.exists():
    fcsv = tmp / "b.csv"; fcsv.write_text("frame_idx,stratum,status,labeling_mode\n100,near_door,pending,\n500,empty,pending,\n")
    doors = load_doors(ROOT / "configs" / "doors.json")
    pn = {100: np.array([[100, 100, 160, 260, .9]])}
    build_labeler(video, fcsv, None, tmp / "assisted", pn, pn, doors, 12.0556, 0.25)
    build_labeler(video, fcsv, None, tmp / "blind", pn, pn, doors, 12.0556, 0.25, blind=True)
    load = lambda p: json.loads((p / "labeler_data.js").read_text(encoding="utf-8")[len("window.LABELER_DATA = "):].rstrip().rstrip(";"))
    a, b = load(tmp / "assisted"), load(tmp / "blind")
    check("buta: flag blind_only dan TIDAK ada proposal sama sekali (tak bisa diintip dari data)", b.get("blind_only") is True and all(f["proposals"] == [] for f in b["frames"]) and "blind_only" not in a)
    check("buta: bentuk pembanding (assisted) tetap memuat proposal", any(f["proposals"] for f in a["frames"]))
    check("buta: dataset_id berbeda dari versi bantuan pada frame yang sama (progres tidak tercampur)", a["dataset_id"] != b["dataset_id"])
    check("buta: aset dan frame lengkap", all((tmp / "blind" / f).is_file() for f in ("labeler.html", "labeler_ui.js", "labeler_core.js")) and len(list((tmp / "blind" / "frames").glob("*.jpg"))) == 2)
print(f"\nSEMUA {n_ok} UJI LULUS")

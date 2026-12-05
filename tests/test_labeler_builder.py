"""Uji pembangun alat pelabelan + kompatibilitas ekspor JS -> evaluator Python. Jalankan: py tests/test_labeler_builder.py
Bagian lintas-bahasa membutuhkan Node.js (dilewati bila tidak ada)."""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.door_config import load_doors
from src.evaluator import evaluate_detection, load_gt
from src.labeler_builder import build_labeler, merge_proposals

n_ok = 0
def check(name, cond):
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print("ok  ", name)

# --- merge_proposals
pn = {5: np.array([[100, 100, 160, 260, .80], [400, 50, 440, 150, .30], [10, 10, 30, 60, .10]])}
ps = {5: np.array([[102, 101, 161, 262, .90], [600, 60, 640, 160, .70]])}
m = merge_proposals(pn, ps, 5, 0.25)
check("proposal sama dari dua model digabung (sources n+s, box conf tertinggi)", m[0]["sources"] == ["yolo26n", "yolo26s"] and m[0]["conf"] == 0.9 and m[0]["box"][0] == 102.0)
check("proposal berbeda tetap terpisah, diurutkan menurut conf", [round(x["conf"], 2) for x in m] == [0.9, 0.7, 0.3] and len(m) == 3)
check("conf < ambang dibuang", all(x["conf"] >= 0.25 for x in m))
check("frame tanpa deteksi => daftar kosong", merge_proposals(pn, ps, 99, 0.25) == [])

# --- build
video = ROOT / "data" / "input" / "set1.mp4"
if not video.exists():
    print("lewati build: set1.mp4 tidak ada"); print(f"\nSEMUA {n_ok} UJI LULUS"); sys.exit(0)
tmp = Path(tempfile.mkdtemp())
frames_csv, gt_csv = tmp / "frames.csv", tmp / "gt.csv"
frames_csv.write_text("frame_idx,stratum,status,labeling_mode\n100,near_door,pending,\n500,empty,done,blind\n900,disagree,pending,\n")
gt_csv.write_text("frame_idx,x1,y1,x2,y2,label,attrs,source\n500,10,20,110,220,person,occluded|truncated,manual\n")
doors = load_doors(ROOT / "configs" / "doors.json")
pn2 = {100: np.array([[100, 100, 160, 260, .9]]), 900: np.array([[300, 80, 340, 190, .5]])}
html = build_labeler(video, frames_csv, gt_csv, tmp / "out", pn2, {100: np.array([[101, 100, 160, 261, .8]])}, doors, 12.0556, 0.25)
out = tmp / "out"
check("berkas alat lengkap", all((out / f).is_file() for f in ("labeler.html", "labeler.css", "labeler_core.js", "labeler_ui.js", "labeler_data.js")))
check("3 frame JPEG diekspor", sorted(p.name for p in (out / "frames").glob("*.jpg")) == ["frame_00100.jpg", "frame_00500.jpg", "frame_00900.jpg"])
import cv2
check("JPEG berukuran 854x480", cv2.imread(str(out / "frames" / "frame_00100.jpg")).shape[:2] == (480, 854))
txt = (out / "labeler_data.js").read_text(encoding="utf-8")
data = json.loads(txt[len("window.LABELER_DATA = "):].rstrip().rstrip(";"))
check("data: 3 frame terurut, proposal frame 100 digabung", [f["frame_idx"] for f in data["frames"]] == [100, 500, 900] and data["frames"][0]["proposals"][0]["sources"] == ["yolo26n", "yolo26s"])
check("data: poligon pintu dari doors.json ikut (empat pintu)", len(data["doors"]) == 4 and all(len(d["polygon"]) >= 3 for d in data["doors"]))
check("label yang sudah ada dimuat sebagai 'existing' (status done, atribut, source)", data["existing"]["annotations"]["500"]["status"] == "done" and data["existing"]["annotations"]["500"]["boxes"][0]["attrs"] == ["occluded", "truncated"])
html2 = build_labeler(video, frames_csv, gt_csv, tmp / "out2", pn2, {}, doors, 12.0556, 0.25)
d2 = json.loads((tmp / "out2" / "labeler_data.js").read_text(encoding="utf-8")[len("window.LABELER_DATA = "):].rstrip().rstrip(";"))
check("dataset_id deterministik untuk daftar frame sama", d2["dataset_id"] == data["dataset_id"])
frames_csv.write_text("frame_idx,stratum,status\n100,near_door,pending\n901,disagree,pending\n")
build_labeler(video, frames_csv, None, tmp / "out3", pn2, {}, doors, 12.0556, 0.25)
d3 = json.loads((tmp / "out3" / "labeler_data.js").read_text(encoding="utf-8")[len("window.LABELER_DATA = "):].rstrip().rstrip(";"))
check("daftar frame berbeda => dataset_id berbeda (progres lama tidak salah dimuat)", d3["dataset_id"] != data["dataset_id"])
try: build_labeler(video, tmp / "tidak_ada.csv", None, tmp / "o4", {}, {}, doors, 12.0, .25); check("csv frame hilang ditolak", False)
except FileNotFoundError: check("csv frame hilang ditolak", True)

# --- lintas bahasa: JS -> CSV -> Python
node = shutil.which("node")
if node:
    js = r"""
global.window = {}; require(process.argv[1]);
const C = require(process.argv[2]); const S = C.createState(window.LABELER_DATA);
C.addBox(S, 100, [100, 100, 160, 260]);                                  // cocok dgn prediksi (TP)
C.addBox(S, 100, [300, 300, 340, 400], { attrs: ['occluded'] });         // orang yang terlewat model (FN)
C.addBox(S, 100, [600, 50, 640, 150], { label: 'ignore' });
C.markDone(S, 100); C.markDone(S, 900);                                  // 900: frame kosong terkonfirmasi
console.log(JSON.stringify(C.exportCSV(S)));
"""
    # frame 500 sudah 'done' di CSV awal, jadi bangun ulang tanpa existing agar skenario bersih
    frames_csv.write_text("frame_idx,stratum,status\n100,near_door,pending\n500,empty,pending\n900,disagree,pending\n")
    build_labeler(video, frames_csv, None, tmp / "out5", pn2, {}, doors, 12.0556, 0.25)
    r = subprocess.run([node, "-e", js, str(tmp / "out5" / "labeler_data.js"), str(ROOT / "tools" / "labeler" / "labeler_core.js")], capture_output=True, text=True)
    assert r.returncode == 0, "node gagal: " + r.stderr[-400:]
    exp = json.loads(r.stdout)
    (tmp / "g.csv").write_text(exp["gt"]); (tmp / "f.csv").write_text(exp["frames"])
    gt, done = load_gt(tmp / "g.csv", tmp / "f.csv")
    check("evaluator memuat CSV hasil ekspor JS: frame done=[100,900], 500 pending diabaikan", done == [100, 900] and sorted(gt) == [100])
    check("GT: 1 person tersedia sebagai FN + 1 ignore dipisah", gt[100][0].shape == (2, 4) and gt[100][1].shape == (1, 4))
    preds = {100: np.array([[100, 100, 160, 260, .9], [600, 50, 640, 150, .8], [700, 20, 760, 140, .7]]), 900: np.array([[300, 80, 340, 190, .5]])}
    mt = evaluate_detection(preds, gt, done, 0.25)
    check("metrik end-to-end: TP=1 FN=1; prediksi di area ignore bukan FP; prediksi di frame kosong 900 = FP; prediksi liar = FP", (mt.tp, mt.fn, mt.fp) == (1, 1, 2))
else:
    print("lewati lintas-bahasa: node tidak ada")
print(f"\nSEMUA {n_ok} UJI LULUS")

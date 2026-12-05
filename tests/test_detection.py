"""Uji evaluator deteksi (tanpa model/GPU). Jalankan: py tests/test_detection.py"""
import sys, tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.evaluator import (DetMetrics, compare_models, evaluate_detection, iou_matrix, load_gt, match_greedy,
                           pr_sweep, rows_to_preds)

n_ok = 0
def check(name, cond):
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print("ok  ", name)

B = lambda *v: np.array([v], dtype=float)
# --- IoU
check("IoU identik = 1", abs(iou_matrix(B(0, 0, 10, 10), B(0, 0, 10, 10))[0, 0] - 1) < 1e-9)
check("IoU terpisah = 0", iou_matrix(B(0, 0, 10, 10), B(20, 20, 30, 30))[0, 0] == 0)
check("IoU setengah tumpang tindih = 1/3", abs(iou_matrix(B(0, 0, 10, 10), B(5, 0, 15, 10))[0, 0] - 1 / 3) < 1e-9)
check("IoU dengan himpunan kosong aman", iou_matrix(np.zeros((0, 4)), B(0, 0, 1, 1)).shape == (0, 1))
# --- matching
pm, gm = match_greedy(np.array([[0, 0, 10, 10], [1, 1, 11, 11]], float), np.array([.9, .8]), B(0, 0, 10, 10), 0.5)
check("satu GT hanya dicocokkan sekali (conf tertinggi menang)", pm.tolist() == [True, False] and gm.tolist() == [True])
# --- metrik
gt = {1: (B(0, 0, 10, 10), np.zeros((0, 4))), 2: (np.zeros((0, 4)), np.zeros((0, 4)))}
pr = {1: np.array([[0, 0, 10, 10, .9]]), 2: np.zeros((0, 5))}
m = evaluate_detection(pr, gt, [1, 2], 0.25)
check("sempurna: P=R=F1=1", (m.tp, m.fp, m.fn) == (1, 0, 0) and m.precision == m.recall == m.f1 == 1)
pr2 = {1: np.array([[0, 0, 10, 10, .9], [50, 50, 60, 60, .8]]), 2: np.array([[5, 5, 15, 15, .7]])}
m = evaluate_detection(pr2, gt, [1, 2], 0.25)
check("prediksi ekstra + frame kosong terhitung FP", (m.tp, m.fp, m.fn) == (1, 2, 0) and abs(m.precision - 1 / 3) < 1e-9)
m = evaluate_detection({1: np.zeros((0, 5))}, gt, [1, 2], 0.25)
check("prediksi hilang = FN, recall 0", (m.tp, m.fp, m.fn) == (0, 0, 1) and m.recall == 0 and m.f1 == 0)
m = evaluate_detection(pr2, gt, [1, 2], 0.85)
check("conf threshold menyaring prediksi", (m.tp, m.fp, m.fn) == (1, 0, 0))
check("frame tanpa GT & prediksi: metrik NaN, bukan 0/1", np.isnan(evaluate_detection({}, {}, [3], .25).precision))
# --- ignore
gti = {1: (B(0, 0, 10, 10), B(100, 100, 120, 140))}
pri = {1: np.array([[0, 0, 10, 10, .9], [100, 100, 120, 140, .8]])}
m = evaluate_detection(pri, gti, [1], .25)
check("prediksi pada area ignore bukan FP, ignore bukan FN", (m.tp, m.fp, m.fn) == (1, 0, 0))
# --- region
reg = lambda b: (b[:, 0] < 50)
prr = {1: np.array([[0, 0, 10, 10, .9], [200, 0, 210, 10, .9]])}
m = evaluate_detection(prr, {1: (B(0, 0, 10, 10), np.zeros((0, 4)))}, [1], .25, region_fn=reg)
check("region_fn membatasi evaluasi (FP di luar wilayah diabaikan)", (m.tp, m.fp, m.fn) == (1, 0, 0))
# --- sweep
sw = pr_sweep(pr2, gt, [1, 2], [0.1, 0.5, 0.85])
rec = [s["recall"] for s in sw]
check("recall tidak naik saat threshold naik", all(rec[i] >= rec[i + 1] for i in range(len(rec) - 1) if rec[i] == rec[i] and rec[i + 1] == rec[i + 1]))
# --- rows_to_preds & compare
rows = np.array([[5, 0, 0, 10, 10, .9], [5, 20, 20, 30, 30, .5], [7, 1, 1, 2, 2, .3]], dtype=np.float32)
pp = rows_to_preds(rows)
check("rows_to_preds mengelompokkan per frame", sorted(pp) == [5, 7] and pp[5].shape == (2, 5))
c = compare_models({1: np.array([[0, 0, 10, 10, .9]])}, {1: np.array([[0, 0, 10, 10, .8], [50, 50, 60, 60, .9]])}, [1], .25)
check("compare_models: matched=1 only_b=1", (c["matched"], c["only_a"], c["only_b"]) == (1, 0, 1) and abs(c["agreement"] - .5) < 1e-9)
# --- load_gt
d = Path(tempfile.mkdtemp()); fr, g = d / "f.csv", d / "g.csv"
fr.write_text("frame_idx,stratum,status\n10,near_door,done\n20,empty,done\n30,random,pending\n")
g.write_text("frame_idx,x1,y1,x2,y2,label,attrs\n10,1,2,30,60,person,\n10,100,100,120,140,ignore,\n30,5,5,9,9,person,\n")
gtl, done = load_gt(g, fr)
check("load_gt: hanya frame 'done' (kosong tetap dihitung)", done == [10, 20] and sorted(gtl) == [10])
check("load_gt: person dan ignore dipisah", gtl[10][0].shape == (1, 4) and gtl[10][1].shape == (1, 4))
g.write_text("frame_idx,x1,y1,x2,y2,label\n10,30,2,1,60,person\n")
try: load_gt(g, fr); check("box tidak valid ditolak", False)
except ValueError: check("box tidak valid ditolak", True)
g.write_text("frame_idx,x1,y1,x2,y2,label\n10,1,2,30,60,orang\n")
try: load_gt(g, fr); check("label tidak dikenal ditolak", False)
except ValueError: check("label tidak dikenal ditolak", True)
try: load_gt(g, d / "tidak_ada.csv"); check("file frames hilang ditolak", False)
except FileNotFoundError: check("file frames hilang ditolak", True)
print(f"\nSEMUA {n_ok} UJI LULUS")

# ---------------- bootstrap (ditambahkan Phase 1b)
from src.evaluator import bootstrap_diff, bootstrap_prf, per_frame_counts
gtb = {i: (B(0, 0, 10, 10), np.zeros((0, 4))) for i in range(40)}
good = {i: np.array([[0, 0, 10, 10, .9]]) for i in range(40)}
bad = {i: (np.array([[0, 0, 10, 10, .9]]) if i % 2 == 0 else np.zeros((0, 5))) for i in range(40)}
fr = list(range(40))
cg, cb = per_frame_counts(good, gtb, fr, .25), per_frame_counts(bad, gtb, fr, .25)
check("per_frame_counts: jumlah sama dengan evaluasi langsung", tuple(cg.sum(0)) == (40, 0, 0) and tuple(cb.sum(0)) == (20, 0, 20))
bg = bootstrap_prf(cg)
check("bootstrap: model sempurna => interval menyempit di 1.0", bg["f1"]["value"] == 1 and bg["f1"]["ci95_low"] == 1 and bg["f1"]["ci95_high"] == 1)
bb = bootstrap_prf(cb)
check("bootstrap: titik taksir dalam intervalnya", bb["recall"]["ci95_low"] <= bb["recall"]["value"] <= bb["recall"]["ci95_high"] and abs(bb["recall"]["value"] - .5) < 1e-9)
d = bootstrap_diff(cg, cb)
check("selisih berpasangan: model sempurna vs setengah => recall terbedakan", d["recall"]["diff"] == .5 and d["recall"]["distinguishable"])
d0 = bootstrap_diff(cb, cb)
check("selisih model dengan dirinya sendiri => 0 dan tidak terbedakan", d0["f1"]["diff"] == 0 and not d0["f1"]["distinguishable"])
rng = np.random.default_rng(3)
ca = np.stack([rng.integers(0, 2, 30), rng.integers(0, 2, 30), rng.integers(0, 2, 30)], 1)
cc = ca + (rng.random((30, 3)) < .05)  # nyaris identik
check("selisih kecil pada sampel kecil umumnya tidak terbedakan", not bootstrap_diff(ca, ca)["precision"]["distinguishable"])
check("bootstrap deterministik untuk seed sama", bootstrap_prf(cb, seed=5) == bootstrap_prf(cb, seed=5))
try: bootstrap_diff(cg, cb[:10]); check("frame berbeda ditolak", False)
except AssertionError: check("frame berbeda ditolak", True)
print(f"\nSEMUA {n_ok} UJI LULUS (setelah bootstrap)")

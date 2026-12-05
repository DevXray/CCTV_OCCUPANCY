import numpy as np, yaml
from _h import ROOT, check, done
from src.tracker import iou_matrix, run_tracking

cfg = yaml.safe_load((ROOT / "configs" / "tracker.yaml").read_text(encoding="utf-8"))


def box(cx, cy, w=30, h=80):
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]


def rows(spec):  # spec: [(frame, cx, cy, conf)]
    return np.array([[f, *box(cx, cy), c] for f, cx, cy, c in spec], dtype=np.float32)


def ids(out, lo=None, hi=None):
    return sorted({r["track_id"] for r in out if (lo is None or r["frame_idx"] >= lo) and (hi is None or r["frame_idx"] <= hi)})


a = np.array([[0, 0, 10, 10]], float)
check("IoU identik = 1", abs(iou_matrix(a, a)[0, 0] - 1) < 1e-9)
check("IoU terpisah = 0", iou_matrix(a, np.array([[20, 20, 30, 30]], float))[0, 0] == 0)
check("IoU kosong aman", iou_matrix(np.zeros((0, 4)), a).shape == (0, 1))
# satu orang bergerak lurus -> satu ID
out = run_tracking(rows([(f, 100 + 3 * f, 200, 0.8) for f in range(40)]), 40, cfg)
check("satu orang bergerak = satu ID", len(ids(out)) == 1 and len(out) == 40)
# dua orang terpisah -> dua ID tetap
sp = [(f, 100 + 2 * f, 200, 0.8) for f in range(40)] + [(f, 600 - 2 * f, 300, 0.8) for f in range(40)]
out = run_tracking(rows(sp), 40, cfg)
check("dua orang = dua ID", len(ids(out)) == 2)
# celah pendek (< track_buffer) mempertahankan ID
sp = [(f, 100 + 2 * f, 200, 0.8) for f in range(60) if not 20 <= f < 30]
out = run_tracking(rows(sp), 60, cfg)
check("celah 10 frame: ID dipertahankan", len(ids(out)) == 1)
# celah panjang (> track_buffer): ID TIDAK dipaksa sama
sp = [(f, 100 + 2 * f, 200, 0.8) for f in range(120) if not 20 <= f < 80]
out = run_tracking(rows(sp), 120, cfg)
check("celah 60 frame: ID baru (tanpa bukti asosiasi)", len(ids(out)) == 2)
# deteksi skor rendah menyambung track (tahap 2)
sp = [(f, 100 + 2 * f, 200, 0.8 if f < 20 or f >= 30 else 0.15) for f in range(50)]
out = run_tracking(rows(sp), 50, cfg)
check("skor rendah menyambung track (ByteTrack tahap 2)", len(ids(out)) == 1 and len(out) == 50)
# skor di bawah ambang rendah diabaikan
sp = [(f, 100 + 2 * f, 200, 0.05) for f in range(30)]
check("skor < track_low_thresh tidak membentuk track", len(run_tracking(rows(sp), 30, cfg)) == 0)
# kedipan satu frame dibuang (min_track_len)
check("deteksi sesaat dibuang", len(run_tracking(rows([(5, 300, 200, 0.9)]), 20, cfg)) == 0)
# dua orang berpapasan: jumlah ID tidak membengkak
sp = [(f, 100 + 6 * f, 200, 0.8) for f in range(50)] + [(f, 400 - 6 * f, 205, 0.8) for f in range(50)]
out = run_tracking(rows(sp), 50, cfg)
check("berpapasan: <= 3 ID", len(ids(out)) <= 3)
# deterministik
o1 = run_tracking(rows(sp), 50, cfg); o2 = run_tracking(rows(sp), 50, cfg)
check("deterministik", o1 == o2)
check("keluaran hanya observasi nyata (bukan prediksi)", all(r["frame_idx"] < 50 for r in o1))
# data nyata tersimpan
z = np.load(ROOT / "outputs" / "detections" / "yolo26s" / "detections.npz", allow_pickle=True)
real = run_tracking(z["rows"], 13521, cfg)
check("data nyata: jumlah observasi <= jumlah deteksi", len(real) <= len(z["rows"]))
check("data nyata: tiap frame tiap ID paling banyak sekali", len({(r["track_id"], r["frame_idx"]) for r in real}) == len(real))
done()

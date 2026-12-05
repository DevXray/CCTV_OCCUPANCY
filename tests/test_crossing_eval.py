import tempfile
from pathlib import Path
from _h import check, done
from src.crossing_eval import evaluate_crossing, load_crossing_gt, occupancy_mae, parse_ts, review_sheet, fmt_ts, write_templates


def E(t, d, door="D1", st="CONFIRMED"):
    return {"door_id": door, "event_status": st, "direction": d, "timestamp_video_sec": t}


def G(t, d, door="D1"):
    return {"t": t, "door_id": door, "dir": d, "n": 1}


check("parse HH:MM:SS", parse_ts("00:01:15") == 75 and parse_ts("02:10") == 130 and parse_ts("12.5") == 12.5)
check("fmt_ts", fmt_ts(75) == "00:01:15")
m = evaluate_crossing([E(10, "IN"), E(30, "OUT")], [G(10.5, "IN"), G(29, "OUT")], 3.0)["per_door"]["D1"]
check("semua benar: P=R=F1=1", m["event_precision"] == m["event_recall"] == m["event_f1"] == 1.0 and m["false_counts"] == 0)
m = evaluate_crossing([E(10, "OUT")], [G(10, "IN")], 3.0)["per_door"]["D1"]
check("arah salah: cocok waktu tetapi tidak benar", m["matched_in_time"] == 1 and m["direction_correct"] == 0 and m["event_f1"] == 0)
m = evaluate_crossing([E(10, "IN"), E(10.5, "IN")], [G(10, "IN")], 3.0)["per_door"]["D1"]
check("hitung ganda terdeteksi", m["duplicates"] == 1 and m["duplicate_counting_rate"] == 0.5)
m = evaluate_crossing([E(10, "IN"), E(80, "IN")], [G(10, "IN")], 3.0)["per_door"]["D1"]
check("event tanpa GT = false counting", m["false_counts"] == 1 and m["false_counting_rate"] == 0.5)
m = evaluate_crossing([E(10, "IN")], [G(10, "NO_CROSSING")], 3.0)["per_door"]["D1"]
check("prediksi IN pada GT NO_CROSSING = false count", m["false_counts"] == 1 and m["gt_no_crossing_rows"] == 1)
m = evaluate_crossing([E(10, "UNCERTAIN", st="UNCERTAIN")], [G(10, "IN")], 3.0)["per_door"]["D1"]
check("UNCERTAIN tidak dihitung sebagai prediksi", m["n_pred_counted"] == 0 and m["event_recall"] == 0 and m["uncertain_events"] == 1)
r = evaluate_crossing([E(10, "IN")], [G(10, "IN"), G(20, "IN", "D2")], 3.0)["per_door"]
check("dilaporkan per pintu (D2 tanpa prediksi tidak digabung)", r["D2"]["n_pred_counted"] == 0 and r["D2"]["event_recall"] == 0 and r["D1"]["event_recall"] == 1)
o = occupancy_mae([E(10, "IN")], [G(10, "IN"), G(50, "IN")], {"D1": "R1"}, {"R1": 0}, 100.0, 10.0)["R1"]
check("MAE okupansi > 0 bila event terlewat", o["mae"] > 0 and o["accuracy_exact"] < 1)
o = occupancy_mae([E(10, "IN")], [G(10, "IN")], {"D1": "R1"}, {"R1": 0}, 100.0, 10.0)["R1"]
check("MAE okupansi = 0 bila sama", o["mae"] == 0)
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "g.csv").write_text("timestamp,door_id,ground_truth_direction,person_count\n00:01:15,D1,IN,1\n00:02:10,D1,out,1\n", encoding="utf-8")
    g = load_crossing_gt(d / "g.csv")
    check("muat GT CSV (arah dinormalkan)", [x["dir"] for x in g] == ["IN", "OUT"] and g[0]["t"] == 75)
    (d / "b.csv").write_text("timestamp,door_id,ground_truth_direction,person_count\n00:01:15,D1,MASUK,1\n", encoding="utf-8")
    try:
        load_crossing_gt(d / "b.csv"); check("arah GT tidak dikenal ditolak", False)
    except ValueError:
        check("arah GT tidak dikenal ditolak", True)
    (d / "c.csv").write_text("timestamp,door_id\n", encoding="utf-8")
    try:
        load_crossing_gt(d / "c.csv"); check("kolom hilang ditolak", False)
    except ValueError:
        check("kolom GT hilang ditolak", True)
    write_templates(d / "gt")
    check("template GT hanya berisi header (tidak mengarang data)", (d / "gt" / "crossing_gt_TEMPLATE.csv").read_text(encoding="utf-8").strip() == "timestamp,door_id,ground_truth_direction,person_count")
    ev = [{"event_id": "x", "door_id": "D1", "timestamp_video_sec": 75.0, "direction": "IN", "direction_hint": None, "event_status": "CONFIRMED", "reason": "r", "local_track_id": 1, "confidence": 0.5}]
    review_sheet(ev, d / "rs.csv")
    txt = (d / "rs.csv").read_text(encoding="utf-8")
    check("lembar tinjauan berisi waktu dan kolom verdict kosong", "00:01:15" in txt and "reviewer_verdict" in txt)
done()

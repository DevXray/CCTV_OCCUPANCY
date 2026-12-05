import sqlite3, tempfile, os
from pathlib import Path
from _h import ROOT, check, done
from src.database import connect, q, save_run
from src.dashboard_data import load_overview, warnings_for
from src.door_config import load_doors
from src.occupancy_manager import replay

doors = load_doors(ROOT / "configs" / "doors.json")
ev = [{"event_id": "a1", "source_video_id": "v", "door_id": "D1", "room_id": "ROOM_01", "local_track_id": 1, "direction": "IN", "direction_hint": None,
       "timestamp_video_sec": 10.0, "frame_idx": 120, "confidence": 0.8, "event_status": "CONFIRMED", "reason": "ok", "review_status": "NOT_REVIEWED",
       "n_before": 3, "n_after": 3, "anchor_clipped": 0, "model_tag": "m"}]
om = replay(ev, ["ROOM_01", "ROOM_02", "ROOM_03", "ROOM_04"], {"ROOM_01": 0}, False, 100.0)
run = {"run_id": "r1", "model_tag": "m", "tracker": "t", "source_video_id": "v", "created_at": "2026-01-01T00:00:00", "params_json": '{"occupancy":{"initial_set_by_user":false},"crossing":{"segment_breaks_frames":[]}}', "is_demo": 0, "note": ""}
video = {"source_video_id": "v", "path": "x", "width": 854, "height": 480, "fps": 12.0, "n_frames": 1200, "duration_sec": 100.0, "note": ""}
with tempfile.TemporaryDirectory() as d:
    con = connect(Path(d) / "t.db")
    save_run(con, run, video, doors, [{"local_track_id": 1, "first_frame": 100, "last_frame": 140, "n_obs": 40}], ev, om, {"n_tracks": 1})
    check("event tersimpan", q(con, "SELECT COUNT(*) c FROM events")[0]["c"] == 1)
    save_run(con, run, video, doors, [], ev, om, {})
    check("simpan ulang run idempoten (tanpa duplikat)", q(con, "SELECT COUNT(*) c FROM events")[0]["c"] == 1)
    try:
        con.execute("INSERT INTO events(run_id,event_id) VALUES('r1','a1')"); check("event_id unik", False)
    except sqlite3.IntegrityError:
        check("event_id unik per run (IntegrityError)", True)
    dup = ev + [dict(ev[0])]
    try:
        save_run(con, run, video, doors, [], dup, om, {}); check("duplikat ditolak", False)
    except sqlite3.IntegrityError:
        check("event ganda dalam satu run ditolak", True)
    check("event lama tetap utuh setelah penyimpanan gagal (transaksi)", q(con, "SELECT COUNT(*) c FROM events")[0]["c"] == 1)
    check("konfigurasi 4 pintu tersimpan", q(con, "SELECT COUNT(*) c FROM door_config")[0]["c"] == 4)
    ov = load_overview(con, "r1")
    check("overview: kamar dimonitor = pintu aktif (3 dari 4)", ov["kpi"]["rooms_monitored"] == 3 and ov["kpi"]["rooms_total"] == 4)
    check("overview: D2 NONAKTIF (catatan lemari); D4 aktif dengan catatan INFERENSI", [x["status"] for x in ov["doors"] if x["door_id"] in ("D2", "D4")][0] == "NONAKTIF" and "lemari" in ov["doors"][1]["note"] and "INFERENSI" in ov["doors"][3]["note"])
    check("overview: estimasi saat ini = 1", ov["rooms"][0]["current_occupancy"] == 1 and ov["rooms"][0]["mode"] == "estimasi otomatis")
    check("peringatan: okupansi awal belum diatur dan waktu relatif", any("belum diatur" in w for w in warnings_for(ov)) and any("relatif" in w for w in warnings_for(ov)))
    con.close()
done()

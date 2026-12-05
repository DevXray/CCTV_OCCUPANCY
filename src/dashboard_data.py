"""Lapisan data dashboard (tanpa Streamlit): membaca SQLite dan menyiapkan struktur siap tampil. Tanpa identitas orang."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from src.database import q
from src.crossing_eval import fmt_ts

VIS_LABEL = {"full": "Terlihat penuh", "limited": "Terbatas (ambang sebagian di luar frame)", "partial_occlusion": "Sebagian tertutup lemari"}


def list_runs(con: sqlite3.Connection) -> list[dict]:
    return q(con, "SELECT run_id, model_tag, tracker, created_at, is_demo FROM runs ORDER BY created_at DESC")


def load_overview(con: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    run = q(con, "SELECT * FROM runs WHERE run_id=?", (run_id,))
    if not run:
        raise KeyError(f"run tidak ditemukan: {run_id}")
    run = run[0]
    video = q(con, "SELECT * FROM source_videos WHERE source_video_id=?", (run["source_video_id"],))[0]
    doors = q(con, "SELECT door_id, room_id, visibility, enabled, validated FROM door_config WHERE run_id=? ORDER BY door_id", (run_id,))
    for d in doors:
        d["visibility_label"] = VIS_LABEL.get(d["visibility"], d["visibility"])
        d["status"] = "AKTIF (tervalidasi)" if d["enabled"] and d["validated"] else "NONAKTIF"
        d["note"] = ("Dipantau secara INFERENSI: lantai di depan pintu tertutup lemari, IN/OUT dari track yang menghilang/muncul di mulut pintu. Laporkan terpisah." if d["visibility"] == "partial_occlusion" and d["enabled"]
                     else "Pintu tertutup lemari: tidak dipantau, tidak ikut perhitungan." if d["visibility"] == "partial_occlusion"
                     else ("Dipantau; akurasi dapat lebih rendah (visibilitas terbatas)." if d["enabled"] else "Belum divalidasi."))
    rooms = q(con, "SELECT * FROM occupancy_state WHERE run_id=? ORDER BY room_id", (run_id,))
    active_rooms = {d["room_id"] for d in doors if d["enabled"] and d["validated"]}
    room_door = {d["room_id"]: d["door_id"] for d in doors}
    intervals = q(con, "SELECT * FROM occupied_intervals WHERE run_id=? ORDER BY room_id, start_sec", (run_id,))
    for r in rooms:
        r["door_id"] = room_door.get(r["room_id"])
        r["monitored"] = r["room_id"] in active_rooms
        r["mode"] = "dikoreksi manual" if r["corrected"] else "estimasi otomatis"
        r["occupied_total_sec"] = round(sum(i["duration_sec"] for i in intervals if i["room_id"] == r["room_id"]), 1)
    events = q(con, "SELECT * FROM events WHERE run_id=? ORDER BY timestamp_video_sec", (run_id,))
    for e in events:
        e["time_label"] = fmt_ts(e["timestamp_video_sec"])
    counts: dict[str, int] = {}
    for e in events:
        counts[e["direction"]] = counts.get(e["direction"], 0) + 1
    history = q(con, "SELECT * FROM occupancy_history WHERE run_id=? ORDER BY seq", (run_id,))
    alerts = q(con, "SELECT * FROM alerts WHERE run_id=?", (run_id,))
    results = {r["metric"]: json.loads(r["value"]) for r in q(con, "SELECT metric, value FROM experiment_results WHERE run_id=?", (run_id,))}
    corrections = q(con, "SELECT * FROM manual_corrections WHERE run_id=?", (run_id,))
    params = json.loads(run["params_json"])
    mon = [r for r in rooms if r["monitored"]]
    return {"run": run, "video": video, "doors": doors, "rooms": rooms, "events": events, "counts": counts, "history": history, "alerts": alerts,
            "intervals": intervals, "results": results, "corrections": corrections,
            "kpi": {"rooms_monitored": len(mon), "rooms_total": len(rooms), "estimated_total": sum(r["current_occupancy"] for r in mon),
                    "total_in": sum(r["total_in"] for r in mon), "total_out": sum(r["total_out"] for r in mon), "uncertain": counts.get("UNCERTAIN", 0)},
            "initial_set_by_user": bool(params["occupancy"]["initial_set_by_user"]),
            "segments_known": bool(params["crossing"]["segment_breaks_frames"])}


def warnings_for(ov: dict[str, Any]) -> list[str]:
    w = ["Angka adalah KELUARAN SISTEM OTOMATIS, belum dibandingkan dengan ground truth manual: bukan akurasi."]
    if ov["run"]["is_demo"]:
        w.insert(0, "DEMO: data SINTETIS, bukan hasil dari CCTV.")
    if not ov["initial_set_by_user"]:
        w.append("Okupansi awal belum diatur pengguna: estimasi okupansi bersifat RELATIF terhadap nilai awal 0 (bisa negatif).")
    if not ov["segments_known"]:
        w.append("set1.mp4 gabungan banyak potongan rekaman (jam OSD mencakup sekitar 146 menit dalam video 18,7 menit, dengan sedikitnya 5-6 lompatan besar); batas segmen belum dikonfigurasi, jadi okupansi lintas potongan tidak valid.")
    w.append("Waktu yang ditampilkan = waktu relatif video, bukan jam nyata.")
    if ov["alerts"]:
        w.append(f"{len(ov['alerts'])} peringatan ketidaksesuaian okupansi (nilai negatif); nilai TIDAK dikoreksi otomatis.")
    return w

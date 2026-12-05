"""SQLite: konfigurasi pintu, metadata video, track, event, okupansi, koreksi, hasil eksperimen. Event unik per (run_id, event_id)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_videos(source_video_id TEXT PRIMARY KEY, path TEXT, width INT, height INT, fps REAL, n_frames INT, duration_sec REAL, note TEXT);
CREATE TABLE IF NOT EXISTS door_config(run_id TEXT, door_id TEXT, room_id TEXT, visibility TEXT, enabled INT, validated INT, config_json TEXT, PRIMARY KEY(run_id,door_id));
CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, model_tag TEXT, tracker TEXT, source_video_id TEXT, created_at TEXT, params_json TEXT, is_demo INT DEFAULT 0, note TEXT);
CREATE TABLE IF NOT EXISTS tracks(run_id TEXT, local_track_id INT, first_frame INT, last_frame INT, n_obs INT, PRIMARY KEY(run_id,local_track_id));
CREATE TABLE IF NOT EXISTS events(
  run_id TEXT, event_id TEXT, source_video_id TEXT, door_id TEXT, room_id TEXT, local_track_id INT, direction TEXT, direction_hint TEXT,
  timestamp_video_sec REAL, frame_idx INT, confidence REAL, event_status TEXT, reason TEXT, review_status TEXT,
  n_before INT, n_after INT, anchor_clipped INT, model_tag TEXT, PRIMARY KEY(run_id,event_id));
CREATE TABLE IF NOT EXISTS occupancy_state(run_id TEXT, room_id TEXT, initial_occupancy INT, total_in INT, total_out INT, current_occupancy INT, last_updated REAL, corrected INT, PRIMARY KEY(run_id,room_id));
CREATE TABLE IF NOT EXISTS occupancy_history(run_id TEXT, seq INT, room_id TEXT, timestamp_video_sec REAL, frame_idx INT, delta INT, before INT, after INT, source TEXT, event_id TEXT, note TEXT, PRIMARY KEY(run_id,seq));
CREATE TABLE IF NOT EXISTS occupied_intervals(run_id TEXT, room_id TEXT, start_sec REAL, end_sec REAL, duration_sec REAL, open INT);
CREATE TABLE IF NOT EXISTS alerts(run_id TEXT, room_id TEXT, type TEXT, timestamp_video_sec REAL, value INT, message TEXT);
CREATE TABLE IF NOT EXISTS manual_corrections(run_id TEXT, room_id TEXT, timestamp_video_sec REAL, before INT, after INT, reason TEXT, by TEXT);
CREATE TABLE IF NOT EXISTS experiment_results(run_id TEXT, metric TEXT, value TEXT, PRIMARY KEY(run_id,metric));
"""


def connect(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def _ins(con: sqlite3.Connection, table: str, rows: Iterable[dict[str, Any]], replace: bool = True) -> int:
    rows = list(rows)
    if not rows:
        return 0
    cols = list(rows[0].keys())
    sql = f"INSERT {'OR REPLACE ' if replace else ''}INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
    con.executemany(sql, [tuple(r[c] for c in cols) for r in rows])
    return len(rows)


def clear_run(con: sqlite3.Connection, run_id: str) -> None:
    for t in ("door_config", "tracks", "events", "occupancy_state", "occupancy_history", "occupied_intervals", "alerts", "manual_corrections", "experiment_results", "runs"):
        con.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))


def save_run(con: sqlite3.Connection, run: dict, video: dict, doors, tracks: list[dict], events: list[dict], om, results: dict[str, Any]) -> dict[str, int]:
    """Simpan satu run penuh (idempoten: run_id yang sama ditimpa)."""
    rid = run["run_id"]
    with con:
        clear_run(con, rid)
        _ins(con, "source_videos", [video])
        _ins(con, "runs", [run])
        _ins(con, "door_config", [{"run_id": rid, "door_id": d.door_id, "room_id": d.room_id, "visibility": d.visibility, "enabled": int(d.enabled),
                                   "validated": int(d.validated), "config_json": json.dumps(d.__dict__, default=list, ensure_ascii=False)} for d in doors.doors])
        _ins(con, "tracks", [dict(run_id=rid, **t) for t in tracks])
        n_ev = _ins(con, "events", [dict(run_id=rid, **{k: e[k] for k in ("event_id", "source_video_id", "door_id", "room_id", "local_track_id", "direction", "direction_hint",
               "timestamp_video_sec", "frame_idx", "confidence", "event_status", "reason", "review_status", "n_before", "n_after", "anchor_clipped", "model_tag")}) for e in events], replace=False)
        _ins(con, "occupancy_state", [dict(run_id=rid, **s) for s in om.snapshot()])
        _ins(con, "occupancy_history", [dict(run_id=rid, seq=i, **h) for i, h in enumerate(om.history)])
        _ins(con, "occupied_intervals", [dict(run_id=rid, **iv, ) | {"open": int(iv["open"])} for iv in om.intervals])
        _ins(con, "alerts", [dict(run_id=rid, **a) for a in om.alerts])
        _ins(con, "manual_corrections", [dict(run_id=rid, **c) for c in om.corrections])
        _ins(con, "experiment_results", [{"run_id": rid, "metric": k, "value": json.dumps(v)} for k, v in results.items()])
    return {"events": n_ev}


def q(con: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with closing(con.execute(sql, args)) as cur:
        return [dict(r) for r in cur.fetchall()]

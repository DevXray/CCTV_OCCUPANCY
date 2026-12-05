"""Dashboard Streamlit untuk pemilik kost.  Jalankan:  py -m streamlit run dashboard/app.py
Membaca database/occupancy.db. Tidak menampilkan identitas orang maupun durasi individu."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from src.dashboard_data import list_runs, load_overview, warnings_for
from src.database import connect

DB = Path(__file__).resolve().parents[1] / "database" / "occupancy.db"
st.set_page_config(page_title="Okupansi Kost", layout="wide")
st.title("Dashboard Okupansi Kost (prototipe)")

if not DB.is_file():
    st.error("database/occupancy.db belum ada. Jalankan: py main.py --stage occupancy")
    st.stop()
con = connect(DB)
runs = list_runs(con)
if not runs:
    st.warning("Belum ada run di database. Jalankan: py main.py --stage occupancy")
    st.stop()

run_id = st.sidebar.selectbox("Run", [r["run_id"] for r in runs])
ov = load_overview(con, run_id)
st.caption(f"Model {ov['run']['model_tag']} + {ov['run']['tracker']} | sumber {ov['video']['source_video_id']} | waktu = waktu relatif video")
for w in warnings_for(ov):
    (st.error if w.startswith("DEMO") else st.warning)(w)

k = ov["kpi"]
c = st.columns(5)
c[0].metric("Kamar dimonitor", f"{k['rooms_monitored']} / {k['rooms_total']}")
c[1].metric("Estimasi total penghuni (relatif)", k["estimated_total"])
c[2].metric("IN terhitung", k["total_in"])
c[3].metric("OUT terhitung", k["total_out"])
c[4].metric("Event UNCERTAIN", k["uncertain"])

st.subheader("Status pintu")
st.dataframe(pd.DataFrame(ov["doors"])[["door_id", "room_id", "visibility_label", "status", "note"]].rename(columns={
    "door_id": "Pintu", "room_id": "Kamar", "visibility_label": "Visibilitas", "status": "Status", "note": "Keterangan"}), hide_index=True, use_container_width=True)

st.subheader("Okupansi per kamar")
rooms = pd.DataFrame([r for r in ov["rooms"] if r["monitored"]])
if rooms.empty:
    st.info("Belum ada kamar dengan pintu aktif.")
else:
    st.dataframe(rooms[["room_id", "door_id", "total_in", "total_out", "initial_occupancy", "current_occupancy", "mode", "occupied_total_sec"]].rename(columns={
        "room_id": "Kamar", "door_id": "Pintu", "total_in": "IN", "total_out": "OUT", "initial_occupancy": "Okupansi awal",
        "current_occupancy": "Estimasi saat ini", "mode": "Jenis nilai", "occupied_total_sec": "Total detik kamar terisi (tingkat kamar)"}), hide_index=True, use_container_width=True)
    hist = pd.DataFrame(ov["history"])
    for room in rooms["room_id"]:
        h = hist[hist["room_id"] == room]
        if len(h):
            st.markdown(f"**{room}** - estimasi okupansi terhadap waktu video (detik)")
            st.line_chart(h.set_index("timestamp_video_sec")["after"], height=160)

st.subheader("Riwayat aktivitas")
ev = pd.DataFrame(ov["events"])
if ev.empty:
    st.info("Belum ada event.")
else:
    f1 = st.multiselect("Arah", sorted(ev["direction"].unique()), default=sorted(ev["direction"].unique()))
    show = ev[ev["direction"].isin(f1)].sort_values("timestamp_video_sec", ascending=False)
    st.dataframe(show[["time_label", "door_id", "room_id", "direction", "direction_hint", "event_status", "reason", "confidence", "review_status"]].rename(columns={
        "time_label": "Waktu video", "door_id": "Pintu", "room_id": "Kamar", "direction": "Arah", "direction_hint": "Dugaan (UNCERTAIN)",
        "event_status": "Status", "reason": "Alasan", "confidence": "Skor bukti (heuristik)", "review_status": "Tinjauan"}), hide_index=True, use_container_width=True)
    st.caption("UNCERTAIN dan NO_CROSSING tidak mengubah okupansi. Skor bukti = heuristik, bukan probabilitas.")

if ov["alerts"]:
    st.subheader("Peringatan ketidaksesuaian")
    st.dataframe(pd.DataFrame(ov["alerts"])[["timestamp_video_sec", "room_id", "type", "value"]], hide_index=True, use_container_width=True)
if ov["corrections"]:
    st.subheader("Koreksi manual")
    st.dataframe(pd.DataFrame(ov["corrections"]), hide_index=True, use_container_width=True)

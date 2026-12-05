"""Uji state machine annotator (tanpa GUI) dan FrameSource. Jalankan: py tests/test_door_annotator.py"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.door_annotator import AnnotatorState, FrameSource, Mode
from src.door_config import new_empty_config
from src.video_loader import read_frame_exact

n_ok = 0
def check(name, cond):
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print("ok  ", name)

def fresh(): return AnnotatorState(new_empty_config("v.mp4", 854, 480, 0))
def draw_all(st, door="D1"):
    st.select(door)
    st.set_mode(Mode.LINE); st.click(100, 100); st.click(100, 200)
    st.set_mode(Mode.CORRIDOR)
    for p in ([100, 100], [100, 200], [180, 200], [180, 100]): st.click(*p)
    st.finish_polygon()
    st.set_mode(Mode.INSIDE)
    for p in ([20, 100], [20, 200], [100, 200], [100, 100]): st.click(*p)
    st.finish_polygon()

st = fresh()
st.click(10, 10)
check("klik tanpa mode ditolak", st.door.threshold_line is None and "mode" in st.message.lower())
st.set_mode(Mode.LINE); st.click(10, 10)
check("garis: 1 klik belum jadi", st.door.threshold_line is None and len(st.pending) == 1)
st.click(12, 10)
check("garis terlalu pendek ditolak", st.door.threshold_line is None and len(st.pending) == 1)
st.click(10, 60)
check("garis: 2 klik jadi garis", st.door.threshold_line == [[10, 10], [10, 60]] and st.pending == [])
st.set_mode(Mode.LINE); st.click(-50, 9999); st.click(900, 20)
check("klik dijepit ke dalam frame", st.door.threshold_line == [[0.0, 480.0], [854.0, 20.0]])
st.set_mode(Mode.CORRIDOR); st.click(0, 0); st.click(10, 0); st.finish_polygon()
check("poligon <3 titik ditolak", st.door.corridor_zone is None)
st.click(10, 10); st.finish_polygon()
check("poligon 3 titik diterima", st.door.corridor_zone is not None and len(st.door.corridor_zone) == 3)
st = fresh(); st.set_mode(Mode.INSIDE); st.click(1, 1); st.click(2, 2); st.undo()
check("undo menghapus titik terakhir", st.pending == [[1.0, 1.0]])
st.undo(); st.undo()
check("undo saat kosong aman", st.pending == [])
# --- keselamatan validated/enabled
st = fresh(); st.mark_validated()
check("validasi tanpa geometri ditolak", not st.door.validated)
st.toggle_enabled()
check("enable tanpa validated ditolak", not st.door.enabled)
draw_all(st)
check("geometri lengkap, belum validated", st.door.geometry_complete() and not st.door.validated)
st.mark_validated()
check("validasi oleh pengguna berhasil + cap waktu", st.door.validated and st.door.validated_at)
st.toggle_enabled()
check("enable setelah validated berhasil", st.door.enabled)
st.set_mode(Mode.LINE); st.click(100, 100); st.click(100, 190)
check("ubah geometri membatalkan validated & enabled", not st.door.validated and not st.door.enabled and st.door.validated_at is None)
st.mark_validated(); st.toggle_enabled(); st.set_mode(Mode.CORRIDOR); st.clear_element()
check("hapus elemen membatalkan validated & enabled", st.door.corridor_zone is None and not st.door.validated and not st.door.enabled)
# --- pintu partial tidak dapat divalidasi tanpa geometri
st = fresh(); st.select("D4"); st.cycle_visibility(); st.cycle_visibility()
check("visibility D4 -> partial_occlusion", st.door.visibility == "partial_occlusion")
st.set_mode(Mode.INSIDE)
for p in ([500, 50], [540, 50], [540, 130], [500, 130]): st.click(*p)
st.finish_polygon(); st.mark_validated()
check("D4 tanpa garis ambang tidak bisa divalidasi", not st.door.validated)
# --- tombol
st = fresh()
check("tombol 3 memilih D3", (st.key(ord("3")), st.selected)[1] == "D3")
check("tombol l/c/i mengganti mode", (st.key(ord("l")), st.mode)[1] == Mode.LINE and (st.key(ord("c")), st.mode)[1] == Mode.CORRIDOR)
check("seek +-12 / +-120", st.key(ord("d")) == "seek:12" and st.key(ord("a")) == "seek:-12" and st.key(ord("]")) == "seek:120" and st.key(ord("[")) == "seek:-120")
check("s/q/Esc/m/h", st.key(ord("s")) == "save" and st.key(ord("q")) == "quit" and st.key(27) == "quit" and st.key(ord("m")) == "name" and st.key(ord("h")) == "help")
st.set_room_name("  Kamar Contoh  ")
check("nama kamar di-strip", st.door.room_name == "Kamar Contoh")
st.set_room_name("   ")
check("nama kosong menghapus", st.door.room_name is None)
# --- FrameSource exact (butuh set1.mp4)
v = ROOT / "data" / "input" / "set1.mp4"
if v.exists():
    fs = FrameSource(v)
    _, a = fs.get(300); _, b = fs.get(305); _, a2 = fs.get(300)
    ref = read_frame_exact(v, 305)
    check("FrameSource maju == dekode exact", np.array_equal(b, ref))
    check("FrameSource mundur kembali ke frame yang sama", np.array_equal(a, a2))
    idx, _ = fs.get(10**9)
    check("indeks di luar rentang dijepit ke frame terakhir", idx == fs.n - 1)
    fs.close()
else:
    print("lewati: set1.mp4 tidak ada")
print(f"\nSEMUA {n_ok} UJI LULUS")

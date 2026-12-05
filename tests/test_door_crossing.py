import yaml
from _h import ROOT, check, done
from src.crossing_state_machine import DoorGeometry, Obs, run_machine
from src.door_config import load_doors
from src.door_crossing import detect_crossings

doors = load_doors(ROOT / "configs" / "doors.json")
cfg = yaml.safe_load((ROOT / "configs" / "crossing.yaml").read_text(encoding="utf-8"))
d2_candidate_geometry = (doors.door("D2").threshold_line, doors.door("D2").corridor_zone)
g1 = DoorGeometry.build(doors.door("D1"))


def rows_from(tid, pts, f0=100, conf=0.8):
    """pts = titik bawah-tengah; kotak 30x80 sehingga y2 = y."""
    return [{"frame_idx": f0 + i, "track_id": tid, "conf": conf, "x1": x - 15, "y1": y - 80, "x2": x + 15, "y2": y} for i, (x, y) in enumerate(pts)]


def line(x0, x1, y, n):
    return [(x0 + (x1 - x0) * i / (n - 1), y) for i in range(n)]


def run(rows):
    return detect_crossings(rows, doors, cfg, 480, "t", "m")["events"]


check("D1 arah normal menunjuk ke koridor", g1.signed_dist((260, 450)) > 0 and g1.signed_dist((170, 450)) < 0)
IN = line(275, 165, 450, 22)
ev = run(rows_from(1, IN))
check("koridor -> inside = satu IN", [e["direction"] for e in ev] == ["IN"] and ev[0]["event_status"] == "CONFIRMED")
ev = run(rows_from(1, IN[::-1]))
check("inside -> koridor = satu OUT", [e["direction"] for e in ev] == ["OUT"])
# melintas di koridor jauh dari pintu: tidak ada event hitung
ev = run(rows_from(2, line(330, 330, 300, 60)) + rows_from(3, line(300, 300, 460, 40)))
check("melintas di koridor tidak menghasilkan IN/OUT", not any(e["direction"] in ("IN", "OUT") for e in ev))
# di koridor zone tapi tidak menyentuh ambang -> NO_CROSSING (tidak mengubah okupansi)
ev = run(rows_from(4, line(280, 280, 420, 12)))
check("diam di corridor_zone tanpa menyeberang = NO_CROSSING", [e["direction"] for e in ev] == ["NO_CROSSING"] and ev[0]["event_status"] == "NO_CROSSING")
# hilang di ambang -> UNCERTAIN dengan hint, bukan IN
pts = line(280, 221, 450, 14)
ev = run(rows_from(5, pts))
check("hilang tepat di ambang = UNCERTAIN (hint IN)", len(ev) == 1 and ev[0]["direction"] == "UNCERTAIN" and ev[0]["direction_hint"] == "IN")
# menyeberang tetapi sisi tujuan hanya 1 observasi -> UNCERTAIN
ev = run(rows_from(6, line(275, 211, 450, 11)))
check("menyeberang lalu hilang (<min_obs_after) = UNCERTAIN", all(e["direction"] == "UNCERTAIN" for e in ev) and len(ev) >= 1)
# jitter singkat di sekitar ambang tidak menghasilkan event
jit = line(275, 232, 450, 8) + [(215, 450), (232, 450)] * 2 + line(232, 275, 450, 8)
ev = run(rows_from(7, jit))
check("jitter singkat di ambang tidak dihitung", not any(e["direction"] in ("IN", "OUT") for e in ev))
# dua kali menyeberang pada satu track (keluar lalu masuk lagi) = dua event
ev = run(rows_from(8, IN[::-1] + IN))
check("keluar lalu masuk lagi = OUT lalu IN", [e["direction"] for e in ev] == ["OUT", "IN"])
# cooldown: dua track berbeda, arah sama, berdekatan -> yang kedua UNCERTAIN (duplikat), bukan dihitung dua kali
ev = run(rows_from(10, IN, 100) + rows_from(11, IN, 110))
check("duplikat dalam cooldown: satu IN + satu UNCERTAIN", sorted(e["direction"] for e in ev) == ["IN", "UNCERTAIN"])
check("duplikat ditandai alasan cooldown", any(e["reason"] == "kemungkinan_duplikat_cooldown" for e in ev))
# arah berlawanan dalam cooldown tetap sah
ev = run(rows_from(12, IN, 100) + rows_from(13, IN[::-1], 108))
check("arah berlawanan berdekatan tetap dihitung keduanya", sorted(e["direction"] for e in ev) == ["IN", "OUT"])
# arah sama setelah cooldown dihitung
ev = run(rows_from(14, IN, 100) + rows_from(15, IN, 100 + 120))
check("arah sama setelah cooldown dua IN", [e["direction"] for e in ev] == ["IN", "IN"])
# celah observasi besar memecah lintasan (tidak menyambung paksa)
gap = rows_from(16, line(275, 250, 450, 8), 100) + rows_from(16, line(190, 165, 450, 8), 100 + 8 + 40)
ev = run(gap)
check("celah besar: tidak ada IN terkonfirmasi", not any(e["direction"] == "IN" and e["event_status"] == "CONFIRMED" for e in ev))
# D2 tertutup sebagian, tetapi tervalidasi dan aktif
res = detect_crossings(rows_from(17, line(480, 480, 100, 30)), doors, cfg, 480, "t", "m")
check("ringkasan: D1-D4 diproses", [s["processed"] for s in res["door_summary"]] == [True, True, True, True])
d2_in_path = [(450, 180), (455, 177), (460, 172), (465, 166), (470, 160), (474, 154), (478, 149), (482, 144), (486, 139), (490, 134), (492, 129), (492, 122), (492, 115), (492, 108)]
res = detect_crossings(rows_from(18, d2_in_path), doors, cfg, 480, "t", "m")
check("D2: corridor menuju inside menghasilkan IN terkonfirmasi", [(e["direction"], e["event_status"]) for e in res["events"] if e["door_id"] == "D2"] == [("IN", "CONFIRMED")])
res = detect_crossings(rows_from(19, d2_in_path[::-1]), doors, cfg, 480, "t", "m")
check("D2: inside menuju corridor menghasilkan OUT terkonfirmasi", [(e["direction"], e["event_status"]) for e in res["events"] if e["door_id"] == "D2"] == [("OUT", "CONFIRMED")])
check("D2 tetap tervalidasi dan aktif; geometri tidak berubah", doors.door("D2").enabled and doors.door("D2").validated and (doors.door("D2").threshold_line, doors.door("D2").corridor_zone) == d2_candidate_geometry)
try:
    d2_geometry = DoorGeometry.build(doors.door("D2")); check("D2 geometry build succeeds", d2_geometry.door.door_id == "D2")
except ValueError:
    check("DoorGeometry menolak pintu D2 aktif", False)
# event id unik dan deterministik
a = run(rows_from(1, IN)); b = run(rows_from(1, IN))
check("event_id deterministik", a[0]["event_id"] == b[0]["event_id"])
check("event_id berbeda untuk track berbeda", run(rows_from(1, IN))[0]["event_id"] != run(rows_from(2, IN))[0]["event_id"])
# kolom wajib
need = {"event_id", "source_video_id", "door_id", "local_track_id", "direction", "timestamp_video_sec", "frame_idx", "confidence", "event_status", "review_status"}
check("kolom event sesuai spesifikasi", need <= set(a[0]))
# D4 (tertutup lemari): INFERENSI di mulut pintu; ambang horizontal y=130, x 465-482, koridor di bawahnya
def d4(rows): return [e for e in run(rows) if e["door_id"] == "D4"]
approach = line(400, 455, 215, 8)[:0] + [(400 + 55 * i / 9, 215 - 39 * i / 9) for i in range(10)]
ev = d4(rows_from(30, approach + [(463, 150), (468, 138), (471, 130)]))
check("D4: mendekat lalu hilang di mulut pintu = IN inferensi", [(e["direction"], e["reason"]) for e in ev] == [("IN", "inferensi_menghilang_di_ambang")])
back = [(471, 130), (468, 138), (463, 150)] + approach[::-1]
ev = d4(rows_from(31, back))
check("D4: muncul di mulut pintu lalu ke koridor = OUT inferensi", [(e["direction"], e["reason"]) for e in ev] == [("OUT", "inferensi_muncul_di_ambang")])
ev = d4(rows_from(32, approach))
check("D4: berhenti 46 px sebelum ambang TIDAK dihitung (batas aturan; terdokumentasi sebagai miss)", not any(e["direction"] in ("IN", "OUT") for e in ev))
ev = d4(rows_from(33, line(380, 395, 300, 40)))
check("D4: orang lewat jauh dari pintu tidak menghasilkan IN/OUT", not any(e["direction"] in ("IN", "OUT") for e in ev))
ev = [e for e in run(rows_from(34, line(280, 221, 450, 14))) if e["door_id"] == "D1"]
check("D1 tetap UNCERTAIN pada kasus hilang di ambang (inferensi hanya untuk D4)", [e["direction"] for e in ev] == ["UNCERTAIN"])
check("event inferensi bukan UNCERTAIN dan tercatat CONFIRMED (dilaporkan terpisah)", all(e["event_status"] == "CONFIRMED" for e in d4(rows_from(30, approach + [(463, 150), (468, 138), (471, 130)]))))
# data nyata: event D1 berurutan waktu dan tidak ada event D3 (tanpa deteksi)
import numpy as np
from src.tracker import run_tracking
z = np.load(ROOT / "outputs" / "detections" / "yolo26s" / "detections.npz", allow_pickle=True)
real = run_tracking(z["rows"], 13521, yaml.safe_load((ROOT / "configs" / "tracker.yaml").read_text(encoding="utf-8")))
evr = detect_crossings(real, doors, cfg, 480, "set1", "yolo26s")["events"]
real_doors = {e["door_id"] for e in evr}
check("data nyata: event D1, D2, D4; D3 tanpa deteksi", real_doors == {"D1", "D2", "D4"})
check("data nyata set1: D2 aktif, tetapi belum ada IN/OUT terkonfirmasi", not any(e["door_id"] == "D2" and e["event_status"] == "CONFIRMED" and e["direction"] in ("IN", "OUT") for e in evr))
check("data nyata: event D4 terhitung hanya yang berstatus inferensi", all(e["reason"].startswith("inferensi") for e in evr if e["door_id"] == "D4" and e["direction"] in ("IN", "OUT")))
check("data nyata: event_id unik", len({e["event_id"] for e in evr}) == len(evr))
done()

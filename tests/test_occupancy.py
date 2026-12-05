from _h import check, done
from src.occupancy_manager import OccupancyManager, replay


def ev(i, d, t, status="CONFIRMED", room="R1", door="D1"):
    return {"event_id": f"e{i}", "room_id": room, "door_id": door, "direction": d, "event_status": status, "timestamp_video_sec": t, "frame_idx": int(t * 10), "reason": "x"}


om = OccupancyManager(["R1", "R2"], {"R1": 1}, True)
check("okupansi awal diatur manual", om.rooms["R1"].current_occupancy == 1 and om.rooms["R2"].current_occupancy == 0)
check("IN menambah satu", om.apply_event(ev(1, "IN", 10)) and om.rooms["R1"].current_occupancy == 2 and om.rooms["R1"].total_in == 1)
check("OUT mengurangi satu", om.apply_event(ev(2, "OUT", 20)) and om.rooms["R1"].current_occupancy == 1 and om.rooms["R1"].total_out == 1)
check("UNCERTAIN tidak mengubah okupansi", not om.apply_event(ev(3, "UNCERTAIN", 21, "UNCERTAIN")) and om.rooms["R1"].current_occupancy == 1)
check("NO_CROSSING tidak mengubah okupansi", not om.apply_event(ev(4, "NO_CROSSING", 22, "NO_CROSSING")) and om.rooms["R1"].current_occupancy == 1)
check("event_id sama tidak diterapkan dua kali", not om.apply_event(ev(1, "IN", 10)) and om.rooms["R1"].total_in == 1)
check("event UNCERTAIN tetap tercatat di log", {"e3", "e4"} <= {e["event_id"] for e in om.event_log})
check("kumulatif IN, OUT, dan saat ini dibedakan", (om.rooms["R1"].total_in, om.rooms["R1"].total_out, om.rooms["R1"].current_occupancy) == (1, 1, 1))
# negatif: alert, tidak dipaksa nol
om2 = OccupancyManager(["R1"], {"R1": 0}, False)
om2.apply_event(ev(1, "OUT", 5))
check("negatif TIDAK dipaksa nol", om2.rooms["R1"].current_occupancy == -1)
check("negatif menghasilkan discrepancy alert", om2.alerts and om2.alerts[0]["type"] == "NEGATIVE_OCCUPANCY" and om2.alerts[0]["value"] == -1)
# koreksi manual
try:
    om2.correct("R1", 1, "  ", 6); check("koreksi tanpa alasan ditolak", False)
except ValueError:
    check("koreksi tanpa alasan ditolak", True)
om2.correct("R1", 1, "penghuni ada di kamar sejak awal", 6)
check("koreksi mengubah nilai dan menandai corrected", om2.rooms["R1"].current_occupancy == 1 and om2.snapshot()[0]["corrected"] == 1)
check("riwayat koreksi tersimpan lengkap", om2.corrections[0]["reason"] and om2.corrections[0]["before"] == -1 and om2.corrections[0]["after"] == 1)
check("history mencatat sumber manual_correction", any(h["source"] == "manual_correction" for h in om2.history))
# interval terisi (tingkat kamar)
om3 = replay([ev(1, "IN", 10), ev(2, "OUT", 40), ev(3, "IN", 100)], ["R1"], {"R1": 0}, True, 200.0)
iv = om3.intervals
check("interval terisi: 10 -> 40 tertutup", iv[0]["start_sec"] == 10 and iv[0]["end_sec"] == 40 and iv[0]["duration_sec"] == 30 and not iv[0]["open"])
check("interval terakhir terbuka sampai akhir video", iv[1]["open"] and iv[1]["end_sec"] == 200.0)
om4 = replay([], ["R1"], {"R1": 2}, True, 50.0)
check("okupansi awal > 0 membuka interval dari t=0", om4.intervals[0]["start_sec"] == 0 and om4.intervals[0]["open"])
# replay terurut waktu walau input acak
om5 = replay([ev(2, "OUT", 40), ev(1, "IN", 10)], ["R1"], {"R1": 0}, True, 60.0)
check("replay mengurutkan event menurut frame", om5.rooms["R1"].current_occupancy == 0 and not om5.alerts)
try:
    om.apply_event(ev(9, "IN", 1, room="TIDAK_ADA")); check("kamar tak dikenal ditolak", False)
except KeyError:
    check("kamar tak dikenal ditolak", True)
check("tidak ada atribut identitas/durasi individu", not any("track" in k or "person" in k for k in om.history[0]))
done()

"""Estimasi jumlah orang per kamar: H_r(t) = H_r(t-1) + IN_r(t) - OUT_r(t). Tanpa identitas, tanpa durasi individu.

Aturan: hanya event CONFIRMED IN/OUT yang mengubah okupansi. UNCERTAIN dan NO_CROSSING hanya dicatat.
Nilai negatif TIDAK dipaksa ke nol: dibuat discrepancy alert. Koreksi manual mencatat alasan dan riwayat.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RoomState:
    room_id: str
    initial_occupancy: int = 0
    total_in: int = 0
    total_out: int = 0
    current_occupancy: int = 0
    last_updated: float | None = None          # waktu video (detik) perubahan terakhir
    corrected: bool = False                    # pernah dikoreksi manual


class OccupancyManager:
    def __init__(self, room_ids: list[str], initial: dict[str, int] | None = None, initial_set_by_user: bool = False) -> None:
        initial = initial or {}
        self.initial_set_by_user = initial_set_by_user
        self.rooms = {r: RoomState(r, int(initial.get(r, 0)), current_occupancy=int(initial.get(r, 0))) for r in room_ids}
        self.history: list[dict[str, Any]] = []
        self.alerts: list[dict[str, Any]] = []
        self.corrections: list[dict[str, Any]] = []
        self.event_log: list[dict[str, Any]] = []
        self._seen: set[str] = set()
        self._open: dict[str, float | None] = {}     # room -> awal interval terisi (detik video)
        self.intervals: list[dict[str, Any]] = []     # interval kamar TERISI (tingkat kamar, bukan individu)
        for r, s in self.rooms.items():
            self._log(r, 0.0, 0, 0, s.current_occupancy, "initial", None, "okupansi awal (diatur manual)" if initial_set_by_user else "okupansi awal default (belum diatur pengguna)")
            if s.current_occupancy > 0:
                self._open[r] = 0.0

    # ------------------------------------------------------------------
    def _log(self, room, t, delta, before, after, source, event_id, note, frame=None) -> None:
        self.history.append({"room_id": room, "timestamp_video_sec": t, "frame_idx": frame, "delta": delta, "before": before,
                             "after": after, "source": source, "event_id": event_id, "note": note})

    def _track_interval(self, room: str, before: int, after: int, t: float) -> None:
        if before <= 0 < after:
            self._open[room] = t
        elif before > 0 >= after and self._open.get(room) is not None:
            self.intervals.append({"room_id": room, "start_sec": self._open[room], "end_sec": t, "duration_sec": round(t - self._open[room], 3), "open": False})
            self._open[room] = None

    def apply_event(self, ev: dict[str, Any]) -> bool:
        """True bila okupansi berubah. Event yang sama (event_id) tidak diterapkan dua kali."""
        eid = ev["event_id"]
        if eid in self._seen:
            return False
        self._seen.add(eid)
        self.event_log.append({k: ev.get(k) for k in ("event_id", "room_id", "door_id", "direction", "event_status", "timestamp_video_sec", "frame_idx", "reason")})
        room = ev["room_id"]
        if room not in self.rooms:
            raise KeyError(f"kamar tidak dikenal: {room}")
        if ev["event_status"] != "CONFIRMED" or ev["direction"] not in ("IN", "OUT"):
            return False
        s, t = self.rooms[room], float(ev["timestamp_video_sec"])
        before = s.current_occupancy
        if ev["direction"] == "IN":
            s.total_in += 1; s.current_occupancy += 1; delta = 1
        else:
            s.total_out += 1; s.current_occupancy -= 1; delta = -1
        s.last_updated = t
        self._log(room, t, delta, before, s.current_occupancy, "event", eid, ev["direction"], ev.get("frame_idx"))
        self._track_interval(room, before, s.current_occupancy, t)
        if s.current_occupancy < 0:
            self.alerts.append({"room_id": room, "type": "NEGATIVE_OCCUPANCY", "timestamp_video_sec": t, "value": s.current_occupancy,
                                "message": "Okupansi negatif: okupansi awal terlalu rendah, event terlewat, atau arah salah. Nilai TIDAK diubah otomatis."})
        return True

    def correct(self, room: str, new_value: int, reason: str, t: float, by: str = "pengguna") -> None:
        if not reason.strip():
            raise ValueError("alasan koreksi wajib diisi")
        s = self.rooms[room]
        before = s.current_occupancy
        s.current_occupancy, s.corrected, s.last_updated = int(new_value), True, t
        self.corrections.append({"room_id": room, "timestamp_video_sec": t, "before": before, "after": int(new_value), "reason": reason, "by": by})
        self._log(room, t, int(new_value) - before, before, int(new_value), "manual_correction", None, reason)
        self._track_interval(room, before, int(new_value), t)

    def finalize(self, t_end: float) -> None:
        """Tutup interval terisi yang masih berjalan pada akhir pemrosesan (ditandai open)."""
        for room, start in list(self._open.items()):
            if start is not None:
                self.intervals.append({"room_id": room, "start_sec": start, "end_sec": t_end, "duration_sec": round(t_end - start, 3), "open": True})
                self._open[room] = None

    def snapshot(self) -> list[dict[str, Any]]:
        return [{"room_id": s.room_id, "initial_occupancy": s.initial_occupancy, "total_in": s.total_in, "total_out": s.total_out,
                 "current_occupancy": s.current_occupancy, "last_updated": s.last_updated, "corrected": int(s.corrected)} for s in self.rooms.values()]


def replay(events: list[dict[str, Any]], room_ids: list[str], initial: dict[str, int], initial_set_by_user: bool, t_end: float) -> OccupancyManager:
    om = OccupancyManager(room_ids, initial, initial_set_by_user)
    for e in sorted(events, key=lambda x: (x["frame_idx"], x["event_id"])):
        om.apply_event(e)
    om.finalize(t_end)
    return om

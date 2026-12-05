"""Dashboard statis (satu berkas HTML, tanpa dependensi) dari SQLite. Dapat dibuka langsung di browser."""
from __future__ import annotations

import html
import sqlite3
from pathlib import Path

from src.crossing_eval import fmt_ts
from src.dashboard_data import list_runs, load_overview, warnings_for

CSS = """
body{font-family:Segoe UI,Arial,sans-serif;background:#f4f5f7;color:#1f2933;margin:0;padding:24px}
.wrap{max-width:1100px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}
.sub{color:#52606d;font-size:13px;margin-bottom:14px}
.warn{background:#fff7e0;border:1px solid #f0c75e;border-radius:6px;padding:10px 14px;font-size:13px;margin-bottom:6px}
.warn.demo{background:#fde8e8;border-color:#e08a8a}
.kpis{width:100%;border-spacing:10px 0;margin:10px -10px}.kpi{background:#fff;border:1px solid #d9dee4;border-radius:8px;padding:12px 14px;width:20%}
.kpi .v{font-size:28px;font-weight:600}.kpi .l{font-size:12px;color:#52606d}
table.t{width:100%;border-collapse:collapse;background:#fff;border:1px solid #d9dee4;font-size:13px}
table.t th{background:#eef1f4;text-align:left;padding:7px 9px;border-bottom:1px solid #d9dee4}
table.t td{padding:6px 9px;border-bottom:1px solid #eef1f4}
.b{display:inline-block;border-radius:10px;padding:1px 9px;font-size:12px;color:#fff}
.in{background:#2f9e5b}.out{background:#d64545}.unc{background:#d99100}.nc{background:#8795a1}.on{background:#2f9e5b}.off{background:#8795a1}.occ{background:#a8561c}
.chart{background:#fff;border:1px solid #d9dee4;border-radius:8px;padding:8px;margin-bottom:10px}
.note{font-size:12px;color:#52606d}.neg{color:#d64545;font-weight:600}
"""
BADGE = {"IN": "in", "OUT": "out", "UNCERTAIN": "unc", "NO_CROSSING": "nc"}


def _e(x) -> str:
    return html.escape(str(x))


def _step_chart(room: str, hist: list[dict], t_end: float, w: int = 1050, h: int = 120) -> str:
    pts = [(r["timestamp_video_sec"], r["after"]) for r in hist if r["room_id"] == room]
    if not pts:
        return ""
    ys = [p[1] for p in pts] + [0]
    lo, hi = min(ys + [0]), max(ys + [1])
    pad = 26
    X = lambda t: pad + (w - 2 * pad) * t / max(t_end, 1)
    Y = lambda v: h - 18 - (h - 34) * (v - lo) / max(hi - lo, 1)
    d, cur = f"M{X(0):.1f},{Y(pts[0][1]):.1f}", pts[0][1]
    for t, v in pts[1:]:
        d += f" L{X(t):.1f},{Y(cur):.1f} L{X(t):.1f},{Y(v):.1f}"; cur = v
    d += f" L{X(t_end):.1f},{Y(cur):.1f}"
    ticks = "".join(f'<text x="{X(t):.0f}" y="{h-3}" font-size="10" fill="#52606d">{fmt_ts(t)[3:]}</text>' for t in range(0, int(t_end), 300))
    yt = "".join(f'<text x="2" y="{Y(v)+3:.0f}" font-size="10" fill="#52606d">{v}</text><line x1="{pad}" x2="{w-pad}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#e3e8ee"/>' for v in range(lo, hi + 1))
    return (f'<div class="chart"><div class="note"><b>{_e(room)}</b> - estimasi okupansi terhadap waktu video (garis tebal = 0)</div>'
            f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{yt}<line x1="{pad}" x2="{w-pad}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#9aa5b1" stroke-width="1.5"/>'
            f'<path d="{d}" fill="none" stroke="#2b6cb0" stroke-width="2"/>{ticks}</svg></div>')


def render(con: sqlite3.Connection, run_id: str) -> str:
    ov = load_overview(con, run_id)
    k, run, v = ov["kpi"], ov["run"], ov["video"]
    out = [f"<!doctype html><html lang='id'><head><meta charset='utf-8'><title>Dashboard Okupansi Kost</title><style>{CSS}</style></head><body><div class='wrap'>",
           "<h1>Dashboard Okupansi Kost (prototipe)</h1>",
           f"<div class='sub'>Run: <b>{_e(run_id)}</b> &middot; model {_e(run['model_tag'])} + {_e(run['tracker'])} &middot; sumber {_e(v['source_video_id'])} ({v['width']}&times;{v['height']}, {v['duration_sec']:.0f} dtk video) &middot; dibuat {_e(run['created_at'])}</div>"]
    ws = warnings_for(ov)
    out.append(f"<div class='warn{' demo' if ws[0].startswith('DEMO') else ''}'><b>Baca dulu:</b><ul style='margin:4px 0 0 18px;padding:0'>" + "".join(f"<li>{_e(w)}</li>" for w in ws) + "</ul></div>")
    out.append("<table class='kpis'><tr>" + "".join(
        f"<td class='kpi'><div class='v'>{val}</div><div class='l'>{lab}</div></td>" for val, lab in [
            (f"{k['rooms_monitored']} / {k['rooms_total']}", "Kamar dimonitor (pintu aktif)"), (k["estimated_total"], "Estimasi total penghuni (relatif)"),
            (k["total_in"], "Orang masuk (IN) terhitung"), (k["total_out"], "Orang keluar (OUT) terhitung"), (k["uncertain"], "Event UNCERTAIN (perlu cek)")]) + "</tr></table>")
    out.append("<h2>Status pintu</h2><table class='t'><tr><th>Pintu</th><th>Kamar</th><th>Visibilitas</th><th>Status</th><th>Keterangan</th></tr>")
    for d in ov["doors"]:
        cls = "on" if d["enabled"] and d["validated"] else "off"
        out.append(f"<tr><td><b>{d['door_id']}</b></td><td>{d['room_id']}</td><td>{_e(d['visibility_label'])}</td><td><span class='b {cls}'>{_e(d['status'])}</span></td><td>{_e(d['note'])}</td></tr>")
    out.append("</table><h2>Okupansi per kamar</h2><table class='t'><tr><th>Kamar</th><th>Pintu</th><th>IN</th><th>OUT</th><th>Okupansi awal</th><th>Estimasi saat ini</th><th>Jenis nilai</th><th>Terakhir berubah</th><th>Total waktu kamar terisi*</th></tr>")
    for r in ov["rooms"]:
        if not r["monitored"]:
            out.append(f"<tr><td>{r['room_id']}</td><td>{r['door_id']}</td><td colspan='7' class='note'>tidak dipantau (pintu nonaktif)</td></tr>"); continue
        cur = f"<span class='neg'>{r['current_occupancy']}</span>" if r["current_occupancy"] < 0 else str(r["current_occupancy"])
        last = fmt_ts(r["last_updated"]) if r["last_updated"] is not None else "-"
        out.append(f"<tr><td><b>{r['room_id']}</b></td><td>{r['door_id']}</td><td>{r['total_in']}</td><td>{r['total_out']}</td><td>{r['initial_occupancy']}</td><td><b>{cur}</b></td><td>{_e(r['mode'])}</td><td>{last}</td><td>{r['occupied_total_sec']:.0f} dtk</td></tr>")
    out.append("</table><div class='note'>*Durasi dihitung pada tingkat KAMAR (jumlah &gt; 0), bukan durasi individu. Interval yang belum ditutup dihitung sampai akhir video.</div>")
    t_end = v["duration_sec"]
    out.append("<h2>Grafik okupansi</h2>")
    for r in ov["rooms"]:
        if r["monitored"]:
            out.append(_step_chart(r["room_id"], ov["history"], t_end) or f"<div class='note'>{r['room_id']}: belum ada perubahan okupansi.</div>")
    out.append("<h2>Riwayat aktivitas (event)</h2><table class='t'><tr><th>Waktu video</th><th>Pintu</th><th>Kamar</th><th>Arah</th><th>Status</th><th>Alasan</th><th>Skor bukti*</th><th>Tinjauan</th></tr>")
    for e in reversed(ov["events"]):
        hint = f" (dugaan {e['direction_hint']})" if e["direction_hint"] else ""
        out.append(f"<tr><td>{e['time_label']}</td><td>{e['door_id']}</td><td>{e['room_id']}</td><td><span class='b {BADGE[e['direction']]}'>{e['direction']}</span>{_e(hint)}</td><td>{e['event_status']}</td><td>{_e(e['reason'])}</td><td>{e['confidence']:.2f}</td><td>{e['review_status']}</td></tr>")
    if not ov["events"]:
        out.append("<tr><td colspan='8' class='note'>Belum ada event.</td></tr>")
    out.append("</table><div class='note'>*Skor bukti = heuristik (jumlah observasi &times; keyakinan deteksi), BUKAN probabilitas. Event UNCERTAIN tidak mengubah okupansi. 'Tinjauan' NOT_REVIEWED = belum diperiksa manusia.</div>")
    if ov["alerts"]:
        out.append("<h2>Peringatan ketidaksesuaian</h2><table class='t'><tr><th>Waktu video</th><th>Kamar</th><th>Jenis</th><th>Nilai</th></tr>")
        for a in ov["alerts"][:30]:
            out.append(f"<tr><td>{fmt_ts(a['timestamp_video_sec'])}</td><td>{a['room_id']}</td><td>{a['type']}</td><td class='neg'>{a['value']}</td></tr>")
        out.append("</table><div class='note'>Penyebab umum: okupansi awal belum diisi, event terlewat, atau arah salah. Nilai tidak diubah otomatis; gunakan koreksi manual bila perlu.</div>")
    if ov["corrections"]:
        out.append("<h2>Koreksi manual</h2><table class='t'><tr><th>Waktu</th><th>Kamar</th><th>Sebelum</th><th>Sesudah</th><th>Alasan</th></tr>" + "".join(
            f"<tr><td>{fmt_ts(c['timestamp_video_sec'])}</td><td>{c['room_id']}</td><td>{c['before']}</td><td>{c['after']}</td><td>{_e(c['reason'])}</td></tr>" for c in ov["corrections"]) + "</table>")
    out.append("<h2>Perbandingan run (deskriptif)</h2><table class='t'><tr><th>Run</th><th>Track</th><th>IN</th><th>OUT</th><th>UNCERTAIN</th><th>FPS deteksi (CPU)</th></tr>")
    for r in list_runs(con):
        o2 = load_overview(con, r["run_id"])
        out.append(f"<tr><td>{r['run_id']}</td><td>{o2['results'].get('n_tracks','-')}</td><td>{o2['counts'].get('IN',0)}</td><td>{o2['counts'].get('OUT',0)}</td><td>{o2['counts'].get('UNCERTAIN',0)}</td><td>{o2['results'].get('detector_fps_end_to_end','-'):.2f}</td></tr>" if isinstance(o2['results'].get('detector_fps_end_to_end'), (int, float)) else f"<tr><td>{r['run_id']}</td><td colspan='5'>-</td></tr>")
    out.append("</table><div class='note'>Tanpa ground truth, selisih antar model bukan bukti model mana yang lebih akurat.</div>")
    out.append("<h2>Keterbatasan</h2><ul class='note'><li>Pintu aktif: D1, D3, D4. D3 tidak mendapat satu pun deteksi pada video ini, jadi tidak ada bukti D3 dapat menghitung.</li>"
               "<li>D4 tertutup lemari di bagian lantainya: IN/OUT dihitung secara INFERENSI (orang menghilang atau muncul di mulut pintu) dan harus dilaporkan terpisah dari D1. D2 tidak dipantau.</li>"
               "<li>Pada sebagian event D1 kaki orang terpotong tepi bawah frame, sehingga titik acuan bawah-tengah kurang andal; hasil berubah cukup besar bila titik acuan diganti (uji sensitivitas).</li>"
               "<li>Sistem tidak mengenali identitas dan tidak menghitung durasi individu.</li></ul></div></body></html>")
    return "".join(out)


def export(db_path: str | Path, run_id: str, out_path: str | Path) -> Path:
    from src.database import connect
    con = connect(db_path)
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render(con, run_id), encoding="utf-8")
    con.close()
    return p

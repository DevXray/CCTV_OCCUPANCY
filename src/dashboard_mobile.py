"""Dashboard 'KostGuard' (gaya mobile) dari SQLite: satu berkas HTML tanpa dependensi (CSS & ikon inline, JS ES5).

Mengikuti tata letak mockup KostGuard (Beranda / Aktivitas / Pengaturan), tetapi isinya JUJUR terhadap data:
tanpa identitas orang (#ID), tanpa timer per individu, tanpa klaim 'live'/'valid'. Okupansi = estimasi tingkat kamar.
"""
from __future__ import annotations

import html
import sqlite3
from pathlib import Path

from src.crossing_eval import fmt_ts
from src.dashboard_data import load_overview, warnings_for

IC = {
    "in": "M17 7 7 17M17 17H7V7", "out": "M7 7h10v10M7 17 17 7", "chev": "m9 18 6-6-6-6", "x": "M18 6 6 18M6 6l12 12",
    "cam": "M2 7h12v10H2zM22 7l-6 4v2l6 4z", "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
    "warn": "M12 3 2 21h20L12 3zM12 10v5M12 18h.01", "shield": "M12 2 4 5v6c0 5 3.5 9 8 11 4.5-2 8-6 8-11V5l-8-3zM9 12l2 2 4-4",
    "home": "M3 3h8v8H3zM13 3h8v5h-8zM13 10h8v11h-8zM3 13h8v8H3z", "hist": "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2",
    "tune": "M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M16 4v4M10 10v4M18 16v4", "door": "M6 3h12v18H6zM14 12h.01", "lock": "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
}


def icon(name: str, size: int = 18, cls: str = "") -> str:
    return (f'<svg class="ic {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{IC[name]}"/></svg>')


def _e(x) -> str:
    return html.escape(str(x))


REASON = {
    "terkonfirmasi": None,
    "hilang_di_ambang_tanpa_menyeberang": "Hilang tepat di ambang pintu",
    "muncul_di_ambang_tanpa_menyeberang": "Muncul tepat di ambang pintu",
    "hilang_setelah_menyeberang": "Hilang setelah melewati ambang",
    "muncul_di_dekat_ambang": "Muncul dekat ambang pintu",
    "kemungkinan_duplikat_cooldown": "Kemungkinan terhitung ganda",
    "melintas_di_koridor_tanpa_menyentuh_ambang": "Hanya melintas di koridor",
    "inferensi_menghilang_di_ambang": "Menghilang di mulut pintu (inferensi)",
    "inferensi_muncul_di_ambang": "Muncul dari mulut pintu (inferensi)",
}

CSS = """
*{box-sizing:border-box}html,body{margin:0;padding:0;background:#F8FAFC}
body{font-family:Inter,'Segoe UI',Roboto,Arial,sans-serif;font-size:14px;line-height:20px;color:#131b2e;-webkit-text-size-adjust:100%}
.shell{max-width:420px;margin:0 auto;padding:80px 16px 92px;position:relative}
.preview .shell{padding-top:12px;padding-bottom:12px}
.hdr{position:fixed;top:0;left:0;right:0;z-index:50;background:rgba(255,255,255,.94);box-shadow:0 1px 8px rgba(0,0,0,.05)}
.preview .hdr,.preview .nav{position:static}
.hdr .in{max-width:420px;margin:0 auto;height:80px;padding:0 16px}
.t{display:table;width:100%}.c{display:table-cell;vertical-align:middle}.r{text-align:right}
.brand{font-weight:700;font-size:15px;letter-spacing:-.01em}.sub{font-size:12px;color:#64748B;line-height:14px}
.logo{display:inline-block;width:34px;height:34px;border-radius:10px;background:#2563eb;color:#fff;text-align:center;padding-top:6px;margin-right:8px;vertical-align:middle}
.pill{display:inline-block;border-radius:999px;padding:3px 10px;font:600 11px 'JetBrains Mono',Consolas,monospace}
.pill.amber{background:#FFFBEB;color:#B45309}.pill.green{background:#ECFDF5;color:#10B981}.pill.grey{background:#F3F4F6;color:#6B7280}.pill.blue{background:#dbe1ff;color:#004ac6}
.card{background:#fff;border-radius:12px;box-shadow:0 1px 3px rgba(15,23,42,.06);overflow:hidden;margin-bottom:16px}
.pad{padding:12px}.mono{font-family:'JetBrains Mono',Consolas,monospace}
.over{font-size:11px;line-height:14px;letter-spacing:.06em;font-weight:600;color:#64748B;text-transform:uppercase}
.kpi{font:700 28px/34px 'Plus Jakarta Sans',Inter,sans-serif;letter-spacing:-.01em}
.kcell{width:50%;padding:12px;vertical-align:top}.kcell+.kcell{border-left:1px solid #E2E8F0}
.foot{background:#F1F5F9;padding:6px 12px;font:500 11px 'JetBrains Mono',Consolas,monospace;color:#434655}
h2{font:700 15px/20px 'Plus Jakarta Sans',Inter,sans-serif;margin:0}
.sec{margin:4px 0 16px}.sech{margin-bottom:8px}
.grid2{display:table;width:100%;border-spacing:12px 0;margin:0 -12px;width:calc(100% + 24px)}
.rc{display:table-cell;width:50%;vertical-align:top}
.room{background:#fff;border-radius:8px;padding:12px;box-shadow:0 1px 2px rgba(15,23,42,.08);cursor:pointer;min-height:176px}
.room.off{background:rgba(241,245,249,.6)}
.rn{font:700 15px/20px 'Plus Jakarta Sans',Inter,sans-serif}
.big{font:700 28px/34px 'Plus Jakarta Sans',Inter,sans-serif}
.g{color:#10B981}.gr{color:#6B7280}.w{color:#B45309}.bl{color:#004ac6}
.box{background:rgba(241,245,249,.8);border-radius:6px;padding:6px;margin-top:6px;font:500 11px/15px 'JetBrains Mono',Consolas,monospace;color:#434655}
.lnk{font-size:11px;color:#64748B;font-weight:500;padding-top:6px}
.corr{background:#F1F5F9;border-radius:8px;padding:8px 12px;margin:12px 0;font:600 10px 'JetBrains Mono',Consolas,monospace;color:#64748B;text-transform:uppercase;letter-spacing:.05em}
.ev{padding:12px;border-top:1px solid #E2E8F0}.ev:first-child{border-top:0}
.ico{display:inline-block;width:32px;height:32px;border-radius:50%;text-align:center;padding-top:6px}
.ico.in{background:#ECFDF5;color:#10B981}.ico.out{background:#dbe1ff;color:#004ac6}.ico.unc{background:#FFFBEB;color:#B45309}
.evt{font-weight:600}.chip{display:inline-block;background:#F1F5F9;color:#434655;font:600 11px 'JetBrains Mono',Consolas,monospace;padding:1px 6px;border-radius:4px;margin-left:4px}
.bdg{display:inline-block;border-radius:999px;font:600 10px 'JetBrains Mono',Consolas,monospace;padding:2px 8px;margin-top:4px}
.bdg.ok{background:#F3F4F6;color:#434655}.bdg.unc{background:#FFFBEB;color:#B45309}.bdg.nc{background:#F3F4F6;color:#6B7280}
.note{font-size:12px;color:#64748B}
.chips{margin:0 -16px;padding:0 16px 6px;white-space:nowrap;overflow-x:auto}
.cp{display:inline-block;border:0;border-radius:999px;padding:6px 14px;margin-right:8px;background:#fff;color:#434655;font:500 12px Inter,sans-serif;box-shadow:0 1px 2px rgba(15,23,42,.08);cursor:pointer}
.cp.on{background:#004ac6;color:#fff}
.seg{display:table;width:100%;background:#F1F5F9;border-radius:12px;padding:4px;margin:8px 0 12px}
.sg{display:table-cell;text-align:center;padding:6px 4px;border-radius:8px;font:500 12px Inter,sans-serif;color:#64748B;cursor:pointer}
.sg.on{background:#fff;color:#131b2e;font-weight:600;box-shadow:0 1px 2px rgba(15,23,42,.08)}
.sum{display:table;width:100%;border-spacing:8px 0;margin:0 -8px;width:calc(100% + 16px)}
.sm{display:table-cell;padding:8px;border-radius:8px;vertical-align:top}
.nav{position:fixed;left:0;right:0;bottom:0;z-index:50;background:rgba(255,255,255,.95);box-shadow:0 -2px 8px rgba(15,23,42,.05)}
.nav .t{max-width:420px;margin:0 auto;height:64px;table-layout:fixed}
.nv{display:table-cell;text-align:center;vertical-align:middle;color:#64748B;font:500 10px Inter,sans-serif;cursor:pointer}
.nv.on{color:#2563eb;font-weight:600}.nv .ic{display:block;margin:0 auto 2px}
.view{display:none}.view.on{display:block}
.modal{display:none;position:fixed;left:0;right:0;top:0;bottom:0;z-index:80;background:rgba(40,48,68,.4)}
.modal.on{display:block}.sheet{position:absolute;left:0;right:0;bottom:0;margin:0 auto;max-width:420px;background:#fff;border-radius:16px 16px 0 0;padding:16px;max-height:85%;overflow-y:auto}
.hide{display:none!important}
.warnbox{background:#FFFBEB;border:1px solid #F5D78A;border-radius:12px;padding:10px 12px;font-size:12px;color:#7a4b00;margin-bottom:16px}
.warnbox ul{margin:4px 0 0 16px;padding:0}
.btn{display:block;width:100%;border:0;border-radius:8px;background:#2563eb;color:#fff;padding:10px;font:600 15px 'Plus Jakarta Sans',Inter,sans-serif;margin-top:12px;cursor:pointer}
.kv{padding:8px 0;border-top:1px solid #E2E8F0;font-size:13px}.kv:first-child{border-top:0}
"""

JS = """
(function(){
function $(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s));}
function show(tab){$('.view').forEach(function(v){v.className='view'+(v.getAttribute('data-view')===tab?' on':'');});
 $('.nv').forEach(function(n){n.className='nv'+(n.getAttribute('data-tab')===tab?' on':'');});window.scrollTo(0,0);}
$('.nv').forEach(function(n){n.addEventListener('click',function(){show(n.getAttribute('data-tab'));});});
$('[data-goto]').forEach(function(n){n.addEventListener('click',function(){show(n.getAttribute('data-goto'));});});
var room='all',typ='all';
function apply(){var tot=0;$('.grp').forEach(function(g){var k=0;$('.ev[data-room]',g).forEach(function(c){
 var ok=(room==='all'||c.getAttribute('data-room')===room)&&(typ==='all'||c.getAttribute('data-type')===typ);
 c.className=c.className.replace(' hide','')+(ok?'':' hide');if(ok){k++;tot++;}});
 g.querySelector('.gc').textContent=k+' log';g.className='grp'+(k?'':' hide');});
 document.getElementById('empty').className='card pad note'+(tot?' hide':'');}
$('.rchip').forEach(function(b){b.addEventListener('click',function(){room=b.getAttribute('data-room');
 $('.rchip').forEach(function(x){x.className='cp rchip'+(x===b?' on':'');});apply();});});
$('.tchip').forEach(function(b){b.addEventListener('click',function(){typ=b.getAttribute('data-type');
 $('.tchip').forEach(function(x){x.className='sg tchip'+(x===b?' on':'');});apply();});});
$('[data-open]').forEach(function(n){n.addEventListener('click',function(){document.getElementById('m'+n.getAttribute('data-open')).className='modal on';});});
$('.modal').forEach(function(m){m.addEventListener('click',function(e){if(e.target===m||e.target.getAttribute('data-close')){m.className='modal';}});});
show(document.body.getAttribute('data-initial')||'beranda');
})();
"""


def _event_row(e: dict, big: bool = False) -> str:
    d, st = e["direction"], e["event_status"]
    room = "K" + e["room_id"][-2:]
    if d == "IN":
        cls, ico, title, sub = "in", "in", "Orang masuk", REASON.get(e["reason"]) or "Koridor → masuk pintu"
    elif d == "OUT":
        cls, ico, title, sub = "out", "out", "Orang keluar", REASON.get(e["reason"]) or "Keluar kamar → koridor"
    elif d == "UNCERTAIN":
        hint = {"IN": "dugaan masuk", "OUT": "dugaan keluar"}.get(e["direction_hint"] or "", "arah tidak pasti")
        cls, ico, title, sub = "unc", "warn", "Perlu cek", f"{REASON.get(e['reason'], e['reason'])} ({hint})"
    else:
        cls, ico, title, sub = "unc", "cam", "Hanya melintas", REASON.get(e["reason"], e["reason"])
    badge = ('<span class="bdg unc">PERLU CEK · TIDAK MENGUBAH OKUPANSI</span>' if d == "UNCERTAIN" else
             '<span class="bdg nc">TIDAK DIHITUNG</span>' if d == "NO_CROSSING" else '<span class="bdg ok">' + ('INFERENSI · BELUM DITINJAU' if str(e['reason']).startswith('inferensi') else 'OTOMATIS · BELUM DITINJAU') + '</span>')
    typ = {"IN": "masuk", "OUT": "keluar"}.get(d, "cek")
    return (f'<div class="ev" data-room="{room}" data-type="{typ}"><div class="t"><div class="c" style="width:44px"><span class="ico {cls}">{icon(ico, 18)}</span></div>'
            f'<div class="c"><div class="t"><div class="c"><span class="evt">{title}</span><span class="chip">{room}</span></div>'
            f'<div class="c r mono note" style="width:64px">{e["time_label"][3:]}<br><span style="font-size:10px">video</span></div></div>'
            f'<div class="note">{_e(sub)}</div>{badge}</div></div></div>')


def _room_cards(ov: dict, events: list[dict]) -> tuple[str, str]:
    cards, modals = {}, []
    ivs = ov["intervals"]
    for r in ov["rooms"]:
        rid, n = r["room_id"], r["room_id"][-2:]
        door = next(d for d in ov["doors"] if d["room_id"] == rid)
        mine = [e for e in events if e["room_id"] == rid]
        if not r["monitored"]:
            badge, num, cap, state, panel = '<span class="pill grey">Tidak dipantau</span>', "–", "", "off", \
                '<div class="box">Pintu tertutup lemari: tidak dipantau dan tidak ikut perhitungan.</div>'
            status_txt = "Tidak dipantau"
        else:
            cur = r["current_occupancy"]
            op = next((i for i in ivs if i["room_id"] == rid and i["open"]), None)
            if cur < 0:
                badge, numc, state, status_txt = '<span class="pill amber">Perlu cek</span>', "w", "", "Perlu cek"
            elif cur > 0:
                badge, numc, state, status_txt = '<span class="pill green">Terisi</span>', "g", "", "Terisi"
            else:
                badge, numc, state, status_txt = '<span class="pill grey">Kosong</span>', "gr", "off", "Kosong"
            num, cap = f'<span class="big {numc}">{cur}</span>', '<span class="note"> orang (estimasi)</span>'
            line = f"IN {r['total_in']} · OUT {r['total_out']}"
            extra = (f'<br>Terisi sejak {fmt_ts(op["start_sec"])[3:]} video (tingkat kamar)' if op and op["start_sec"] > 0 else
                     ("<br>Terisi sejak awal video (okupansi awal)" if op else ("<br>Belum ada perlintasan terdeteksi" if not mine else "")))
            if cur < 0:
                extra += "<br>Nilai negatif: okupansi awal belum diatur"
            panel = f'<div class="box">{line}{extra}</div>'
        if not r["monitored"]:
            num = f'<span class="big gr">{num}</span>'
        cards[n] = (f'<div class="room {state}" data-open="{n}"><div class="over">KMR</div><div class="rn">Kamar {n}</div><div style="margin-top:4px">{badge}</div>'
                    f'<div style="margin-top:8px">{num}{cap}</div>{panel}'
                    f'<div class="lnk"><div class="t"><div class="c">{icon("door", 13)} {door["door_id"]} · {_e(door["visibility_label"].split(" (")[0])}</div><div class="c r">{icon("chev", 16)}</div></div></div></div>')
        rows = "".join(_event_row(e) for e in sorted(mine, key=lambda x: -x["timestamp_video_sec"])[:8]) or '<div class="note" style="padding:12px">Belum ada peristiwa untuk kamar ini.</div>'
        occ = [i for i in ivs if i["room_id"] == rid]
        occ_txt = "".join(f'<div class="kv mono">{fmt_ts(i["start_sec"])[3:]} → {fmt_ts(i["end_sec"])[3:]} ({i["duration_sec"]:.0f} dtk){" · masih berjalan" if i["open"] else ""}</div>' for i in occ) or '<div class="note">Belum ada interval terisi.</div>'
        modals.append(f'<div class="modal" id="m{n}"><div class="sheet"><div class="t"><div class="c"><div class="rn" style="font-size:18px">Kamar {n}</div><div class="note">{door["door_id"]} · {_e(door["visibility_label"])}</div></div>'
                      f'<div class="c r"><span class="pill blue" data-close="1" style="cursor:pointer">Tutup</span></div></div>'
                      f'<div class="card pad" style="margin-top:12px;background:#F1F5F9"><div class="t"><div class="c"><div class="over">Status</div><div class="rn">{status_txt}</div></div>'
                      f'<div class="c r"><div class="over">Estimasi</div><div class="big">{r["current_occupancy"] if r["monitored"] else "–"}</div></div></div></div>'
                      f'<div class="over" style="margin:8px 0 4px">Interval kamar terisi (bukan individu)</div>{occ_txt}'
                      f'<div class="over" style="margin:12px 0 4px">Peristiwa terakhir</div><div class="card" style="margin-bottom:8px">{rows}</div>'
                      f'<div class="note">Sistem tidak mengenali identitas dan tidak menghitung durasi per orang.</div>'
                      f'<button class="btn" data-close="1">Tutup</button></div></div>')
    g = (f'<div class="grid2"><div class="rc">{cards["01"]}</div><div class="rc">{cards["02"]}</div></div>'
         f'<div class="corr"><div class="t"><div class="c">{icon("cam", 14)} CCTV-KORIDOR</div><div class="c r">« area pelacakan lintasan »</div></div></div>'
         f'<div class="grid2"><div class="rc">{cards["03"]}</div><div class="rc">{cards["04"]}</div></div>')
    return g, "".join(modals)


def render(con: sqlite3.Connection, run_id: str, initial_tab: str = "beranda", preview: bool = False) -> str:
    ov = load_overview(con, run_id)
    ev, k, v = ov["events"], ov["kpi"], ov["video"]
    t_end = fmt_ts(v["duration_sec"])[3:]
    grid, modals = _room_cards(ov, ev)
    n_mon = k["rooms_monitored"]
    est = k["estimated_total"]
    estc = "w" if est < 0 or ov["alerts"] else "g"
    demo = bool(ov["run"]["is_demo"])
    ws = warnings_for(ov)
    recent = "".join(_event_row(e) for e in sorted(ev, key=lambda x: -x["timestamp_video_sec"])[:4]) or '<div class="note" style="padding:12px">Belum ada peristiwa.</div>'
    cnt = ov["counts"]
    # Aktivitas: dikelompokkan per 5 menit waktu video
    groups: dict[int, list[dict]] = {}
    for e in ev:
        groups.setdefault(int(e["timestamp_video_sec"] // 300), []).append(e)
    grp_html = "".join(
        f'<section class="grp"><div class="t sech"><div class="c over">Menit {fmt_ts(b * 300)[3:]} – {fmt_ts(b * 300 + 300)[3:]}</div><div class="c r mono note gc">{len(es)} log</div></div>'
        f'<div class="card">{"".join(_event_row(e) for e in sorted(es, key=lambda x: -x["timestamp_video_sec"]))}</div></section>'
        for b, es in sorted(groups.items(), reverse=True))
    chips = '<button class="cp rchip on" data-room="all">Semua Kamar</button>' + "".join(f'<button class="cp rchip" data-room="K{i:02d}">Kamar {i:02d}</button>' for i in range(1, 5))
    types = "".join(f'<div class="sg tchip{" on" if t == "all" else ""}" data-type="{t}">{lab}</div>' for t, lab in (("all", "Semua"), ("masuk", "Masuk"), ("keluar", "Keluar"), ("cek", "Perlu cek")))
    doors = "".join(f'<div class="kv"><b>{d["door_id"]}</b> · {d["room_id"]} · {_e(d["visibility_label"])}<br><span class="note">{_e(d["status"])} — {_e(d["note"])}</span></div>' for d in ov["doors"])
    setelan = (f'<div class="card pad"><h2>Baca dulu</h2><ul class="note" style="margin:6px 0 0 16px;padding:0">{"".join(f"<li>{_e(w)}</li>" for w in ws)}</ul></div>'
               f'<div class="card pad"><h2>Status pintu</h2>{doors}</div>'
               f'<div class="card pad"><h2>Sumber data</h2><div class="kv">Run: <span class="mono">{_e(ov["run"]["run_id"])}</span></div>'
               f'<div class="kv">Model: {_e(ov["run"]["model_tag"])} + {_e(ov["run"]["tracker"])}</div>'
               f'<div class="kv">Video: {_e(v["source_video_id"])} ({v["width"]}×{v["height"]}, {v["fps"]:.2f} FPS, {t_end})</div>'
               f'<div class="kv">Okupansi awal: {"diatur pengguna" if ov["initial_set_by_user"] else "belum diatur (nilai relatif)"}</div>'
               f'<div class="kv note">Ubah okupansi awal di configs/occupancy.yaml lalu jalankan ulang <span class="mono">py main.py --stage occupancy</span>.</div></div>')
    warn_top = (f'<div class="warnbox"><b>{"DEMO — data sintetis." if demo else "Hasil otomatis dari rekaman."}</b> Angka belum diverifikasi ground truth dan waktu = waktu relatif video. '
                f'<span data-goto="pengaturan" style="text-decoration:underline;cursor:pointer">Lihat batasan</span></div>')
    body = f"""<body data-initial="{_e(initial_tab)}" class="{'preview' if preview else ''}">
<div class="hdr"><div class="in"><div class="t" style="height:80px"><div class="c"><span class="logo">{icon("shield", 20)}</span><span style="display:inline-block;vertical-align:middle"><span class="brand">KostGuard</span><br><span class="sub">Monitoring Kamar Kost</span></span></div>
<div class="c r"><span class="pill {'amber' if not demo else 'amber'}">{'DEMO' if demo else 'REKAMAN'}</span></div></div></div></div>
<div class="shell">
<div class="view" data-view="beranda">{warn_top}
<div class="card"><div class="t"><div class="kcell c" style="vertical-align:top"><div class="over">Jumlah Kamar</div><div><span class="kpi">{k['rooms_total']:02d}</span> <span class="mono note">Kamar</span></div><div class="note bl">{n_mon} terpantau · {k['rooms_total'] - n_mon} tidak</div></div>
<div class="kcell c" style="vertical-align:top"><div class="over">Estimasi di dalam</div><div><span class="kpi {estc}">{est:02d}</span> <span class="mono note">orang</span></div><div class="note">relatif · bukan hitungan identitas</div></div></div>
<div class="foot"><div class="t"><div class="c">{icon("cam", 14)} CCTV Koridor: {v['fps']:.1f} FPS (rekaman)</div><div class="c r">{icon("clock", 13)} video {t_end}</div></div></div></div>
<div class="sec"><div class="t sech"><div class="c"><h2>Denah 4 Kamar</h2></div><div class="c r"><span class="pill green">{sum(1 for r in ov['rooms'] if r['monitored'] and r['current_occupancy'] > 0)} terisi</span> <span class="pill grey">{sum(1 for r in ov['rooms'] if r['monitored'] and r['current_occupancy'] <= 0)} kosong/cek</span></div></div>
<div class="card pad" style="padding:8px">{grid}</div></div>
<div class="sec"><div class="t sech"><div class="c"><h2>Aktivitas Terbaru</h2></div><div class="c r" data-goto="aktivitas" style="color:#004ac6;font-weight:600;font-size:12px;cursor:pointer">Lihat Semua ›</div></div><div class="card">{recent}</div></div>
<div class="card pad" style="background:#F1F5F9"><div class="t"><div class="c" style="width:30px;color:#2563eb;vertical-align:top">{icon("shield", 20)}</div><div class="c"><b style="font-size:12px">Transparansi Data &amp; Privasi</b><div class="note">Estimasi okupansi dari CCTV koridor (YOLO + ByteTrack). Sistem tidak merekam interior kamar, tidak mengenali identitas, dan hanya menghitung orang yang melewati garis ambang pintu. Hasil otomatis, belum diverifikasi.</div></div></div></div>
</div>
<div class="view" data-view="aktivitas"><div class="t" style="margin:4px 0 12px"><div class="c"><div style="font:700 22px/28px 'Plus Jakarta Sans',Inter,sans-serif">Riwayat Aktivitas</div><div class="note">Log peristiwa masuk &amp; keluar kamar</div></div><div class="c r"><span class="pill grey">video {t_end}</span></div></div>
<div class="chips">{chips}</div><div class="seg">{types}</div>
<div class="card pad"><div class="t"><div class="c" style="width:34%"><div class="over">Total</div><span class="kpi">{len(ev)}</span><div class="note">peristiwa</div></div>
<div class="c"><div class="sum"><div class="sm" style="background:#ECFDF5"><div class="over g">Masuk</div><b class="g" style="font-size:18px">{cnt.get('IN', 0)}</b></div><div class="sm" style="background:#dbe1ff"><div class="over bl">Keluar</div><b class="bl" style="font-size:18px">{cnt.get('OUT', 0)}</b></div><div class="sm" style="background:#FFFBEB"><div class="over w">Cek</div><b class="w" style="font-size:18px">{cnt.get('UNCERTAIN', 0)}</b></div></div></div></div></div>
<div id="groups">{grp_html}</div><div class="card pad note hide" id="empty">Belum ada aktivitas untuk filter ini.</div>
<div class="note">Waktu = waktu relatif video (bukan jam nyata). Peristiwa "Perlu cek" tidak mengubah okupansi.</div></div>
<div class="view" data-view="pengaturan"><div style="font:700 22px/28px 'Plus Jakarta Sans',Inter,sans-serif;margin:4px 0 12px">Pengaturan &amp; Batasan</div>{setelan}</div>
</div>
{modals}
<div class="nav"><div class="t"><div class="nv" data-tab="beranda">{icon("home", 22)}Beranda</div><div class="nv" data-tab="aktivitas">{icon("hist", 22)}Aktivitas</div><div class="nv" data-tab="pengaturan">{icon("tune", 22)}Pengaturan</div></div></div>
<script>{JS}</script></body>"""
    return (f'<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<title>KostGuard</title><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600&family=Plus+Jakarta+Sans:wght@600;700&display=swap" rel="stylesheet">'
            f'<style>{CSS}</style></head>{body}</html>')


def export(db_path: str | Path, run_id: str, out_path: str | Path, initial_tab: str = "beranda", preview: bool = False) -> Path:
    from src.database import connect
    con = connect(db_path)
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render(con, run_id, initial_tab, preview), encoding="utf-8")
    con.close()
    return p

import re, subprocess, tempfile
from pathlib import Path
from _h import ROOT, check, done
from src.dashboard_mobile import render
from src.database import connect

con = connect(ROOT / "database" / "occupancy.db")
h = render(con, "yolo26s_bytetrack")
check("memuat tiga tab (Beranda, Aktivitas, Pengaturan)", all(x in h for x in ('data-view="beranda"', 'data-view="aktivitas"', 'data-view="pengaturan"')))
check("denah 4 kamar (Kamar 01-04)", all(f"Kamar {i:02d}" in h for i in range(1, 5)))
check("D2/D4 ditandai tidak dipantau karena lemari", h.count("Tidak dipantau") >= 2 and "tertutup lemari" in h)
check("tanpa identitas: tidak ada 'Individu #'", "Individu #" not in h and "Daftar Individu" not in h)
check("tanpa timer per individu (timer-clock)", "timer-clock" not in h)
check("tanpa klaim palsu: 'VALID (ByteTrack)', '30 FPS', 'ONLINE', 'EXIT CONFIRMED'", not any(x in h for x in ("VALID (ByteTrack)", "30 FPS", "ONLINE", "EXIT CONFIRMED")))
check("memuat peringatan hasil otomatis dan waktu relatif", "belum diverifikasi" in h and "waktu relatif video" in h)
check("badge peristiwa menyatakan belum ditinjau", "OTOMATIS · BELUM DITINJAU" in h)
check("FPS yang ditampilkan berasal dari video (12.1), bukan angka karangan", "12.1 FPS" in h)
n_ev = con.execute("SELECT COUNT(*) FROM events WHERE run_id='yolo26s_bytetrack'").fetchone()[0]
check("tiap event tampil di Aktivitas", len(re.findall(r'class="ev" data-room=', h.split('data-view="aktivitas"')[1].split('data-view="pengaturan"')[0])) == n_ev)
# run dengan UNCERTAIN
h2 = render(con, "yolo26n_bytetrack")
check("UNCERTAIN tampil sebagai 'Perlu cek' dan tidak mengubah okupansi", "Perlu cek" in h2 and "TIDAK MENGUBAH OKUPANSI" in h2)
check("modal tiap kamar tersedia", all(f'id="m0{i}"' in h for i in range(1, 5)))
# JS: sintaks valid (node --check)
js = re.search(r"<script>(.*?)</script>", h, re.S).group(1)
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "x.js"
    p.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
    check("JS valid (node --check)", r.returncode == 0)
check("JS tanpa sintaks ES6 (sesuai ES5)", "=>" not in js and "`" not in js and "let " not in js and "const " not in js)
check("HTML seimbang (tag penutup)", h.strip().endswith("</html>") and h.count("<div") == h.count("</div>"))
done()

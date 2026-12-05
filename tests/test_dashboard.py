import runpy, sys, tempfile
from pathlib import Path
from unittest.mock import MagicMock
from _h import ROOT, check, done
from src.dashboard_html import render
from src.database import connect

con = connect(ROOT / "database" / "occupancy.db")
h = render(con, "yolo26s_bytetrack")
check("HTML berisi judul dan status pintu", "Dashboard Okupansi Kost" in h and "Status pintu" in h)
check("HTML memuat peringatan keluaran sistem bukan akurasi", "bukan akurasi" in h)
check("HTML memuat peringatan waktu relatif dan segmen", "waktu relatif video" in h and "segmen" in h)
check("HTML menandai D2 nonaktif dan D4 sebagai INFERENSI (tertutup lemari)", h.count("NONAKTIF") >= 1 and "INFERENSI" in h and "tertutup lemari" in h)
check("HTML membedakan estimasi otomatis vs koreksi manual", "estimasi otomatis" in h)
check("HTML tanpa kolom ID track individu", "local_track" not in h and "ID track" not in h and "track_id" not in h)
check("HTML tidak menampilkan durasi individu", "individu" in h and "durasi individu" in h.lower())
check("HTML menyatakan interval kamar bukan individu", "tingkat KAMAR" in h)
check("HTML valid secara dasar (tag penutup)", h.strip().endswith("</html>") and h.count("<table") == h.count("</table>"))
check("run lain dapat dirender", len(render(con, "yolo26n_bytetrack")) > 1000)
# uji asap Streamlit dengan modul palsu (hanya memastikan kode kita tidak error; API Streamlit asli belum diuji di sini)
st = MagicMock()
st.columns.side_effect = lambda n: [MagicMock() for _ in range(n)]
st.sidebar.selectbox.side_effect = lambda label, opts: opts[-1]
st.multiselect.side_effect = lambda label, opts, default=None: default
sys.modules["streamlit"] = st
runpy.run_path(str(ROOT / "dashboard" / "app.py"), run_name="__main__")
check("dashboard/app.py berjalan sampai akhir (modul streamlit palsu)", st.dataframe.call_count >= 3)
done()

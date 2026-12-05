# CCTV Room Occupancy Monitoring — PHASE 0-6 (Geometri, Deteksi, Tracking, Perlintasan, Okupansi, Dashboard)

Doorway-based people counting dan estimasi okupansi kamar kost dengan YOLO26 + ByteTrack.
Tanpa identifikasi individu: tidak ada ReID, Global ID, OSNet, atau durasi per orang.
**Status PHASE 2-6: kode selesai dan diuji (unit + data nyata), tetapi BELUM ADA bukti akurasi: ground truth perlintasan belum dilabeli.** Status: PHASE 0 selesai (geometri pintu dipertahankan pengguna: hanya poligon pintu). PHASE 1: deteksi YOLO26n/s, alat pelabelan GT, dan evaluasi P/R/F1 siap; **P/R/F1 baru ada setelah GT manual dilabeli**.

## Instalasi (Windows, Python 3.11)
```bat
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
```
Pasang `opencv-python` biasa (bukan `-headless`) agar jendela annotator dapat tampil.

## Perintah
```bat
py main.py --stage annotate-doors            :: annotator interaktif (klik mouse), menulis configs/doors.json
py main.py --stage annotate-doors --reset    :: mulai dari konfigurasi kosong (yang lama di-backup)
py main.py --stage preview-doors             :: render outputs/evaluations/door_preview.png + validasi (tanpa GUI)
py main.py --stage validate-doors            :: tabel status pintu + daftar masalah
py tests/test_door_config.py                 :: 36 uji
py tests/test_door_annotator.py              :: 27 uji
```

## Tombol annotator
`1-4` pilih pintu · `l` garis ambang (2 klik) · `c` corridor_zone · `i` inside_zone (klik titik, Enter = selesai) ·
`u`/klik-kanan undo · `x` hapus elemen · `v` ganti visibility · `m` nama kamar · **`g` nyatakan geometri valid** ·
**`e` aktifkan pintu (hanya bila valid)** · `a/d` ±12 frame · `[ ]` ±120 frame · `s` simpan · `q` keluar.

Aturan keselamatan (diterapkan kode dan diuji): semua pintu `enabled=false`; pintu hanya bisa `enabled` bila `validated` dan geometri
lengkap; **mengubah geometri otomatis membatalkan `validated` dan `enabled`**; pintu tanpa garis ambang tidak bisa divalidasi.

## Temuan inspeksi set1.mp4
- 854×480, H.264, 13.521 frame, **12,056 FPS**, ±1121 detik.
- **Bukan rekaman kontinu**: jam OSD melompat (21:22:45 → 23:48:54 dalam 18,7 menit video). Kontinuitas tracking dan okupansi
  antarsegmen tidak dijamin; rumus H(t) = H(t-1) + IN − OUT tidak valid melewati celah rekaman.
- Kondisi pintu berubah: pintu D1 tertutup di awal, terbuka ±22:55–23:43, tertutup lagi di akhir.

## Inventaris pintu (koordinat piksel asli; geometri = KANDIDAT dari inspeksi visual dengan grid dan zoom)
Dikonfirmasi pengguna. Koreksi: **L3 dan R1 BUKAN pintu**; R3 adalah pintu dan dipetakan sebagai D4.

| ID | Struktur | visibility | Geometri | Catatan |
|---|---|---|---|---|
| D1 | L2: besar, kiri-kedua | limited | ambang + koridor + inside | ambang bawah terpotong tepi frame (±70 px terlihat) |
| D2 | R4: dinding kanan jauh | partial_occlusion | hanya inside (bagian terlihat) | bawah daun pintu terpotong tepi lemari (y≈130) |
| D3 | L4: biru kiri | limited | ambang + koridor + inside | lebar ±14 px; 0 deteksi kedua model di sampel |
| D4 | R3: dinding kanan jauh | partial_occlusion | hanya inside (bagian terlihat) | menyentuh tepi atas frame; bawah di balik lemari |

D2 dan D4 sama-sama tertutup lemari: dievaluasi TERPISAH dan, sebagaimana adanya, tidak dapat divalidasi/diaktifkan.
Struktur bukan pintu / belum dipetakan (`unassigned_structures`): L3 (bukan pintu), R1 (bukan pintu), L1, L5/L6, R2.
`room_name` sengaja null: pemetaan nama kamar dilakukan pengguna.

## PHASE 1 — Deteksi YOLO26 dan ground truth
```bat
py main.py --stage detect --model all --latency   :: YOLO26n + YOLO26s pada seluruh video (CPU), latensi batch=1
py main.py --stage compare-models                 :: perbandingan DESKRIPTIF n vs s + lembar kasus tidak sepakat
py main.py --stage sample-gt                      :: pilih ±120 frame bertingkat + rakit alat pelabelan
py main.py --stage build-labeler                  :: rakit ulang alat (label di CSV ikut dimuat)
:: ... labeli di browser: outputs/labeler/labeler.html, ekspor CSV, taruh di data/ground_truth/ ...
py main.py --stage eval-detection                 :: Precision/Recall/F1 + interval bootstrap 95%
py main.py --stage sample-gt-blind                :: AUDIT BUTA: 40 frame dari GT, alat TANPA proposal di outputs/labeler_blind/
py tests/test_detection.py                        :: 28 uji evaluator
py tests/test_gt_sampler.py                       :: 4 uji sampler
py tests/test_labeler_builder.py                  :: 16 uji (termasuk JS -> CSV -> evaluator)
py tests/test_blind_audit.py                      :: 7 uji subset + pembangun audit buta
node tests/labeler_js/test_core.js                :: 18 uji logika alat (Node.js)
cd tests\labeler_js && npm install && cd ..\.. && node tests/labeler_js/test_ui.js   :: 18 uji UI (jsdom)
node tests/labeler_js/test_ui_blind.js            :: 10 uji audit buta + menggambar dua-klik
```
- Deteksi disimpan pada conf ≥ 0,10 (agar tracker nanti dapat memakai deteksi skor rendah) dan dilaporkan pada 0,25.
  Hasil di-cache dan memakai **checkpoint**: bila proses terhenti, jalankan perintah yang sama untuk melanjutkan.
- Timestamp deteksi = waktu relatif video. Waktu nyata (jam OSD) tidak diketahui.
- **Alat pelabelan** (`outputs/labeler/`): buka `labeler.html` di Chrome/Edge. HTML, CSS, dan JS terpisah; label tersimpan otomatis di browser
  (cadangan: Simpan progres). Mode **buta** (bawaan) menyembunyikan proposal model agar GT tidak membiaskan evaluasi; tinjau proposal
  dengan R setelah melabeli. Setiap kotak mencatat `source` (manual / proposal:...), setiap frame mencatat `labeling_mode`.
  Folder `outputs/labeler/frames/` berisi gambar orang: jangan dibagikan.
- Sampel GT dipilih BERTINGKAT dari keluaran model (dekat pintu, model tidak sepakat, conf rendah, orang jelas, kosong). Ini bukan sampel acak
  seragam: angka P/R/F1 menggambarkan sampel itu, bukan seluruh video.
- **Cara membuat kotak** (alat label): TAHAN tombol mouse di pojok kiri-atas orang, SERET ke pojok kanan-bawah, lepas.
  Atau KLIK pojok kiri-atas lalu KLIK pojok kanan-bawah. **Satu klik saja tidak membuat kotak** (akan muncul petunjuk). Esc membatalkan.
  Pastikan alat "Gambar (D)" aktif; di alat "Pilih (V)" menyeret hanya memindahkan kotak yang sudah ada.
- **Audit buta** (`outputs/labeler_blind/`): alat TERPISAH tanpa proposal sama sekali (data proposal tidak dimasukkan), mode terkunci,
  progres di browser terpisah dari label bantuan, ekspor bernama `detection_gt_blind.csv` dan `detection_gt_frames_blind.csv`
  (tidak menimpa label bantuan). Tujuannya mengukur bias pelabelan bantuan dan menemukan orang yang terlewat kedua model.
- Frame kosong yang ditandai selesai ikut dihitung (itulah cara False Positive terukur). Label `ignore` = area ambigu (tidak dihitung FN/FP).


## PHASE 2-6 — Tracking, perlintasan pintu, okupansi, database, dashboard
Semua berjalan dari **deteksi tersimpan** (`outputs/detections/*/detections.npz`), tanpa video dan tanpa YOLO.
```bat
py main.py --stage track --model all            :: ByteTrack -> outputs/tracking/<model>/tracks.csv
py main.py --stage occupancy --model all        :: tracking + perlintasan + okupansi -> database/occupancy.db, outputs/events/
py main.py --stage evaluate --model all         :: lembar tinjauan event; metrik HANYA bila data/ground_truth/crossing_gt.csv ada
py main.py --stage dashboard-html               :: outputs/dashboard.html (tabel teknis, satu berkas, tanpa instalasi)
py main.py --stage dashboard-mobile             :: outputs/kostguard.html (tampilan KostGuard: Beranda/Aktivitas/Pengaturan, lebar ponsel)
py -m streamlit run dashboard/app.py            :: dashboard Streamlit (butuh: py -m pip install -r requirements.txt)
py main.py --stage viz-tracks                   :: lintasan + event di atas frame referensi
py main.py --stage render-video                 :: video beranotasi (butuh data/input/set1.mp4)
```
- **Eksperimen klip tambahan (set2-set4)**: jalankan deteksi dan occupancy per video agar cache tidak saling menimpa. Contoh untuk set2:
  ```bat
  py main.py --stage detect --model all --input videos/set2.mp4 --output-dir outputs/experiments/set2
  py main.py --stage compare-models --input videos/set2.mp4 --output-dir outputs/experiments/set2 --scale-doors-to-input
  py main.py --stage occupancy --model all --input videos/set2.mp4 --output-dir outputs/experiments/set2 --scale-doors-to-input --infer-occluded-doors D2
  ```
  Ulangi dengan `set3` dan `set4`. Run tersimpan dengan ID sumber video masing-masing di `database/occupancy.db`; berkas deteksi, tracking, event,
  dan ringkasan berada di `outputs/experiments/<set>/`. `--scale-doors-to-input` hanya untuk klip dari sudut kamera yang sama.
  D3 dan D4 memakai geometri JSON yang diskalakan ke 848x478. Opsi `--infer-occluded-doors D2` membuat garis ambang sementara dari sisi terbawah
  `inside_zone` dan koridor sintetis ke arah luar; konfigurasi D2 tetap nonaktif/tidak tervalidasi. Event D2 ditandai `experimental_inference` dan
  hasilnya harus diperiksa manual. Hasil event bukan akurasi; evaluasi akurasi butuh GT per video. Bila GT tersedia, simpan pada direktori tersendiri,
  misalnya `data/ground_truth/experiments/set2/`, lalu jalankan `evaluate` dengan `--gt-dir` tersebut.
- **Tracker** (`src/tracker.py`): ByteTrack **implementasi sendiri** (Kalman + asosiasi dua tahap), bukan pembungkus Ultralytics dan belum diverifikasi
  terhadap implementasi resmi. Parameter di `configs/tracker.yaml`. Track yang hilang > `track_buffer` frame **tidak** disambung paksa.
- **Perlintasan** (`src/crossing_state_machine.py`, `src/door_crossing.py`, `configs/crossing.yaml`): hanya pintu `enabled+validated+geometri lengkap` (D1, D3).
  Titik acuan bawah-tengah kotak. IN = koridor -> ambang -> inside; OUT sebaliknya. Terkonfirmasi bila tiap sisi punya >= `min_obs` observasi.
  Track hilang di ambang / menyeberang tanpa cukup bukti = **UNCERTAIN** (dengan `direction_hint`, tidak mengubah okupansi). Melintas di koridor tanpa menyentuh
  ambang = tidak dihitung. Event searah dalam `cooldown_sec` pada track berbeda = UNCERTAIN (kemungkinan track terpecah); arah berlawanan tetap sah.
  `inside_margin_px` memperlebar inside_zone karena orang di dalam kamar tampak di luar poligon daun pintu.
- **Okupansi** (`src/occupancy_manager.py`, `configs/occupancy.yaml`): H(t)=H(t-1)+IN-OUT; hanya event CONFIRMED mengubah nilai; negatif **tidak** dipaksa nol
  (alert); koreksi manual wajib beralasan dan tersimpan; durasi hanya pada tingkat kamar (jumlah > 0), bukan individu.
- **Database** (`src/database.py`): SQLite, event unik per `(run_id, event_id)`, run bersifat idempoten.
- **Evaluasi** (`src/crossing_eval.py`): format GT `timestamp,door_id,ground_truth_direction,person_count` (HH:MM:SS waktu video). Template kosong:
  `data/ground_truth/crossing_gt_TEMPLATE.csv`; salin menjadi `crossing_gt.csv` setelah dilabeli dari video. Metrik per pintu: precision/recall/F1 arah,
  false counting, duplicate counting, MAE okupansi. Lembar tinjauan `outputs/evaluations/crossing_review_sheet_<model>.csv` berisi waktu video tiap event untuk diperiksa.
- Uji: `py tests/test_tracking.py`, `test_door_crossing.py`, `test_occupancy.py`, `test_database.py`, `test_crossing_eval.py`, `test_dashboard.py`.

### Alat pelabelan perlintasan (ground truth)
`py main.py --stage build-crossing-labeler` -> `outputs/crossing_labeler/crossing_labeler.html` (buka di Chrome/Edge, pilih `set1.mp4`; video tidak diunggah).
Tonton SELURUH video; tekan `I`/`O`/`N`/`U` (IN/OUT/NO_CROSSING/UNCERTAIN) saat orang melewati ambang pintu, `1`-`4` memilih pintu D1-D4, `B` menandai batas segmen
(saat jam OSD melompat), `Z` urungkan. Ekspor `crossing_gt.csv` -> simpan ke `data/ground_truth/crossing_gt.csv`, lalu `py main.py --stage evaluate`.
Frame ke-N yang ditampilkan dipetakan dari waktu asli (PTS) video; salin baris `segment_breaks_frames: [...]` dari panel alat ke `configs/crossing.yaml`.
Label otomatis tersimpan di browser (localStorage) dan dapat diimpor ulang dari CSV. Prediksi sistem tertanam tetapi tersembunyi sampai dikonfirmasi.
Uji: `tests/test_crossing_labeler.py` (builder, fungsi inti via node, CSV -> evaluator). Uji browser Playwright: `tests/e2e_crossing_labeler.js` (opsional, butuh playwright + chromium + video uji).

### Temuan dari set1.mp4 asli (diperiksa)
- 854x480, H.264, 13521 frame, durasi 1121,55 dtk, **frame rate TIDAK konstan** (rata-rata 12,056; selisih waktu asli vs `frame/12,056` sampai 0,92 dtk).
  Sistem kini memakai **waktu asli (PTS)** dari `data/input/set1_pts.csv` untuk timestamp event; tanpa berkas itu jatuh kembali ke `frame/fps` (perkiraan).
- **Gabungan banyak potongan rekaman**: jam OSD berjalan 21:22 -> 23:49 (sekitar 146 menit) pada video 18,7 menit, dengan sedikitnya 5-6 lompatan besar
  (bacaan OCR jam kasar; lokasi tepatnya BELUM ditentukan otomatis). Tandai batas dengan tombol `B` di alat pelabelan lalu isi `segment_breaks_frames`.
  Selama batas belum diisi, okupansi berjalan lintas potongan tidak valid.
- Keyframe tiap 300 frame persis (video di-encode ulang), jadi keyframe tidak menunjukkan batas potongan.
- 16 event D1 (yolo26s): di semua 16 frame saat event tampak orang di area pintu D1 (pemeriksaan visual satu frame per event; ARAH belum diverifikasi).
- Klip kejadian: `py main.py --stage clips --input <set1.mp4>` -> `outputs/events/clips/<model>/` (+-3 dtk, overlay zona/ambang/kotak track) untuk peninjauan manual.

### Hasil evaluasi dengan ground truth pengguna (label buta, tanpa melihat prediksi)
`data/ground_truth/crossing_gt.csv`: 16 event D1 (8 IN, 8 OUT), 2 NO_CROSSING D1, 3 event D4 (IN, OUT, IN); D3 tanpa event. Toleransi waktu 3 dtk.
| Model | D1 (P / R / F1) | D4 (pred / GT, P / R) |
|---|---|---|
| yolo26s + ByteTrack | 16/16: 1,00 / 1,00 / 1,00 | 2/3: 1,00 / 0,67 |
| yolo26n + ByteTrack | 15/16: 1,00 / 0,94 / 0,97 | 0/3: - / 0,00 |
- D1: false count 0, duplikat 0, akurasi arah 100% pada event yang cocok. n = 16 (satu orang, satu video): batas bawah recall 95% sekitar 0,79.
- Titik acuan (GT yang sama): bawah-tengah F1 1,00 (yolo26s) vs titik tengah kotak 0,72 -> bawah-tengah dipertahankan.
- D4 (INFERENSI; lantai tertutup lemari): `infer_at_threshold_doors: [D4]` menghitung track yang menghilang/muncul tepat di mulut pintu. Geometri D4
  diusulkan dari lintasan 3 event GT yang sama, jadi angka D4 BUKAN uji adil. Event IN 3:03.8 terlewat (track berhenti 46 px sebelum ambang, tercatat NO_CROSSING).
  Aturan lebih longgar (hilang dekat mulut pintu) dicoba lalu DIBUANG: menghasilkan IN palsu pada yolo26n (orang mendekat lalu berbalik, 862 dtk).
- Okupansi: okupansi awal belum diisi, jadi MAE okupansi (ROOM_04 0,76 sebelum D4 aktif) belum bermakna sampai `initial_occupancy` diisi.
- Belum ada GT perlintasan manual untuk set2-set4; batas segmen rekaman set1 juga belum ditandai.

### Hasil jalan pada set1.mp4 (keluaran sistem, BUKAN akurasi)
| Run | Track | D1 IN | D1 OUT | UNCERTAIN | D3 |
|---|---|---|---|---|---|
| yolo26n + ByteTrack | 36 | 8 | 7 | 1 | 0 event |
| yolo26s + ByteTrack | 47 | 8 | 8 | 0 | 0 event |
- Uji sensitivitas titik acuan (yolo26s, D1): bawah-tengah = 8 IN / 8 OUT; titik tengah kotak = 5 IN / 4 OUT / 3 UNCERTAIN. **Hasil sangat bergantung titik acuan**;
  tanpa GT tidak dapat dikatakan mana yang benar. Pada sebagian event D1 kaki terpotong tepi bawah frame (`anchor_clipped`).
- Event D1 berselang-seling OUT, IN, OUT, IN ... mulai dari OUT. Dengan okupansi awal 0 muncul nilai -1 berulang (alert). Itu petunjuk bahwa okupansi awal D1
  mungkin 1, tetapi **pengguna yang harus mengisinya** (`configs/occupancy.yaml`, lalu `initial_set_by_user: true`).
- D3: tidak ada satu pun track yang menyentuh zonanya; belum ada bukti D3 dapat menghitung.
- Eksperimen: E1 (yolo26n+ByteTrack) dan E2 (yolo26s+ByteTrack) dijalankan. **E3 (BoT-SORT) belum**; E4 menunggu GT untuk memilih metode terbaik.
- `set1.mp4` gabungan segmen dengan lompatan waktu; `segment_breaks_frames` di `configs/crossing.yaml` masih kosong. Okupansi lintas lompatan tidak valid.
- Dukungan RTSP/NVR belum dibuat (alamat dan kredensial tidak diasumsikan); `video_loader` membaca berkas video.
- `kostguard.html` mengikuti tata letak mockup KostGuard tetapi TANPA identitas (#ID), timer per individu, 'VALID', '30 FPS', atau 'ONLINE': tidak sesuai data/aturan proyek. Interaksi (tab, filter, modal) baru diperiksa sintaksnya (node --check), belum diklik di browser nyata.
- Dashboard HTML dilihat melalui render wkhtmltoimage; dashboard Streamlit baru diuji dengan modul palsu (belum dijalankan di Streamlit asli).

### Eksperimen tambahan set2-set4 (29-11-2026)
Semua klip diproses penuh dengan YOLO26n/s pada CPU. Detections = kotak tersimpan pada confidence >=0,10. Crossing dijalankan untuk D1/D3/D4
sesuai konfigurasi, dan D2 dicoba dengan geometri inferensi sementara dari sisi bawah `inside_zone`; koordinat diskalakan dari 854x480 ke 848x478.
Angka ini keluaran sistem, bukan akurasi.
| Klip | Model | Frame | Deteksi | Track | Event D2 inferensi | Event D3 | Event D4 |
|---|---|---:|---:|---:|---:|---|---|
| set2 | yolo26n | 508 | 196 | 2 | 0 | 0 | 1 OUT (inferensi) |
| set2 | yolo26s | 508 | 302 | 5 | 0 | 0 | 1 OUT (inferensi) |
| set3 | yolo26n | 1224 | 147 | 3 | 0 | 1 NO_CROSSING, 1 UNCERTAIN | 0 |
| set3 | yolo26s | 1224 | 159 | 4 | 0 | 3 UNCERTAIN | 0 |
| set4 | yolo26n | 625 | 153 | 2 | 0 | 0 | 1 IN (inferensi) |
| set4 | yolo26s | 625 | 180 | 3 | 0 | 0 | 1 IN (inferensi), 1 UNCERTAIN |
- Deteksi lokal D2 pada confidence >=0,25: set2 = 27 (n) / 30 (s), set4 = 12 / 16; set3 = 0 / 0. Deteksi lokal D3 set3 = 31 / 38.
  Ini jumlah kotak model yang tumpang tindih area pintu, bukan jumlah orang masuk atau metrik precision/recall.
- Inferensi D2 tidak menghasilkan event pada ketiga klip. Status D2 di `configs/doors.json` tetap nonaktif dan tidak tervalidasi; garis ambang/koridor sintetis
  hanya digunakan pada run opt-in dan tidak ditulis kembali ke konfigurasi. Tidak ada crossing D3 berstatus CONFIRMED. Run tersimpan sebagai
  `yolo26<n|s>_bytetrack_set2`, `_set3`, `_set4` di SQLite; hasil per klip ada di `outputs/experiments/set2/`, `set3/`, dan `set4/`.
  Lembar tinjauan dibuat, tetapi metrik akurasi belum dihitung karena GT manual belum ada.

## Keterbatasan
- `configs/doors.json`: D1 dan D3 divalidasi dan diaktifkan pengguna; D4 diaktifkan atas permintaan pengguna (geometri usulan, inferensi di mulut pintu); D2 tertutup lemari, nonaktif. Versi kandidat lama: `configs/doors.candidate_phase1.json`.
- Logika annotator diuji tanpa layar; jendela GUI (imshow, mouse) belum diuji di lingkungan pengembangan.
- Pintu D4 tidak memiliki garis ambang yang dapat dibuktikan; tidak dapat divalidasi atau diaktifkan sebagaimana adanya.

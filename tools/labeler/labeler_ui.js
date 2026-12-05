/* UI alat pelabelan: canvas, daftar frame, panel, pintasan keyboard, penyimpanan otomatis, ekspor CSV. */
(function () {
  "use strict";
  const D = window.LABELER_DATA, C = window.LabelerCore;
  if (!D || !C) {
    document.body.textContent = "labeler_data.js atau labeler_core.js tidak ditemukan. Bangun ulang dengan: py main.py --stage build-labeler";
    return;
  }
  const $ = (id) => document.getElementById(id);
  const S = C.createState(D);
  const W = D.frame_width, H = D.frame_height;
  const KEY = "labeler:" + D.dataset_id;
  const canvas = $("stage"), ctx = canvas.getContext("2d");
  const view = { scale: 1, tool: "draw", cur: 0, sel: null, drag: null, hoverProp: null, doors: true, img: null, imgOk: false, msg: "", corner: null, rubber: null };
  const BLIND = !!D.blind_only;  // audit buta: tidak ada proposal sama sekali
  const HOWTO_DRAW = "<b>Cara membuat kotak:</b> tahan tombol mouse di <b>pojok kiri-atas</b> orang, <b>seret</b> ke <b>pojok kanan-bawah</b>, lalu lepas. " +
    "Atau <b>klik</b> pojok kiri-atas, lalu <b>klik</b> pojok kanan-bawah. Satu klik saja tidak membuat kotak. Esc = batal.";
  const hooks = {
    confirm: (m) => window.confirm(m),
    download: function (name, text) {
      const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob), a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  };

  const frame = () => D.frames[view.cur];
  const idx = () => frame().frame_idx;
  const ann = () => C.ann(S, idx());
  const doorColor = { D1: "#ffb347", D2: "#5ddf7a", D3: "#4da3ff", D4: "#d17bff" };

  // ------------------------------------------------------------ utilitas
  function msg(t) { view.msg = t || ""; $("message").textContent = view.msg; }
  function fmtTime(frameIdx) {
    const s = frameIdx / (D.fps || 12);
    return Math.floor(s / 60) + ":" + (s % 60).toFixed(1).padStart(4, "0");
  }
  function save() {
    try {
      localStorage.setItem(KEY, C.exportProgress(S));
      $("saved").textContent = "tersimpan " + new Date().toLocaleTimeString();
    } catch (e) {
      $("saved").textContent = "penyimpanan otomatis GAGAL: gunakan 'Simpan progres'";
    }
  }
  function isTyping(t) { return t && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName); }
  function listFilter() {
    const st = $("flt-stratum").value, ss = $("flt-status").value;
    return (f) => (!st || f.stratum === st) && (!ss || C.ann(S, f.frame_idx).status === ss);
  }

  // ------------------------------------------------------------ gambar & skala
  function fitScale() {
    const avail = ($("center").clientWidth || 0) - 28;
    view.scale = avail > 0 ? Math.min(2, Math.max(0.5, Math.floor((avail / W) * 20) / 20)) : 1;
    applyScale();
  }
  function applyScale() {
    canvas.width = Math.round(W * view.scale);
    canvas.height = Math.round(H * view.scale);
  }
  function loadImage() {
    const path = frame().image;
    view.imgOk = false; view.img = null;
    const im = new Image();
    im.onload = function () { if (frame().image === path) { view.img = im; view.imgOk = true; draw(); } };
    im.onerror = function () {
      if (frame().image === path) msg("Gambar tidak ditemukan: " + path + " (folder frames/ harus berada di samping labeler.html)");
    };
    im.src = path;
  }

  // ------------------------------------------------------------ gambar canvas
  function strokeRect(b, color, width, dash) {
    const s = view.scale;
    ctx.setLineDash(dash || []); ctx.lineWidth = width; ctx.strokeStyle = color;
    ctx.strokeRect(b[0] * s, b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s);
    ctx.setLineDash([]);
  }
  function label(text, x, y, color) {
    ctx.font = "12px sans-serif"; ctx.fillStyle = "rgba(0,0,0,.65)";
    const w = ctx.measureText(text).width + 6;
    ctx.fillRect(x, y - 14, w, 14); ctx.fillStyle = color; ctx.fillText(text, x + 3, y - 3);
  }
  function draw() {
    const s = view.scale;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (view.imgOk) ctx.drawImage(view.img, 0, 0, W * s, H * s);
    else { ctx.fillStyle = "#222"; ctx.fillRect(0, 0, canvas.width, canvas.height); }
    if (view.doors) {
      (D.doors || []).forEach((d) => {
        if (!d.polygon || d.polygon.length < 3) return;
        ctx.setLineDash([4, 3]); ctx.lineWidth = 1; ctx.strokeStyle = doorColor[d.door_id] || "#fff"; ctx.beginPath();
        d.polygon.forEach((p, i) => (i ? ctx.lineTo(p[0] * s, p[1] * s) : ctx.moveTo(p[0] * s, p[1] * s)));
        ctx.closePath(); ctx.stroke(); ctx.setLineDash([]);
        label(d.door_id, d.polygon[0][0] * s, d.polygon[0][1] * s + 14, doorColor[d.door_id] || "#fff");
      });
    }
    C.visibleProposals(S, idx()).forEach((p) => {
      const hot = view.hoverProp === p.index;
      strokeRect(p.box, hot ? "#ffffff" : "#58a6ff", hot ? 2 : 1.5, [6, 4]);
      label(p.sources.map((x) => x.replace("yolo26", "")).join("+") + " " + p.conf.toFixed(2), p.box[0] * s, p.box[1] * s, "#58a6ff");
    });
    ann().boxes.forEach((o) => {
      const selected = o.id === view.sel, col = o.label === "ignore" ? "#9aa3b2" : "#3ecf8e";
      strokeRect(o.box, selected ? "#ffd54a" : col, selected ? 2.5 : 2, o.label === "ignore" ? [5, 3] : null);
      label("#" + o.id + " " + o.label + (o.attrs.length ? " [" + o.attrs.join(",") + "]" : ""), o.box[0] * s, o.box[1] * s, selected ? "#ffd54a" : col);
      if (selected) {
        const [x1, y1, x2, y2] = o.box, mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        [[x1, y1], [mx, y1], [x2, y1], [x2, my], [x2, y2], [mx, y2], [x1, y2], [x1, my]].forEach((p) => {
          ctx.fillStyle = "#ffd54a"; ctx.fillRect(p[0] * s - 3, p[1] * s - 3, 6, 6);
        });
      }
    });
    if (view.drag && view.drag.type === "draw") {
      const d = view.drag;
      strokeRect([Math.min(d.x0, d.x1), Math.min(d.y0, d.y1), Math.max(d.x0, d.x1), Math.max(d.y0, d.y1)], "#ffd54a", 1.5, [4, 3]);
    } else if (view.corner && view.rubber) {
      const c = view.corner, r = view.rubber;
      strokeRect([Math.min(c[0], r[0]), Math.min(c[1], r[1]), Math.max(c[0], r[0]), Math.max(c[1], r[1])], "#ffd54a", 1.5, [4, 3]);
      ctx.fillStyle = "#ffd54a"; ctx.fillRect(c[0] * s - 4, c[1] * s - 4, 8, 8);
    }
  }

  // ------------------------------------------------------------ render UI
  function renderProgress() {
    const st = C.stats(S);
    $("progress").textContent = "Selesai " + st.done + "/" + st.total + " frame · " + st.boxes + " kotak";
    $("strata-stats").textContent = Object.keys(st.byStratum).map((k) => k + " " + st.byStratum[k].done + "/" + st.byStratum[k].total).join(" · ");
  }
  function renderList() {
    const ul = $("frame-list"), keep = listFilter();
    ul.textContent = "";
    D.frames.forEach((f, i) => {
      if (!keep(f)) return;
      const a = C.ann(S, f.frame_idx), li = document.createElement("li");
      li.className = (a.status === "done" ? "done " : "") + (i === view.cur ? "current" : "");
      li.dataset.i = String(i);
      li.innerHTML = '<span class="st">' + (a.status === "done" ? "✓" : "○") + "</span><span>f=" + f.frame_idx + " · " + fmtTime(f.frame_idx) +
        '</span><span class="tag">' + f.stratum + (a.boxes.length ? " · " + a.boxes.length : "") + "</span>";
      li.addEventListener("click", () => setFrame(i));
      ul.appendChild(li);
    });
  }
  function renderInfo() {
    const a = ann(), np = C.visibleProposals(S, idx()).length;
    $("frame-info").textContent = "frame " + idx() + " (t=" + fmtTime(idx()) + ") · strata: " + frame().stratum + " · status: " + a.status +
      (a.labeling_mode ? " (" + a.labeling_mode + ")" : "") + " · mode: " + (S.mode === "blind" ? "buta" : "bantuan") +
      (np ? " · " + np + " proposal ditampilkan" : "") + (S.mode === "blind" && !a.revealed ? " · proposal tersembunyi (R untuk meninjau)" : "");
    $("btn-reveal").disabled = S.mode !== "blind";
    $("btn-reveal").style.display = BLIND ? "none" : "";
    renderHowto();
    $("btn-reveal").textContent = a.revealed ? "Sembunyikan proposal (R)" : "Tinjau proposal (R)";
    $("btn-done").textContent = a.status === "done" ? "Sudah selesai · lanjut (Enter)" : "Selesai & lanjut (Enter)";
    $("tool-draw").classList.toggle("active", view.tool === "draw");
    $("tool-select").classList.toggle("active", view.tool === "select");
    canvas.classList.toggle("select-tool", view.tool === "select");
  }
  function setTool(t) { view.tool = t; view.corner = null; view.rubber = null; renderInfo(); draw(); }
  function renderHowto() {
    const el = $("howto");
    el.className = BLIND ? "blind" : "";
    el.innerHTML = (BLIND ? "<b>AUDIT BUTA:</b> tidak ada proposal. Beri kotak pada SETIAP orang yang Anda lihat. " : "") + HOWTO_DRAW +
      (view.tool === "select" ? " <b>Anda sedang di alat Pilih</b>: tekan D (atau tombol Gambar) untuk membuat kotak." : "");
  }
  function renderPanel() {
    const box = $("sel-box"), a = ann(), o = a.boxes.find((b) => b.id === view.sel);
    box.textContent = "";
    if (!o) { box.innerHTML = '<span class="muted">Tidak ada kotak terpilih. Klik kotak (alat Pilih) atau gambar yang baru.</span>'; }
    else {
      const sug = C.suggestAttrs(o.box, W, H).filter((x) => !o.attrs.includes(x));
      box.innerHTML = '<div class="row"><b>#' + o.id + "</b><span class=\"muted\">(" + o.box.join(", ") + ") · " + C.boxW(o.box).toFixed(0) + "×" + C.boxH(o.box).toFixed(0) +
        " px · sumber: " + o.source + '</span></div><div class="row"><label>Label <select id="sel-label"><option value="person">person</option><option value="ignore">ignore</option></select></label></div><div class="row" id="sel-attrs"></div>' +
        (sug.length ? '<div class="hint">Saran atribut: ' + sug.join(", ") + " (tidak ditambahkan otomatis)</div>" : "");
      $("sel-label").value = o.label;
      $("sel-label").addEventListener("change", (e) => { if (C.setLabel(S, idx(), o.id, e.target.value)) afterChange(); });
      const names = { occluded: "tertutup (O)", truncated: "terpotong (T)", small: "kecil (S)" };
      C.ATTRS.forEach((k) => {
        const l = document.createElement("label"), cb = document.createElement("input");
        cb.type = "checkbox"; cb.checked = o.attrs.includes(k); cb.dataset.attr = k;
        cb.addEventListener("change", () => { C.toggleAttr(S, idx(), o.id, k); afterChange(); });
        l.appendChild(cb); l.appendChild(document.createTextNode(" " + names[k])); $("sel-attrs").appendChild(l);
      });
    }
    const ul = $("box-list");
    ul.textContent = "";
    a.boxes.forEach((b) => {
      const li = document.createElement("li");
      li.className = (b.id === view.sel ? "sel " : "") + (b.label === "ignore" ? "ignore" : "");
      li.innerHTML = "<span>#" + b.id + " " + b.label + (b.attrs.length ? " [" + b.attrs.join(",") + "]" : "") + "</span>";
      const del = document.createElement("button");
      del.textContent = "✕"; del.title = "Hapus";
      del.addEventListener("click", (e) => { e.stopPropagation(); if (C.deleteBox(S, idx(), b.id)) { if (view.sel === b.id) view.sel = null; afterChange(); } });
      li.appendChild(del);
      li.addEventListener("click", () => { view.sel = b.id; renderAll(); });
      ul.appendChild(li);
    });
  }
  function renderAll() { renderProgress(); renderList(); renderInfo(); renderPanel(); draw(); }
  function afterChange() { save(); renderAll(); }

  // ------------------------------------------------------------ navigasi
  function setFrame(i) {
    view.cur = Math.min(Math.max(i, 0), D.frames.length - 1);
    view.sel = null; view.drag = null; view.hoverProp = null; view.corner = null; view.rubber = null;
    msg(""); fitScale(); loadImage(); renderAll();
  }
  function doneAndNext() {
    const a = ann();
    if (a.status !== "done") {
      if (a.boxes.length === 0 && !hooks.confirm("Frame ini akan ditandai selesai TANPA orang. Yakin tidak ada orang di frame ini?")) return;
      C.markDone(S, idx());
      save();
    }
    const nx = C.nextPending(S, view.cur, listFilter());
    if (nx >= 0) setFrame(nx); else { renderAll(); msg("Tidak ada frame pending lagi pada filter ini."); }
  }

  // ------------------------------------------------------------ mouse
  function pos(e) {
    const r = canvas.getBoundingClientRect();
    return [(e.clientX - r.left) / view.scale, (e.clientY - r.top) / view.scale];
  }
  function propAt(x, y) {
    const ps = C.visibleProposals(S, idx()).filter((p) => C.contains(p.box, x, y, 0));
    ps.sort((a, b) => C.boxW(a.box) * C.boxH(a.box) - C.boxW(b.box) * C.boxH(b.box));
    return ps.length ? ps[0] : null;
  }
  function finishCorner(x, y) {
    const c = view.corner, o = C.addBox(S, idx(), [c[0], c[1], x, y]);
    if (!o) { msg("Kotak terlalu kecil. Klik sudut kanan-bawah yang lebih jauh (Esc = batal)."); return; }
    view.corner = null; view.rubber = null; view.sel = o.id; view.drag = null; msg("");
    afterChange();
  }
  canvas.addEventListener("mousedown", function (e) {
    if (e.button !== 0) return;
    e.preventDefault();  // cegah seleksi teks/seret bawaan browser saat menyeret di atas canvas
    const [x, y] = pos(e), boxes = ann().boxes;
    if (view.tool === "draw") {
      if (view.corner) { finishCorner(x, y); return; }  // klik kedua pada mode dua-klik
      view.drag = { type: "draw", x0: x, y0: y, x1: x, y1: y };
      return;
    }
    const cur = boxes.find((b) => b.id === view.sel);
    if (cur) {
      const h = C.handleAt(cur.box, x, y, 6 / view.scale);
      if (h) { C.beginEdit(S, idx()); view.drag = { type: "resize", handle: h, id: cur.id, x0: x, y0: y, orig: cur.box.slice() }; return; }
    }
    const i = C.hitTest(boxes, x, y, 2 / view.scale);
    if (i >= 0) {
      const o = boxes[i]; view.sel = o.id;
      C.beginEdit(S, idx());
      view.drag = { type: "move", id: o.id, x0: x, y0: y, orig: o.box.slice(), moved: false };
    } else view.sel = null;
    renderPanel(); draw();
  });
  window.addEventListener("mousemove", function (e) {
    const [x, y] = pos(e), d = view.drag;
    if (!d) {
      if (view.corner) { view.rubber = [x, y]; draw(); return; }
      const p = propAt(x, y), hp = p ? p.index : null;
      if (hp !== view.hoverProp) { view.hoverProp = hp; draw(); }
      return;
    }
    if (d.type === "draw") { d.x1 = x; d.y1 = y; }
    else if (d.type === "move") { d.moved = true; C.updateBox(S, idx(), d.id, C.moveBox(d.orig, x - d.x0, y - d.y0, W, H), { undo: false }); }
    else if (d.type === "resize") { d.moved = true; C.updateBox(S, idx(), d.id, C.resizeBox(d.orig, d.handle, x - d.x0, y - d.y0), { undo: false }); }
    draw();
  });
  window.addEventListener("mouseup", function (e) {
    const d = view.drag;
    if (!d) return;
    view.drag = null;
    const [x, y] = pos(e);
    if ((d.type === "move" || d.type === "resize") && !d.moved && S.undo[idx()]) S.undo[idx()].pop();  // klik tanpa geser: batalkan langkah undo kosong
    if (d.type === "draw") {
      d.x1 = x; d.y1 = y;
      const o = C.addBox(S, idx(), [d.x0, d.y0, d.x1, d.y1]);
      if (o) { view.sel = o.id; msg(""); }
      else {  // klik tanpa seret: pilih kotak di bawah kursor, atau mulai mode dua-klik
        const i = C.hitTest(ann().boxes, x, y, 2 / view.scale);
        if (i >= 0) view.sel = ann().boxes[i].id;
        else { view.sel = null; view.corner = [d.x0, d.y0]; view.rubber = [x, y]; msg("Sudut pertama ditandai. Sekarang KLIK pojok kanan-bawah orang itu (atau Esc untuk batal)."); }
      }
    }
    afterChange();
  });
  canvas.addEventListener("dblclick", function (e) {
    const [x, y] = pos(e), p = propAt(x, y);
    if (!p) return;
    const o = C.acceptProposal(S, idx(), p.index);
    if (o) { view.sel = o.id; afterChange(); }
  });
  canvas.addEventListener("contextmenu", function (e) {
    e.preventDefault();
    const [x, y] = pos(e), boxes = ann().boxes, i = C.hitTest(boxes, x, y, 2 / view.scale);
    const id = i >= 0 ? boxes[i].id : null;  // ambil id SEBELUM menghapus (array dimutasi oleh deleteBox)
    if (id !== null && C.deleteBox(S, idx(), id)) { if (view.sel === id) view.sel = null; afterChange(); }
  });

  // ------------------------------------------------------------ keyboard
  document.addEventListener("keydown", function (e) {
    if (isTyping(e.target)) return;
    const k = e.key, ctrl = e.ctrlKey || e.metaKey, id = idx(), sel = view.sel;
    if (ctrl && (k === "z" || k === "Z")) { e.preventDefault(); if (C.undo(S, id)) afterChange(); return; }
    if (ctrl && (k === "y" || k === "Y")) { e.preventDefault(); if (C.redo(S, id)) afterChange(); return; }
    if (ctrl || e.altKey) return;
    switch (k) {
      case "d": case "D": setTool("draw"); break;
      case "v": case "V": setTool("select"); break;
      case "Delete": case "Backspace": if (sel != null && C.deleteBox(S, id, sel)) { view.sel = null; afterChange(); } break;
      case "i": case "I": if (sel != null) { const o = C.findBox(S, id, sel); if (o && C.setLabel(S, id, sel, o.label === "person" ? "ignore" : "person")) afterChange(); } break;
      case "o": case "O": if (sel != null && C.toggleAttr(S, id, sel, "occluded")) afterChange(); break;
      case "t": case "T": if (sel != null && C.toggleAttr(S, id, sel, "truncated")) afterChange(); break;
      case "s": case "S": if (sel != null && C.toggleAttr(S, id, sel, "small")) afterChange(); break;
      case "r": case "R": if (!BLIND && S.mode === "blind" && C.reveal(S, id, !ann().revealed)) afterChange(); break;
      case "a": { const p = view.hoverProp != null ? C.visibleProposals(S, id).find((q) => q.index === view.hoverProp) : null;
        if (p) { const o = C.acceptProposal(S, id, p.index); if (o) { view.sel = o.id; view.hoverProp = null; afterChange(); } }
        else msg("Arahkan kursor ke proposal biru lalu tekan A (atau klik-ganda)."); break; }
      case "A": if (C.acceptAll(S, id).length) afterChange(); break;
      case "Enter": e.preventDefault(); doneAndNext(); break;
      case "n": case "N": case "ArrowRight": setFrame(view.cur + 1); break;
      case "p": case "P": case "ArrowLeft": setFrame(view.cur - 1); break;
      case "g": case "G": view.doors = !view.doors; draw(); break;
      case "+": case "=": view.scale = Math.min(3, view.scale + 0.25); applyScale(); draw(); break;
      case "-": view.scale = Math.max(0.5, view.scale - 0.25); applyScale(); draw(); break;
      case "Escape": view.sel = null; view.drag = null; if (view.corner) { view.corner = null; view.rubber = null; msg("Pembuatan kotak dibatalkan."); } renderPanel(); draw(); break;
      default: return;
    }
  });

  // ------------------------------------------------------------ tombol
  $("tool-draw").addEventListener("click", () => setTool("draw"));
  $("tool-select").addEventListener("click", () => setTool("select"));
  $("btn-undo").addEventListener("click", () => { if (C.undo(S, idx())) afterChange(); });
  $("btn-redo").addEventListener("click", () => { if (C.redo(S, idx())) afterChange(); });
  $("btn-reveal").addEventListener("click", () => { if (!BLIND && C.reveal(S, idx(), !ann().revealed)) afterChange(); });
  $("btn-doors").addEventListener("click", () => { view.doors = !view.doors; draw(); });
  $("btn-zoom-in").addEventListener("click", () => { view.scale = Math.min(3, view.scale + 0.25); applyScale(); draw(); });
  $("btn-zoom-out").addEventListener("click", () => { view.scale = Math.max(0.5, view.scale - 0.25); applyScale(); draw(); });
  $("btn-prev").addEventListener("click", () => setFrame(view.cur - 1));
  $("btn-next").addEventListener("click", () => setFrame(view.cur + 1));
  $("btn-done").addEventListener("click", doneAndNext);
  $("btn-next-pending").addEventListener("click", () => { const nx = C.nextPending(S, view.cur, listFilter()); if (nx >= 0) setFrame(nx); else msg("Tidak ada frame pending pada filter ini."); });
  $("flt-stratum").addEventListener("change", renderList);
  $("flt-status").addEventListener("change", renderList);
  $("mode").addEventListener("change", (e) => { S.mode = e.target.value === "assisted" ? "assisted" : "blind"; save(); renderAll(); });

  function exportCSV() {
    const st = C.stats(S);
    if (st.pending > 0 && !hooks.confirm("Masih " + st.pending + " frame berstatus pending. Frame pending TIDAK dipakai evaluasi. Tetap ekspor?")) return;
    const e = C.exportCSV(S);
    const sfx = BLIND ? "_blind" : "";
    hooks.download("detection_gt" + sfx + ".csv", e.gt);
    setTimeout(() => hooks.download("detection_gt_frames" + sfx + ".csv", e.frames), 400);
    msg("Diekspor: detection_gt" + sfx + ".csv dan detection_gt_frames" + sfx + ".csv." + (BLIND ? " Kirim keduanya (JANGAN menimpa CSV label bantuan Anda)." : " Taruh keduanya di data/ground_truth/ (timpa template)."));
  }
  $("btn-export").addEventListener("click", exportCSV);
  $("btn-save-json").addEventListener("click", () => hooks.download("labeler_progress.json", C.exportProgress(S)));
  $("file-import").addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const r = new FileReader();
    r.onload = () => { const res = C.importProgress(S, String(r.result)); if (BLIND) S.mode = "blind"; msg(res.message); if (res.ok) { $("mode").value = S.mode; save(); setFrame(view.cur); } };
    r.readAsText(f);
    e.target.value = "";
  });
  $("btn-reset").addEventListener("click", () => {
    if (!hooks.confirm("Hapus SEMUA label dan progres di browser ini? (tidak bisa dibatalkan)")) return;
    S.annotations = {}; S.undo = {}; S.redo = {}; S.nextId = 1;
    try { localStorage.removeItem(KEY); } catch (e) { /* abaikan */ }
    $("saved").textContent = ""; setFrame(0);
  });
  window.addEventListener("resize", () => { fitScale(); draw(); });

  // ------------------------------------------------------------ inisialisasi
  Array.from(new Set(D.frames.map((f) => f.stratum))).forEach((s) => {
    const o = document.createElement("option"); o.value = s; o.textContent = s; $("flt-stratum").appendChild(o);
  });
  let loaded = false;
  try {
    const saved = localStorage.getItem(KEY);
    if (saved) { const r = C.importProgress(S, saved); loaded = r.ok; if (!r.ok) msg("Progres tersimpan tidak dapat dimuat: " + r.message); }
  } catch (e) { /* localStorage tidak tersedia */ }
  if (!loaded && D.existing) { const r = C.importProgress(S, JSON.stringify(D.existing)); if (r.ok) msg("Label dari CSV yang sudah ada dimuat."); }
  if (BLIND) {
    S.mode = "blind"; $("mode").disabled = true; $("mode").title = "Terkunci: audit buta";
    document.querySelector("#topbar h1").textContent = "AUDIT BUTA: pelabelan tanpa proposal";
    document.title = "Audit buta - pelabelan GT";
  }
  $("mode").value = S.mode;
  const first = C.nextPending(S, -1);
  setFrame(first >= 0 ? first : 0);
  if (loaded) msg("Progres sebelumnya dimuat dari browser.");

  window.LabelerUI = { S: S, view: view, hooks: hooks, setFrame: setFrame, draw: draw, save: save, exportCSV: exportCSV, doneAndNext: doneAndNext };
})();

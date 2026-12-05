// Uji UI pelabelan dengan jsdom (simulasi mouse/keyboard). Jalankan: node tests/labeler_js/test_ui.js
// Butuh: cd tests/labeler_js && npm install
const fs = require("fs"), path = require("path"), os = require("os"), assert = require("assert");
const { JSDOM, VirtualConsole } = require("jsdom");
const SRC = path.resolve(__dirname, "../../tools/labeler");
const OUT = fs.mkdtempSync(path.join(os.tmpdir(), "lbl-"));
["labeler.html", "labeler.css", "labeler_core.js", "labeler_ui.js"].forEach((f) => fs.copyFileSync(path.join(SRC, f), path.join(OUT, f)));
const DATA = {
  dataset_id: "ui1", video: "v.mp4", frame_width: 854, frame_height: 480, fps: 12, conf_report: 0.25,
  doors: [{ door_id: "D1", visibility: "limited", polygon: [[176, 114], [230, 414], [212, 480], [117, 198]] }],
  frames: [
    { frame_idx: 10, stratum: "near_door", image: "frames/a.jpg", proposals: [
      { box: [100, 100, 160, 260], conf: 0.9, sources: ["yolo26n", "yolo26s"] }, { box: [400, 50, 440, 150], conf: 0.6, sources: ["yolo26s"] }] },
    { frame_idx: 20, stratum: "empty", image: "frames/b.jpg", proposals: [] },
    { frame_idx: 30, stratum: "empty", image: "missing.jpg", proposals: [] }],
};
fs.writeFileSync(path.join(OUT, "labeler_data.js"), "window.LABELER_DATA = " + JSON.stringify(DATA) + ";\n");

let n = 0;
const eq = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b));  // array jsdom beda realm dari Node
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = async (name, fn) => { await fn(); n++; console.log("ok  ", name); };

(async () => {
  const uiErrors = [], vc = new VirtualConsole();
  vc.on("jsdomError", (e) => uiErrors.push((e.detail && e.detail.message) || e.message));
  const drawCalls = { strokeRect: 0, fillText: 0, drawImage: 0 }, store = {};
  const dom = await JSDOM.fromFile(path.join(OUT, "labeler.html"), {
    runScripts: "dangerously", resources: "usable", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(window) {
      const ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : (k === "measureText" ? () => ({ width: 10 }) : (...a) => { if (k in drawCalls) drawCalls[k]++; })), set: (t, k, v) => { t[k] = v; return true; } });
      window.HTMLCanvasElement.prototype.getContext = () => ctx;
      window.Image = class { set src(v) { this._s = v; setTimeout(() => (v.includes("missing") ? this.onerror && this.onerror() : this.onload && this.onload()), 0); } get src() { return this._s; } };
      Object.defineProperty(window, "localStorage", { value: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } }, configurable: true });
    },
  });
  await new Promise((r) => dom.window.addEventListener("load", r));
  await wait(20);
  const w = dom.window, d = w.document, UI = w.LabelerUI, C = w.LabelerCore, S = UI.S, canvas = d.getElementById("stage");
  const mouse = (el, type, x, y, extra) => el.dispatchEvent(new w.MouseEvent(type, Object.assign({ bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 }, extra || {})));
  const key = (k, extra) => d.dispatchEvent(new w.KeyboardEvent("keydown", Object.assign({ key: k, bubbles: true, cancelable: true }, extra || {})));
  const drag = (x0, y0, x1, y1) => { mouse(canvas, "mousedown", x0, y0); mouse(w, "mousemove", x1, y1); mouse(w, "mouseup", x1, y1); };
  const boxes = () => C.ann(S, UI.S.data.frames[UI.view.cur].frame_idx).boxes;
  const fi = () => S.data.frames[UI.view.cur].frame_idx;

  await ok("inisialisasi: 3 frame di daftar, progres 0/3, mode buta, frame pertama aktif", () => {
    assert.strictEqual(d.querySelectorAll("#frame-list li").length, 3);
    assert(d.getElementById("progress").textContent.includes("Selesai 0/3"));
    assert.strictEqual(S.mode, "blind"); assert.strictEqual(fi(), 10);
    assert.strictEqual(C.visibleProposals(S, 10).length, 0);
    assert(drawCalls.fillText > 0, "label pintu/box tergambar");
  });
  await ok("menggambar kotak dengan seret mouse; autosave ke localStorage", () => {
    drag(100, 100, 160, 260);
    eq(boxes().map((b) => b.box), [[100, 100, 160, 260]]);
    assert.strictEqual(UI.view.sel, boxes()[0].id);
    assert(d.getElementById("progress").textContent.includes("1 kotak"));
    assert(JSON.parse(store["labeler:ui1"]).annotations["10"].boxes.length === 1);
  });
  await ok("klik tanpa seret tidak membuat kotak", () => {
    const before = boxes().length; mouse(canvas, "mousedown", 500, 300); mouse(w, "mouseup", 500, 300);
    assert.strictEqual(boxes().length, before);
  });
  await ok("alat Pilih: geser kotak = satu langkah undo", () => {
    key("v"); drag(130, 180, 140, 190);
    eq(boxes()[0].box, [110, 110, 170, 270]);
    key("z", { ctrlKey: true });
    eq(boxes()[0].box, [100, 100, 160, 260]);
  });
  await ok("ubah ukuran lewat handle tenggara", () => {
    mouse(canvas, "mousedown", 130, 180); mouse(w, "mouseup", 130, 180);  // pilih
    drag(160, 260, 180, 270);
    eq(boxes()[0].box, [100, 100, 180, 270]);
    key("z", { ctrlKey: true });
  });
  await ok("klik tanpa geser pada alat Pilih tidak menambah langkah undo kosong", () => {
    const before = S.undo[10].length; mouse(canvas, "mousedown", 130, 180); mouse(w, "mouseup", 130, 180);
    assert.strictEqual(S.undo[10].length, before);
  });
  await ok("pintasan: O tertutup, T terpotong, S kecil, I ignore; undo", () => {
    ["o", "t", "s"].forEach((k) => key(k)); key("i");
    eq([boxes()[0].label, boxes()[0].attrs.slice().sort()], ["ignore", ["occluded", "small", "truncated"]]);
    for (let i = 0; i < 4; i++) key("z", { ctrlKey: true });
    eq([boxes()[0].label, boxes()[0].attrs], ["person", []]);
    key("y", { ctrlKey: true }); eq(boxes()[0].attrs, ["occluded"]);
    key("z", { ctrlKey: true });
  });
  await ok("hapus: tombol Delete dan klik-kanan", () => {
    key("Delete"); assert.strictEqual(boxes().length, 0);
    key("z", { ctrlKey: true }); assert.strictEqual(boxes().length, 1);
    mouse(canvas, "contextmenu", 130, 180); assert.strictEqual(boxes().length, 0);
    key("z", { ctrlKey: true }); assert.strictEqual(boxes().length, 1);
  });
  await ok("MODE BUTA: R menampilkan hanya proposal yang belum tercakup; A menerima proposal di bawah kursor", () => {
    key("d"); key("r");
    eq(C.visibleProposals(S, 10).map((p) => p.index), [1]);  // proposal 0 tercakup kotak buatan sendiri
    mouse(w, "mousemove", 420, 100);
    assert.strictEqual(UI.view.hoverProp, 1);
    key("a");
    const b = boxes().find((x) => x.source.startsWith("proposal"));
    assert.strictEqual(b.source, "proposal:yolo26s");
    assert.strictEqual(C.visibleProposals(S, 10).length, 0);
  });
  await ok("klik-ganda pada proposal menerimanya (mode bantuan)", () => {
    const sel = d.getElementById("mode"); sel.value = "assisted"; sel.dispatchEvent(new w.Event("change"));
    assert.strictEqual(S.mode, "assisted");
    key("z", { ctrlKey: true });  // batalkan penerimaan proposal 1 agar bisa diuji ulang
    S.annotations[10].consumed = []; C.ann(S, 10).boxes = C.ann(S, 10).boxes.filter((b) => !b.source.startsWith("proposal"));
    UI.draw();
    canvas.dispatchEvent(new w.MouseEvent("dblclick", { bubbles: true, clientX: 420, clientY: 100 }));
    assert(boxes().some((b) => b.source === "proposal:yolo26s"));
    sel.value = "blind"; sel.dispatchEvent(new w.Event("change"));
  });
  await ok("Enter pada frame berkotak: selesai dan pindah ke frame pending berikutnya", () => {
    key("Enter");
    assert.strictEqual(C.ann(S, 10).status, "done"); assert.strictEqual(fi(), 20);
    assert.strictEqual(C.ann(S, 10).labeling_mode, "blind_reviewed");
  });
  await ok("Enter pada frame kosong meminta konfirmasi; ditolak = tetap pending", () => {
    let asked = 0; UI.hooks.confirm = () => { asked++; return false; };
    key("Enter"); assert.strictEqual(asked, 1); assert.strictEqual(C.ann(S, 20).status, "pending");
    UI.hooks.confirm = () => { asked++; return true; };
    key("Enter"); assert.strictEqual(C.ann(S, 20).status, "done"); assert.strictEqual(fi(), 30);
  });
  await ok("gambar hilang menampilkan pesan yang jelas", async () => {
    await wait(20);
    assert(d.getElementById("message").textContent.includes("Gambar tidak ditemukan: missing.jpg"));
  });
  await ok("filter status 'pending' menyisakan 1 frame", () => {
    const f = d.getElementById("flt-status"); f.value = "pending"; f.dispatchEvent(new w.Event("change"));
    assert.strictEqual(d.querySelectorAll("#frame-list li").length, 1);
    f.value = ""; f.dispatchEvent(new w.Event("change"));
  });
  await ok("ekspor dengan frame pending meminta konfirmasi; setelah semua selesai mengunduh 2 CSV yang sama dengan core", async () => {
    let asked = 0, files = {};
    UI.hooks.confirm = () => { asked++; return false; };
    d.getElementById("btn-export").click();
    assert.strictEqual(asked, 1);
    UI.hooks.confirm = () => true; UI.hooks.download = (name, text) => { files[name] = text; };
    key("Enter");  // frame 30 (kosong) -> selesai
    assert.strictEqual(C.stats(S).pending, 0);
    d.getElementById("btn-export").click(); await wait(500);
    eq(Object.keys(files).sort(), ["detection_gt.csv", "detection_gt_frames.csv"]);
    const e = C.exportCSV(S);
    assert.strictEqual(files["detection_gt.csv"], e.gt); assert.strictEqual(files["detection_gt_frames.csv"], e.frames);
    fs.mkdirSync("/tmp/labeler_export", { recursive: true });
    fs.writeFileSync("/tmp/labeler_export/detection_gt.csv", e.gt); fs.writeFileSync("/tmp/labeler_export/detection_gt_frames.csv", e.frames);
  });
  await ok("reset menghapus label dan penyimpanan", () => {
    UI.hooks.confirm = () => true; d.getElementById("btn-reset").click();
    assert.strictEqual(C.stats(S).boxes, 0); assert.strictEqual(C.stats(S).done, 0); assert(!("labeler:ui1" in store));
  });
  await ok("canvas benar-benar digambar (strokeRect dipanggil)", () => { assert(drawCalls.strokeRect > 5); });
  await ok("tidak ada pengecualian tak tertangkap di UI selama seluruh uji", () => { assert.deepStrictEqual(uiErrors, []); });
  console.log("\nSEMUA " + n + " UJI LULUS");
  dom.window.close();
})().catch((e) => { console.error("GAGAL:", e.message); console.error(e.stack.split("\n").slice(0, 4).join("\n")); process.exit(1); });

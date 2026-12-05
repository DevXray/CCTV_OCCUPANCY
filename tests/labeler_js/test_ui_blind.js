// Uji alat AUDIT BUTA + menggambar dua-klik. Jalankan: node tests/labeler_js/test_ui_blind.js
const fs = require("fs"), path = require("path"), os = require("os"), assert = require("assert");
const { JSDOM, VirtualConsole } = require("jsdom");
const SRC = path.resolve(__dirname, "../../tools/labeler");
const OUT = fs.mkdtempSync(path.join(os.tmpdir(), "lblb-"));
["labeler.html", "labeler.css", "labeler_core.js", "labeler_ui.js"].forEach((f) => fs.copyFileSync(path.join(SRC, f), path.join(OUT, f)));
const DATA = { dataset_id: "blind1", blind_only: true, video: "v.mp4", frame_width: 854, frame_height: 480, fps: 12, conf_report: 0.25,
  doors: [], frames: [10, 20, 30].map((f, i) => ({ frame_idx: f, stratum: i ? "empty" : "near_door", image: "frames/f" + f + ".jpg", proposals: [] })) };
fs.writeFileSync(path.join(OUT, "labeler_data.js"), "window.LABELER_DATA = " + JSON.stringify(DATA) + ";\n");
const eq = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let n = 0;
const ok = async (name, fn) => { await fn(); n++; console.log("ok  ", name); };

(async () => {
  const errs = [], vc = new VirtualConsole(); vc.on("jsdomError", (e) => errs.push((e.detail && e.detail.message) || e.message));
  const store = {};
  const dom = await JSDOM.fromFile(path.join(OUT, "labeler.html"), { runScripts: "dangerously", resources: "usable", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      const ctx = new Proxy({}, { get: (t, k) => (k === "measureText" ? () => ({ width: 10 }) : () => {}), set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => ctx;
      w.Image = class { set src(v) { this._s = v; setTimeout(() => this.onload && this.onload(), 0); } get src() { return this._s; } };
      Object.defineProperty(w, "localStorage", { value: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } }, configurable: true });
    } });
  await new Promise((r) => dom.window.addEventListener("load", r)); await wait(20);
  const w = dom.window, d = w.document, UI = w.LabelerUI, C = w.LabelerCore, S = UI.S, canvas = d.getElementById("stage");
  const mouse = (el, type, x, y) => el.dispatchEvent(new w.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 }));
  const key = (k) => d.dispatchEvent(new w.KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
  const click = (x, y) => { mouse(canvas, "mousedown", x, y); mouse(w, "mouseup", x, y); };
  const boxes = () => C.ann(S, S.data.frames[UI.view.cur].frame_idx).boxes;
  const msg = () => d.getElementById("message").textContent;
  const howto = () => d.getElementById("howto").textContent;

  await ok("audit buta: judul, mode terkunci, tombol proposal disembunyikan, petunjuk cara menggambar tampil", () => {
    assert(d.querySelector("#topbar h1").textContent.includes("AUDIT BUTA"));
    assert.strictEqual(d.getElementById("mode").disabled, true); assert.strictEqual(S.mode, "blind");
    assert.strictEqual(d.getElementById("btn-reveal").style.display, "none");
    assert(howto().includes("AUDIT BUTA") && howto().includes("Cara membuat kotak") && howto().includes("Satu klik saja tidak membuat kotak"));
    assert(S.data.frames.every((f) => f.proposals.length === 0), "tidak ada proposal pada data audit");
  });
  await ok("satu klik tidak membuat kotak, tetapi memberi petunjuk jelas dan menandai sudut pertama", () => {
    click(200, 200);
    assert.strictEqual(boxes().length, 0);
    assert(msg().includes("Sudut pertama ditandai") && msg().includes("KLIK pojok kanan-bawah"));
    eq(UI.view.corner, [200, 200]);
  });
  await ok("klik kedua menyelesaikan kotak (mode dua-klik); pratinjau mengikuti kursor", () => {
    mouse(w, "mousemove", 250, 320); eq(UI.view.rubber, [250, 320]);
    click(260, 340);
    eq(boxes().map((b) => b.box), [[200, 200, 260, 340]]);
    assert.strictEqual(UI.view.corner, null); assert.strictEqual(boxes()[0].source, "manual");
  });
  await ok("klik kedua yang terlalu dekat ditolak dengan pesan; sudut tetap tertunda; Esc membatalkan", () => {
    click(500, 100); eq(UI.view.corner, [500, 100]);
    click(502, 101);
    assert.strictEqual(boxes().length, 1); assert(msg().includes("terlalu kecil")); eq(UI.view.corner, [500, 100]);
    key("Escape"); assert.strictEqual(UI.view.corner, null); assert(msg().includes("dibatalkan"));
  });
  await ok("menyeret tetap berfungsi", () => {
    mouse(canvas, "mousedown", 400, 100); mouse(w, "mousemove", 460, 240); mouse(w, "mouseup", 460, 240);
    eq(boxes().map((b) => b.box), [[200, 200, 260, 340], [400, 100, 460, 240]]);
  });
  await ok("klik pada kotak yang ada memilihnya (tidak memulai kotak baru)", () => {
    click(230, 270);
    assert.strictEqual(UI.view.sel, boxes()[0].id); assert.strictEqual(UI.view.corner, null);
  });
  await ok("berpindah alat membatalkan sudut tertunda; alat Pilih menampilkan petunjuk beralih ke Gambar", () => {
    click(600, 100); assert.notStrictEqual(UI.view.corner, null);
    key("v"); assert.strictEqual(UI.view.corner, null); assert(howto().includes("alat Pilih"));
    key("d"); assert(!howto().includes("alat Pilih"));
  });
  await ok("tombol R tidak membuka apa pun di audit buta", () => {
    key("r"); assert.strictEqual(C.ann(S, 10).revealed, false);
  });
  await ok("ekspor memakai nama _blind, mode 'blind', sumber 'manual'", async () => {
    let files = {}; UI.hooks.confirm = () => true; UI.hooks.download = (nme, t) => { files[nme] = t; };
    key("Enter");                       // frame 10 selesai (punya kotak) -> pindah ke frame 20
    key("Enter"); key("Enter");         // 20 dan 30 kosong, dikonfirmasi
    assert.strictEqual(C.stats(S).pending, 0);
    d.getElementById("btn-export").click(); await wait(500);
    eq(Object.keys(files).sort(), ["detection_gt_blind.csv", "detection_gt_frames_blind.csv"]);
    assert(files["detection_gt_blind.csv"].includes(",person,,manual"));
    assert(files["detection_gt_frames_blind.csv"].includes("10,near_door,done,blind") && !files["detection_gt_frames_blind.csv"].includes("blind_reviewed"));
    assert(msg().includes("JANGAN menimpa"));
  });
  await ok("tidak ada pengecualian tak tertangkap", () => { eq(errs, []); });
  console.log("\nSEMUA " + n + " UJI LULUS");
  w.close();
})().catch((e) => { console.error("GAGAL:", e.message); console.error(e.stack.split("\n").slice(0, 4).join("\n")); process.exit(1); });

// Uji logika inti pelabelan. Jalankan: node tests/labeler_js/test_core.js
const assert = require("assert");
const C = require("../../tools/labeler/labeler_core.js");
let n = 0;
const ok = (name, fn) => { fn(); n++; console.log("ok  ", name); };
const data = () => ({
  dataset_id: "t1", frame_width: 854, frame_height: 480, fps: 12, conf_report: 0.25,
  frames: [
    { frame_idx: 10, stratum: "near_door", image: "a.jpg", proposals: [
      { box: [100, 100, 160, 260], conf: 0.9, sources: ["yolo26n", "yolo26s"] },
      { box: [400, 50, 440, 150], conf: 0.6, sources: ["yolo26s"] },
      { box: [10, 10, 30, 60], conf: 0.15, sources: ["yolo26n"] }] },
    { frame_idx: 20, stratum: "empty", image: "b.jpg", proposals: [] },
    { frame_idx: 30, stratum: "empty", image: "c.jpg", proposals: [] }],
});

ok("normBox: urut, jepit, bulat 1 desimal", () => {
  assert.deepStrictEqual(C.normBox([200.04, 90, -5, 120.26], 854, 480), [0, 90, 200, 120.3]);
  assert.deepStrictEqual(C.normBox([0, 0, 9999, 9999], 854, 480), [0, 0, 854, 480]);
});
ok("iou identik=1, terpisah=0, setengah=1/3", () => {
  assert.strictEqual(C.iou([0, 0, 10, 10], [0, 0, 10, 10]), 1);
  assert.strictEqual(C.iou([0, 0, 10, 10], [20, 20, 30, 30]), 0);
  assert(Math.abs(C.iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9);
});
ok("hitTest memilih box terkecil di titik yang sama", () => {
  const b = [{ box: [0, 0, 100, 100] }, { box: [40, 40, 60, 60] }];
  assert.strictEqual(C.hitTest(b, 50, 50, 0), 1);
  assert.strictEqual(C.hitTest(b, 90, 90, 0), 0);
  assert.strictEqual(C.hitTest(b, 300, 300, 0), -1);
});
ok("handleAt & resizeBox & moveBox", () => {
  assert.strictEqual(C.handleAt([10, 10, 50, 90], 10, 10, 4), "nw");
  assert.strictEqual(C.handleAt([10, 10, 50, 90], 50, 50, 4), "e");
  assert.strictEqual(C.handleAt([10, 10, 50, 90], 30, 50, 4), null);
  assert.deepStrictEqual(C.resizeBox([10, 10, 50, 90], "se", 5, -10), [10, 10, 55, 80]);
  assert.deepStrictEqual(C.resizeBox([10, 10, 50, 90], "w", 5, 99), [15, 10, 50, 90]);
  assert.deepStrictEqual(C.moveBox([10, 10, 50, 90], -100, 500, 854, 480), [0, 400, 40, 480]);
});
ok("suggestAttrs: tepi frame & tinggi kecil (hanya saran)", () => {
  assert.deepStrictEqual(C.suggestAttrs([100, 100, 160, 260], 854, 480), []);
  assert.deepStrictEqual(C.suggestAttrs([100, 400, 160, 480], 854, 480), ["truncated"]);
  assert.deepStrictEqual(C.suggestAttrs([100, 100, 120, 130], 854, 480), ["small"]);
});
ok("addBox: terlalu kecil ditolak, atribut tak dikenal dibuang", () => {
  const S = C.createState(data());
  assert.strictEqual(C.addBox(S, 10, [0, 0, 3, 3]), null);
  const o = C.addBox(S, 10, [0, 0, 50, 90], { attrs: ["occluded", "zzz"], label: "ignore" });
  assert.deepStrictEqual([o.label, o.attrs, o.source], ["ignore", ["occluded"], "manual"]);
});
ok("undo/redo mengembalikan add, delete, label, atribut, geometri", () => {
  const S = C.createState(data());
  const o = C.addBox(S, 10, [0, 0, 50, 90]);
  C.setLabel(S, 10, o.id, "ignore"); C.toggleAttr(S, 10, o.id, "occluded"); C.updateBox(S, 10, o.id, [0, 0, 60, 90]);
  assert.deepStrictEqual([C.findBox(S, 10, o.id).label, C.findBox(S, 10, o.id).attrs, C.findBox(S, 10, o.id).box[2]], ["ignore", ["occluded"], 60]);
  C.undo(S, 10); assert.strictEqual(C.findBox(S, 10, o.id).box[2], 50);
  C.undo(S, 10); assert.deepStrictEqual(C.findBox(S, 10, o.id).attrs, []);
  C.undo(S, 10); assert.strictEqual(C.findBox(S, 10, o.id).label, "person");
  C.redo(S, 10); assert.strictEqual(C.findBox(S, 10, o.id).label, "ignore");
  C.deleteBox(S, 10, o.id); assert.strictEqual(C.ann(S, 10).boxes.length, 0);
  C.undo(S, 10); assert.strictEqual(C.ann(S, 10).boxes.length, 1);
  assert.strictEqual(C.undo(S, 20), false);
});
ok("drag: beginEdit sekali + updateBox(undo:false) = satu langkah undo", () => {
  const S = C.createState(data());
  const o = C.addBox(S, 10, [0, 0, 50, 90]);
  C.beginEdit(S, 10);
  [10, 20, 30].forEach((d) => C.updateBox(S, 10, o.id, [d, 0, 50 + d, 90], { undo: false }));
  C.undo(S, 10);
  assert.deepStrictEqual(C.findBox(S, 10, o.id).box, [0, 0, 50, 90]);
});
ok("MODE BUTA: proposal tersembunyi sampai reveal; yang tercakup kotak sendiri disembunyikan; conf rendah tak tampil", () => {
  const S = C.createState(data());
  assert.strictEqual(C.visibleProposals(S, 10).length, 0);
  C.reveal(S, 10, true);
  assert.deepStrictEqual(C.visibleProposals(S, 10).map((p) => p.index), [0, 1]);  // idx 2 conf 0.15 < 0.25
  C.addBox(S, 10, [102, 98, 162, 262]);  // orang pertama sudah dilabeli sendiri
  assert.deepStrictEqual(C.visibleProposals(S, 10).map((p) => p.index), [1]);
});
ok("MODE BANTUAN: proposal tampil sejak awal", () => {
  const S = C.createState(data(), "assisted");
  assert.deepStrictEqual(C.visibleProposals(S, 10).map((p) => p.index), [0, 1]);
});
ok("acceptProposal: source tercatat, tidak bisa ganda, edit mengubah source", () => {
  const S = C.createState(data(), "assisted");
  const o = C.acceptProposal(S, 10, 0);
  assert.strictEqual(o.source, "proposal:yolo26n+yolo26s");
  assert.strictEqual(C.acceptProposal(S, 10, 0), null);
  assert.deepStrictEqual(C.visibleProposals(S, 10).map((p) => p.index), [1]);
  C.updateBox(S, 10, o.id, [101, 100, 160, 260]);
  assert.strictEqual(C.findBox(S, 10, o.id).source, "proposal_edited");
  assert.strictEqual(C.acceptAll(S, 10).length, 1);
});
ok("markDone mencatat labeling_mode (blind / blind_reviewed / assisted) & frame kosong", () => {
  let S = C.createState(data());
  assert.deepStrictEqual(C.markDone(S, 20), { ok: true, empty: true });
  assert.strictEqual(C.ann(S, 20).labeling_mode, "blind");
  C.reveal(S, 10, true); C.markDone(S, 10);
  assert.strictEqual(C.ann(S, 10).labeling_mode, "blind_reviewed");
  S = C.createState(data(), "assisted"); C.markDone(S, 10);
  assert.strictEqual(C.ann(S, 10).labeling_mode, "assisted");
  assert.strictEqual(C.markPending(S, 10), true);
  assert.strictEqual(C.ann(S, 10).labeling_mode, "");
});
ok("nextPending melingkar, hormati filter, -1 bila semua selesai", () => {
  const S = C.createState(data());
  assert.strictEqual(C.nextPending(S, 0), 1);
  C.markDone(S, 20);
  assert.strictEqual(C.nextPending(S, 0), 2);
  assert.strictEqual(C.nextPending(S, 2), 0);
  assert.strictEqual(C.nextPending(S, 0, (f) => f.stratum === "near_door"), 0);
  C.markDone(S, 10); C.markDone(S, 30);
  assert.strictEqual(C.nextPending(S, 0), -1);
});
ok("stats", () => {
  const S = C.createState(data()); C.addBox(S, 10, [0, 0, 50, 90]); C.markDone(S, 20);
  assert.deepStrictEqual(C.stats(S), { total: 3, done: 1, pending: 2, boxes: 1, byStratum: { near_door: { total: 1, done: 0 }, empty: { total: 2, done: 1 } } });
});
ok("exportCSV: header, urutan, atribut dengan '|', frame kosong tetap tercatat", () => {
  const S = C.createState(data());
  const o = C.addBox(S, 10, [100, 100, 160, 260], { attrs: ["occluded", "truncated"] }); C.markDone(S, 10);
  C.addBox(S, 10, [400, 50, 440, 150], { label: "ignore" });
  C.markDone(S, 20);
  const e = C.exportCSV(S);
  assert.strictEqual(e.gt, "frame_idx,x1,y1,x2,y2,label,attrs,source\n10,100,100,160,260,person,occluded|truncated,manual\n10,400,50,440,150,ignore,,manual\n");
  assert.strictEqual(e.frames, "frame_idx,stratum,status,labeling_mode\n10,near_door,done,blind\n20,empty,done,blind\n30,empty,pending,\n");
});
ok("progres: roundtrip identik", () => {
  const S = C.createState(data(), "assisted"); C.acceptProposal(S, 10, 0); C.markDone(S, 10);
  const T = C.createState(data());
  assert.deepStrictEqual(C.importProgress(T, C.exportProgress(S)), { ok: true, message: "progres dimuat" });
  assert.deepStrictEqual(T.annotations, S.annotations);
  assert.strictEqual(T.mode, "assisted"); assert(T.nextId >= S.nextId);
});
ok("progres: dataset berbeda, frame asing, kotak rusak, label asing, JSON rusak ditolak", () => {
  const S = C.createState(data()); C.addBox(S, 10, [0, 0, 50, 90]);
  const good = JSON.parse(C.exportProgress(S));
  const T = () => C.createState(data());
  const bad = (m) => { const r = C.importProgress(T(), JSON.stringify(m)); assert.strictEqual(r.ok, false); return r.message; };
  assert(bad({ ...good, dataset_id: "lain" }).includes("berbeda"));
  assert(bad({ ...good, annotations: { 999: good.annotations[10] } }).includes("tidak ada"));
  const b1 = JSON.parse(JSON.stringify(good)); b1.annotations[10].boxes[0].box = [1, 2, "x", 4];
  assert(bad(b1).includes("rusak"));
  const b2 = JSON.parse(JSON.stringify(good)); b2.annotations[10].boxes[0].label = "kucing";
  assert(bad(b2).includes("label"));
  assert.strictEqual(C.importProgress(T(), "{rusak").ok, false);
});
ok("impor gagal TIDAK mengubah state", () => {
  const S = C.createState(data()); C.addBox(S, 10, [0, 0, 50, 90]);
  const before = JSON.stringify(S.annotations);
  C.importProgress(S, JSON.stringify({ version: 1, dataset_id: "lain", annotations: {} }));
  assert.strictEqual(JSON.stringify(S.annotations), before);
});
console.log("\nSEMUA " + n + " UJI LULUS");

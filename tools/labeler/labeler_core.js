/* Logika inti alat pelabelan deteksi orang. Tanpa DOM: dapat diuji di Node.
 * Format ekspor kompatibel dengan src/evaluator.py:
 *   detection_gt.csv        : frame_idx,x1,y1,x2,y2,label,attrs,source
 *   detection_gt_frames.csv : frame_idx,stratum,status,labeling_mode
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.LabelerCore = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const ATTRS = ["occluded", "truncated", "small"];
  const LABELS = ["person", "ignore"];
  const MIN_SIZE = 4;          // px pada koordinat video asli
  const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

  // ------------------------------------------------------------------ geometri
  const r1 = (v) => Math.round(v * 10) / 10;
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

  function normBox(box, W, H) {
    let [x1, y1, x2, y2] = box.map(Number);
    if (x1 > x2) [x1, x2] = [x2, x1];
    if (y1 > y2) [y1, y2] = [y2, y1];
    return [r1(clamp(x1, 0, W)), r1(clamp(y1, 0, H)), r1(clamp(x2, 0, W)), r1(clamp(y2, 0, H))];
  }
  const boxW = (b) => b[2] - b[0];
  const boxH = (b) => b[3] - b[1];
  const tooSmall = (b) => boxW(b) < MIN_SIZE || boxH(b) < MIN_SIZE;

  function iou(a, b) {
    const ix = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
    const iy = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
    const inter = ix * iy;
    const ua = boxW(a) * boxH(a) + boxW(b) * boxH(b) - inter;
    return ua > 0 ? inter / ua : 0;
  }

  function contains(b, x, y, tol) {
    tol = tol || 0;
    return x >= b[0] - tol && x <= b[2] + tol && y >= b[1] - tol && y <= b[3] + tol;
  }

  /** Box paling atas (terkecil luasnya) yang mengandung titik; return indeks atau -1. */
  function hitTest(boxes, x, y, tol) {
    let best = -1, bestArea = Infinity;
    boxes.forEach((o, i) => {
      if (contains(o.box, x, y, tol)) {
        const a = boxW(o.box) * boxH(o.box);
        if (a < bestArea) { best = i; bestArea = a; }
      }
    });
    return best;
  }

  function handleAt(box, x, y, tol) {
    const [x1, y1, x2, y2] = box, mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const pts = { nw: [x1, y1], n: [mx, y1], ne: [x2, y1], e: [x2, my], se: [x2, y2], s: [mx, y2], sw: [x1, y2], w: [x1, my] };
    for (const h of HANDLES) {
      if (Math.abs(x - pts[h][0]) <= tol && Math.abs(y - pts[h][1]) <= tol) return h;
    }
    return null;
  }

  function resizeBox(box, handle, dx, dy) {
    let [x1, y1, x2, y2] = box;
    if (handle.includes("w")) x1 += dx;
    if (handle.includes("e")) x2 += dx;
    if (handle.includes("n")) y1 += dy;
    if (handle.includes("s")) y2 += dy;
    return [x1, y1, x2, y2];
  }

  function moveBox(box, dx, dy, W, H) {
    const w = boxW(box), h = boxH(box);
    const x1 = clamp(box[0] + dx, 0, W - w), y1 = clamp(box[1] + dy, 0, H - h);
    return [x1, y1, x1 + w, y1 + h];
  }

  /** Petunjuk atribut (TIDAK ditambahkan otomatis): menyentuh tepi frame / tinggi kecil. */
  function suggestAttrs(box, W, H) {
    const m = 2, out = [];
    if (box[0] <= m || box[1] <= m || box[2] >= W - m || box[3] >= H - m) out.push("truncated");
    if (boxH(box) < 40) out.push("small");
    return out;
  }

  // ------------------------------------------------------------------ state
  function csvEscape(v) {
    const s = String(v);
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  function createState(data, mode) {
    return {
      data: data,
      mode: mode === "assisted" ? "assisted" : "blind",
      annotations: {},
      nextId: 1,
      undo: {},
      redo: {},
      minConf: data.conf_report != null ? data.conf_report : 0.25,
    };
  }

  function frameInfo(S, frameIdx) {
    const f = S.data.frames.find((x) => x.frame_idx === frameIdx);
    if (!f) throw new Error("frame tidak ada di dataset: " + frameIdx);
    return f;
  }

  function ann(S, frameIdx) {
    frameInfo(S, frameIdx);
    if (!S.annotations[frameIdx]) {
      S.annotations[frameIdx] = { status: "pending", boxes: [], revealed: false, consumed: [], labeling_mode: "" };
    }
    return S.annotations[frameIdx];
  }

  const snap = (a) => JSON.stringify({ status: a.status, boxes: a.boxes, revealed: a.revealed, consumed: a.consumed, labeling_mode: a.labeling_mode });

  function pushUndo(S, frameIdx) {
    const a = ann(S, frameIdx);
    (S.undo[frameIdx] = S.undo[frameIdx] || []).push(snap(a));
    if (S.undo[frameIdx].length > 100) S.undo[frameIdx].shift();
    S.redo[frameIdx] = [];
  }

  function restore(S, frameIdx, s) {
    const o = JSON.parse(s), a = ann(S, frameIdx);
    a.status = o.status; a.boxes = o.boxes; a.revealed = o.revealed; a.consumed = o.consumed; a.labeling_mode = o.labeling_mode;
  }

  function undo(S, frameIdx) {
    const st = S.undo[frameIdx];
    if (!st || !st.length) return false;
    (S.redo[frameIdx] = S.redo[frameIdx] || []).push(snap(ann(S, frameIdx)));
    restore(S, frameIdx, st.pop());
    return true;
  }

  function redo(S, frameIdx) {
    const st = S.redo[frameIdx];
    if (!st || !st.length) return false;
    (S.undo[frameIdx] = S.undo[frameIdx] || []).push(snap(ann(S, frameIdx)));
    restore(S, frameIdx, st.pop());
    return true;
  }

  function findBox(S, frameIdx, id) {
    return ann(S, frameIdx).boxes.find((b) => b.id === id) || null;
  }

  function addBox(S, frameIdx, box, opts) {
    opts = opts || {};
    const nb = normBox(box, S.data.frame_width, S.data.frame_height);
    if (tooSmall(nb)) return null;
    pushUndo(S, frameIdx);
    const o = {
      id: S.nextId++, box: nb, label: LABELS.includes(opts.label) ? opts.label : "person",
      attrs: (opts.attrs || []).filter((x) => ATTRS.includes(x)), source: opts.source || "manual",
    };
    ann(S, frameIdx).boxes.push(o);
    return o;
  }

  /** Ubah koordinat. opts.undo=false dipakai saat drag (undo dicatat sekali lewat beginEdit). */
  function updateBox(S, frameIdx, id, box, opts) {
    const o = findBox(S, frameIdx, id);
    if (!o) return false;
    const nb = normBox(box, S.data.frame_width, S.data.frame_height);
    if (tooSmall(nb)) return false;
    if (!opts || opts.undo !== false) pushUndo(S, frameIdx);
    o.box = nb;
    if (o.source.startsWith("proposal")) o.source = "proposal_edited";
    return true;
  }

  const beginEdit = (S, frameIdx) => pushUndo(S, frameIdx);

  function deleteBox(S, frameIdx, id) {
    const a = ann(S, frameIdx), i = a.boxes.findIndex((b) => b.id === id);
    if (i < 0) return false;
    pushUndo(S, frameIdx);
    a.boxes.splice(i, 1);
    return true;
  }

  function setLabel(S, frameIdx, id, label) {
    const o = findBox(S, frameIdx, id);
    if (!o || !LABELS.includes(label) || o.label === label) return false;
    pushUndo(S, frameIdx);
    o.label = label;
    return true;
  }

  function toggleAttr(S, frameIdx, id, attr) {
    const o = findBox(S, frameIdx, id);
    if (!o || !ATTRS.includes(attr)) return false;
    pushUndo(S, frameIdx);
    const i = o.attrs.indexOf(attr);
    if (i >= 0) o.attrs.splice(i, 1); else o.attrs.push(attr);
    return true;
  }

  // ------------------------------------------------------------------ proposal
  /** Proposal yang boleh tampil. Mode buta: hanya setelah `reveal`, dan hanya yang BELUM tercakup kotak buatan sendiri. */
  function visibleProposals(S, frameIdx) {
    const f = frameInfo(S, frameIdx), a = ann(S, frameIdx);
    if (S.mode === "blind" && !a.revealed) return [];
    const out = [];
    (f.proposals || []).forEach((p, i) => {
      if (a.consumed.includes(i) || p.conf < S.minConf) return;
      if (S.mode === "blind" && a.boxes.some((b) => iou(b.box, p.box) >= 0.3)) return;
      out.push({ index: i, box: p.box, conf: p.conf, sources: p.sources });
    });
    return out;
  }

  function reveal(S, frameIdx, on) {
    const a = ann(S, frameIdx);
    if (a.revealed === !!on) return false;
    pushUndo(S, frameIdx);
    a.revealed = !!on;
    return true;
  }

  function acceptProposal(S, frameIdx, index) {
    const f = frameInfo(S, frameIdx), a = ann(S, frameIdx), p = (f.proposals || [])[index];
    if (!p || a.consumed.includes(index)) return null;
    const o = addBox(S, frameIdx, p.box, { source: "proposal:" + p.sources.join("+") });
    if (!o) return null;
    a.consumed.push(index);
    return o;
  }

  function acceptAll(S, frameIdx) {
    return visibleProposals(S, frameIdx).map((p) => acceptProposal(S, frameIdx, p.index)).filter(Boolean);
  }

  // ------------------------------------------------------------------ status
  function labelingMode(S, a) {
    if (S.mode === "assisted") return "assisted";
    return a.revealed ? "blind_reviewed" : "blind";
  }

  function markDone(S, frameIdx) {
    const a = ann(S, frameIdx);
    pushUndo(S, frameIdx);
    a.status = "done";
    a.labeling_mode = labelingMode(S, a);
    return { ok: true, empty: a.boxes.length === 0 };
  }

  function markPending(S, frameIdx) {
    const a = ann(S, frameIdx);
    if (a.status === "pending") return false;
    pushUndo(S, frameIdx);
    a.status = "pending";
    a.labeling_mode = "";
    return true;
  }

  /** Indeks (posisi di data.frames) pending berikutnya setelah `from`, melingkar; -1 bila semua selesai. */
  function nextPending(S, from, filter) {
    const fr = S.data.frames, n = fr.length;
    for (let k = 1; k <= n; k++) {
      const i = (from + k) % n, f = fr[i];
      if (filter && !filter(f)) continue;
      if (ann(S, f.frame_idx).status === "pending") return i;
    }
    return -1;
  }

  function stats(S) {
    const out = { total: S.data.frames.length, done: 0, pending: 0, boxes: 0, byStratum: {} };
    S.data.frames.forEach((f) => {
      const a = ann(S, f.frame_idx), s = (out.byStratum[f.stratum] = out.byStratum[f.stratum] || { total: 0, done: 0 });
      s.total++;
      if (a.status === "done") { out.done++; s.done++; } else out.pending++;
      out.boxes += a.boxes.length;
    });
    return out;
  }

  // ------------------------------------------------------------------ ekspor / impor
  function exportCSV(S) {
    const g = ["frame_idx,x1,y1,x2,y2,label,attrs,source"];
    const fr = ["frame_idx,stratum,status,labeling_mode"];
    S.data.frames.slice().sort((a, b) => a.frame_idx - b.frame_idx).forEach((f) => {
      const a = ann(S, f.frame_idx);
      a.boxes.forEach((o) => {
        g.push([f.frame_idx, o.box[0], o.box[1], o.box[2], o.box[3], o.label, o.attrs.join("|"), o.source].map(csvEscape).join(","));
      });
      fr.push([f.frame_idx, f.stratum, a.status, a.labeling_mode].map(csvEscape).join(","));
    });
    return { gt: g.join("\n") + "\n", frames: fr.join("\n") + "\n" };
  }

  function exportProgress(S) {
    return JSON.stringify({ version: 1, dataset_id: S.data.dataset_id, mode: S.mode, nextId: S.nextId, annotations: S.annotations });
  }

  function importProgress(S, text) {
    let o;
    try { o = JSON.parse(text); } catch (e) { return { ok: false, message: "JSON tidak valid" }; }
    if (!o || o.version !== 1 || typeof o.annotations !== "object") return { ok: false, message: "format progres tidak dikenal" };
    if (o.dataset_id !== S.data.dataset_id) return { ok: false, message: "progres berasal dari dataset/sampel frame yang berbeda" };
    const W = S.data.frame_width, H = S.data.frame_height, valid = new Set(S.data.frames.map((f) => f.frame_idx));
    const next = {};
    let maxId = 0;
    for (const k of Object.keys(o.annotations)) {
      const fi = Number(k);
      if (!valid.has(fi)) return { ok: false, message: "frame " + k + " tidak ada di dataset" };
      const a = o.annotations[k];
      if (!a || !["pending", "done"].includes(a.status) || !Array.isArray(a.boxes)) return { ok: false, message: "anotasi frame " + k + " rusak" };
      const boxes = [];
      for (const b of a.boxes) {
        if (!Array.isArray(b.box) || b.box.length !== 4 || b.box.some((v) => typeof v !== "number" || !isFinite(v))) return { ok: false, message: "kotak rusak di frame " + k };
        const nb = normBox(b.box, W, H);
        if (tooSmall(nb)) return { ok: false, message: "kotak terlalu kecil di frame " + k };
        if (!LABELS.includes(b.label)) return { ok: false, message: "label tidak dikenal di frame " + k };
        boxes.push({ id: Number(b.id), box: nb, label: b.label, attrs: (b.attrs || []).filter((x) => ATTRS.includes(x)), source: String(b.source || "manual") });
        maxId = Math.max(maxId, Number(b.id) || 0);
      }
      next[fi] = { status: a.status, boxes: boxes, revealed: !!a.revealed, consumed: Array.isArray(a.consumed) ? a.consumed.map(Number) : [], labeling_mode: String(a.labeling_mode || "") };
    }
    S.annotations = next;
    S.nextId = Math.max(Number(o.nextId) || 1, maxId + 1);
    S.mode = o.mode === "assisted" ? "assisted" : "blind";
    S.undo = {}; S.redo = {};
    return { ok: true, message: "progres dimuat" };
  }

  return {
    ATTRS, LABELS, MIN_SIZE, HANDLES,
    normBox, boxW, boxH, iou, contains, hitTest, handleAt, resizeBox, moveBox, suggestAttrs,
    createState, ann, addBox, updateBox, beginEdit, deleteBox, setLabel, toggleAttr, undo, redo, findBox,
    visibleProposals, reveal, acceptProposal, acceptAll, markDone, markPending, nextPending, stats,
    exportCSV, exportProgress, importProgress, csvEscape,
  };
});

import json, os, re, subprocess, tempfile
from pathlib import Path
from _h import ROOT, check, done
from src.crossing_eval import load_crossing_gt
from src.crossing_labeler_builder import build_config, build_labeler

cfg = build_config(ROOT / "configs" / "doors.json", 12.056, ROOT / "outputs" / "events" / "yolo26s_events.csv")
check("pintu berurutan D1..D4 (tombol 1-4 = D1-D4)", [d["id"] for d in cfg["doors"]] == ["D1", "D2", "D3", "D4"])
check("pintu aktif: D1, D3, D4", [d["id"] for d in cfg["doors"] if d["active"]] == ["D1", "D3", "D4"])
check("pintu nonaktif tanpa garis ambang/koridor", all(d["line"] is None and d["corridor"] is None for d in cfg["doors"] if not d["active"]))
pc = build_config(ROOT / "configs" / "doors.json", 12.056, None, ROOT / "data" / "input" / "set1_pts.csv")
check("PTS asli video tertanam (13521 frame, naik monoton)", pc["pts"] is not None and len(pc["pts"]) == 13521 and all(b > a for a, b in zip(pc["pts"], pc["pts"][1:])))
check("prediksi tertanam tetapi tersembunyi (showPred=false)", len(cfg["pred"]) > 0 and cfg["showPred"] is False)
with tempfile.TemporaryDirectory() as d:
    out = build_labeler(ROOT / "configs" / "doors.json", 12.056, None, Path(d) / "x.html")
    h = out.read_text(encoding="utf-8")
    check("HTML dirakit tanpa penanda sisa", "/*CONFIG_JSON*/null" not in h and '"fps":12.056' in h)
    js = re.search(r"<script>(.*?)</script>", h, re.S).group(1)
    core = js[js.index("// CORE-START"):js.index("// CORE-END")]
    node = r"""
const assert = require('assert'); const m = {}; (function(module){ %s })(m);
const c = m.exports;
assert.strictEqual(c.fmtTs(75), '00:01:15.0'); assert.strictEqual(c.fmtTs(75.96), '00:01:16.0'); assert.strictEqual(c.fmtTs(3599.97), '01:00:00.0');
assert.strictEqual(c.parseTs('00:01:15.5'), 75.5); assert.strictEqual(c.parseTs('02:10'), 130);
let L = []; c.addLabel(L, 10.04, 'D1', 'IN', 1); c.addLabel(L, 5.2, 'D3', 'OUT', 2);
const csv = c.labelsToCsv(L);
assert.strictEqual(csv.split('\n')[0], 'timestamp,door_id,ground_truth_direction,person_count');
assert.strictEqual(csv.split('\n')[1], '00:00:05.2,D3,OUT,2');
const back = c.csvToLabels(csv); assert.strictEqual(back.length, 2); assert.strictEqual(back[1].t, 10);
assert.throws(() => c.addLabel(L, 1, 'D1', 'MASUK', 1));
assert.throws(() => c.csvToLabels('timestamp,door_id,ground_truth_direction,person_count\n00:00:01.0,D1,MASUK,1\n'));
assert.throws(() => c.csvToLabels('a,b\n1,2\n'));
assert.deepStrictEqual(c.summarize(L).D3, {IN:0, OUT:2, NO_CROSSING:0, UNCERTAIN:0});
assert.deepStrictEqual(c.segFrames([6.5, 2], 12.056), [24, 78]);
const P = [0, 0.08, 0.16, 0.30, 0.38];
assert.strictEqual(c.timeToFrame(P, 0.2, 12), 2); assert.strictEqual(c.timeToFrame(P, 0.30, 12), 3); assert.strictEqual(c.timeToFrame(P, 99, 12), 4); assert.strictEqual(c.timeToFrame(P, -1, 12), 0);
assert.strictEqual(c.timeToFrame(null, 2, 12.056), 24);
assert.deepStrictEqual(c.segFrames([0.35, 0.1], 12, P), [1, 3]);
require('fs').writeFileSync(process.argv[2], csv);
console.log('node-ok');
""" % core
    p = Path(d) / "t.js"; p.write_text(node, encoding="utf-8")
    r = subprocess.run(["node", str(p), str(Path(d) / "out.csv")], capture_output=True, text=True)
    check("fungsi inti JS lulus uji node", r.returncode == 0 and "node-ok" in r.stdout)
    gt = load_crossing_gt(Path(d) / "out.csv")
    check("CSV hasil alat dapat dimuat evaluator Python", [(g["door_id"], g["dir"]) for g in gt] == [("D3", "OUT"), ("D1", "IN")] and abs(gt[0]["t"] - 5.2) < 1e-6)
# uji browser sungguhan (opsional: butuh playwright + chromium terpasang)
chrome = "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"
pw = "/opt/npm-tools/node_modules/playwright"
if Path(chrome).is_file() and Path(pw).is_dir() and Path("/tmp/synth.webm").is_file() and Path("/tmp/pw_test.js").is_file():
    r = subprocess.run(["node", "/tmp/pw_test.js"], capture_output=True, text=True, cwd="/tmp")
    res = json.loads(r.stdout[r.stdout.index("{"):]) if "{" in r.stdout else {}
    check("browser: tanpa error JS", res.get("errs") == [])
    check("browser: tombol 3 = D3 (bukan D2)", any(x.startswith("00:00:05.0 D3 OUT") for x in res.get("rows", [])))
    check("browser: urungkan membatalkan label terakhir", res.get("nlab") == "3")
    check("browser: label bertahan setelah muat ulang", res.get("afterReload") == "3")
    check("browser: prediksi tersembunyi sebelum dikonfirmasi", res.get("predHidden") is True)
else:
    print("lewati: uji browser (playwright/chromium/video sintetis tidak tersedia)")
done()

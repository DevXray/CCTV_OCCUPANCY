const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ executablePath: '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome', args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required'] });
  const ctx = await b.newContext({ acceptDownloads: true, viewport: { width: 1400, height: 900 } });
  const p = await ctx.newPage();
  const errs = []; p.on('pageerror', e => errs.push(String(e))); p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await p.goto('file:///tmp/work/CCTV_OCCUPANCY/outputs/crossing_labeler/crossing_labeler.html');
  await p.setInputFiles('#file', '/tmp/synth.webm');
  await p.waitForFunction(() => document.getElementById('vid').readyState >= 1 && document.getElementById('vid').duration > 1, null, { timeout: 15000 });
  const dur = await p.evaluate(() => document.getElementById('vid').duration);
  const out = { dur, errs };
  // seek ke 2.0 s dan beri label
  await p.evaluate(() => { const v = document.getElementById('vid'); v.currentTime = 2.0; });
  await p.waitForTimeout(400);
  await p.keyboard.press('1'); await p.keyboard.press('i');
  await p.evaluate(() => { document.getElementById('vid').currentTime = 5.0; }); await p.waitForTimeout(400);
  await p.keyboard.press('3'); await p.keyboard.press('o');
  await p.evaluate(() => { document.getElementById('vid').currentTime = 6.5; }); await p.waitForTimeout(400);
  await p.keyboard.press('b');
  await p.keyboard.press('n');                       // D3 NO_CROSSING
  await p.keyboard.press('u');
  await p.keyboard.press('z');                       // urungkan UNCERTAIN
  out.nlab = await p.evaluate(() => document.getElementById('nlab').textContent);
  out.rows = await p.evaluate(() => Array.from(document.querySelectorAll('#rows tr')).map(r => r.innerText.replace(/\s+/g, ' ')));
  out.segyaml = await p.evaluate(() => document.getElementById('segyaml').textContent);
  // frame step
  const t0 = await p.evaluate(() => document.getElementById('vid').currentTime);
  await p.keyboard.press('ArrowRight'); await p.waitForTimeout(300);
  out.step = (await p.evaluate(() => document.getElementById('vid').currentTime)) - t0;
  // ekspor
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#btnExport')]);
  const path = '/tmp/exported_gt.csv'; await dl.saveAs(path); out.csv = fs.readFileSync(path, 'utf8');
  // reload: label tersimpan di localStorage
  await p.reload(); await p.setInputFiles('#file', '/tmp/synth.webm'); await p.waitForTimeout(800);
  out.afterReload = await p.evaluate(() => document.getElementById('nlab').textContent);
  // impor CSV
  fs.writeFileSync('/tmp/imp.csv', 'timestamp,door_id,ground_truth_direction,person_count\n00:00:08.0,D1,OUT,1\n');
  await p.setInputFiles('#fileCsv', '/tmp/imp.csv'); await p.waitForTimeout(300);
  out.afterImport = await p.evaluate(() => document.getElementById('nlab').textContent);
  // prediksi tersembunyi sampai dikonfirmasi
  out.predHidden = await p.evaluate(() => document.getElementById('predinfo').textContent === '');
  p.once('dialog', d => d.accept()); await p.click('#bPred'); await p.waitForTimeout(200);
  out.predShown = await p.evaluate(() => document.getElementById('predinfo').textContent);
  await p.screenshot({ path: '/tmp/labeler_shot.png' });
  console.log(JSON.stringify(out, null, 1));
  await b.close();
})();

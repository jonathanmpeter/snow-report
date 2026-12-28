// Builds ../index.html from template.html (fixed map outlines + projection). Run once; weekly updates only replace ../data.json.
// Usage: node build.mjs            -> writes ../index.html
//        node build.mjs shots      -> also serves the folder above and saves screenshots to ./shots
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { geoConicEqualArea, geoPath, geoCircle } from 'd3-geo';
import { feature, mesh } from 'topojson-client';
const require = createRequire(import.meta.url);
const us = require('us-atlas/states-10m.json');
const here = path.dirname(fileURLToPath(import.meta.url)), site = path.join(here, '..');

const W = 700, H = 540, HOME = [-73.498, 41.281];
const ids = { '36': 'NY', '50': 'VT', '33': 'NH', '25': 'MA', '23': 'ME', '09': 'CT', '44': 'RI' }, ctx = ['34', '42'];
const states = feature(us, us.objects.states).features;
const main = states.filter(f => ids[f.id]), context = states.filter(f => ctx.includes(f.id));
const proj = geoConicEqualArea().parallels([42, 45]).rotate([73.5, 0]).fitExtent([[14, 10], [W - 14, H - 14]], { type: 'FeatureCollection', features: main.filter(f => ['36', '23', '25'].includes(f.id)) });
const gp = geoPath(proj).digits(1);
let s = context.map(f => `<path d="${gp(f)}" fill="var(--land2)"/>`).join('');
s += main.map(f => `<path d="${gp(f)}" fill="var(${['09', '44'].includes(f.id) ? '--land2' : '--land'})"/>`).join('');
s += `<path d="${gp(mesh(us, us.objects.states, (a, b) => a !== b && (ids[a.id] || ids[b.id] || ctx.includes(a.id) || ctx.includes(b.id))))}" fill="none" stroke="var(--panel)" stroke-width="1.5"/>`;
for (const h of [3, 5]) {
  const deg = h * 58 / 1.3 / 69.0;
  s += `<path d="${gp(geoCircle().center(HOME).radius(deg)())}" fill="none" stroke="var(--muted)" stroke-width="1.2" stroke-dasharray="6 4"/>`;
  const bb = 262 * Math.PI / 180, [lx, ly] = proj([HOME[0] + deg * Math.sin(bb) / Math.cos(HOME[1] * Math.PI / 180), HOME[1] + deg * Math.cos(bb)]);
  s += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" font-size="11.5" fill="var(--muted)" text-anchor="middle" paint-order="stroke" stroke="var(--land2)" stroke-width="6">about ${h} h drive</text>`;
}
// closed-form projection for the page, checked against d3
const rad = Math.PI / 180, p0 = 42 * rad, p1 = 45 * rad, n = (Math.sin(p0) + Math.sin(p1)) / 2, c = 1 + Math.sin(p0) * (2 * n - Math.sin(p0)), r0 = Math.sqrt(c) / n, k = proj.scale();
const raw = (lon, lat) => { const l = (lon + 73.5) * rad * n, r = Math.sqrt(c - 2 * n * Math.sin(lat * rad)) / n; return [k * r * Math.sin(l), -k * (r0 - r * Math.cos(l))]; };
const a = proj([-73.5, 43]), b = raw(-73.5, 43), PJ = { n, c, r0, k, tx: a[0] - b[0], ty: a[1] - b[1], rot: 73.5 };
const mine = (lon, lat) => { const q = raw(lon, lat); return [PJ.tx + q[0], PJ.ty + q[1]]; };
let worst = 0; for (const [lon, lat] of [[-79, 42.1], [-68.2, 46.9], [-70.9, 44.1], [-74.2, 42.2], HOME]) { const d = proj([lon, lat]), m = mine(lon, lat); worst = Math.max(worst, Math.hypot(d[0] - m[0], d[1] - m[1])); }
if (worst > 0.05) throw new Error('projection mismatch ' + worst);
const home = proj(HOME).map(v => +v.toFixed(1));
const html = fs.readFileSync(path.join(here, 'template.html'), 'utf8')
  .replace("'__STATIC_MAP__'", () => JSON.stringify(s)).replace('__PROJ__', () => JSON.stringify(PJ)).replace('__HOME__', () => JSON.stringify(home));
fs.writeFileSync(path.join(site, 'index.html'), html);
console.log('index.html', html.length, 'bytes; projection error', worst.toExponential(1), 'px');

if (process.argv[2] === 'shots') {
  const { chromium } = require('playwright');
  const out = path.join(here, 'shots'); fs.mkdirSync(out, { recursive: true });
  const srv = http.createServer((q, r) => { const f = path.join(site, q.url === '/' ? 'index.html' : path.basename(q.url.split('?')[0])); fs.readFile(f, (e, d) => { if (e) { r.writeHead(404); r.end(); } else { r.writeHead(200, { 'content-type': f.endsWith('.json') ? 'application/json' : 'text/html' }); r.end(d); } }); });
  await new Promise(r => srv.listen(0, '127.0.0.1', r)); const url = `http://127.0.0.1:${srv.address().port}/`;
  const browser = await chromium.launch();
  for (const [name, width, scheme, grey, openAll] of [['wide', 860, 'light', false, false], ['wide-open-grey', 860, 'light', true, true], ['phone', 400, 'light', false, false], ['phone-open', 400, 'light', false, true], ['wide-dark', 860, 'dark', false, false]]) {
    const pg = await browser.newPage({ viewport: { width, height: 900 }, deviceScaleFactor: 1, colorScheme: scheme });
    const errs = []; pg.on('pageerror', e => errs.push(e.message)); pg.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
    await pg.goto(url, { waitUntil: 'networkidle' });
    if (openAll) { await pg.click(width > 780 ? '#top10 .hs[data-k="past7"]' : '#top10 .sortbar button[data-k="past7"]'); await pg.click(width > 780 ? '#regions .hs[data-k="snow"]' : '#regions .sortbar button[data-k="snow"]'); await pg.click('#tbl summary'); await pg.click('#grid button[data-k="fc"]'); await pg.click('#meas button[data-m="wind"]'); const el = await pg.$('#table-card'); await el.screenshot({ path: path.join(out, name + '-table.png') }); console.log('csv lines', await pg.evaluate(() => { document.getElementById('copy').click(); return new Promise(r => setTimeout(() => r(document.getElementById('csv').value.split('\n').slice(0, 2).join(' || ').slice(0, 700) + ' ... hidden=' + document.getElementById('csv').hidden + ' btn=' + document.getElementById('copy').textContent), 300)); })); }
    if (grey) await pg.addStyleTag({ content: 'html{filter:grayscale(1)}' });
    await pg.screenshot({ path: path.join(out, name + '.png'), fullPage: true });
    console.log(name, 'errors:', errs.length ? errs : 'none', 'scrollW', await pg.evaluate(() => document.documentElement.scrollWidth));
    await pg.close();
  }
  await browser.close(); srv.close();
}

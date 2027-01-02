// Draws the frames of the animated banner for the pow alert email (same look as the pow rows on the snow page), one folder per level.
// Then, for each level:  ffmpeg -framerate 10 -i lvN/f%02d.png -filter_complex "[0:v]split[a][b];[a]palettegen=max_colors=48:stats_mode=diff[p];[b][p]paletteuse=dither=none" -loop 0 powN.gif
// The finished pow1.gif, pow2.gif and pow3.gif are kept beside this file; rerun only to change the look.
const { chromium } = require('playwright'); const fs = require('fs');
const W = 690, H = 126, N = 36;                       // 1.5x of 460 x 84; 36 frames of 100 ms = a 3.6 s loop
(async () => {
  const b = await chromium.launch(); const pg = await b.newPage({ viewport: { width: W, height: H } });
  await pg.setContent(`<canvas id="c" width="${W}" height="${H}"></canvas>`);
  for (const lv of [1, 2, 3]) {
    fs.mkdirSync('lv' + lv, { recursive: true });
    for (let f = 0; f < N; f++) {
      const url = await pg.evaluate(([lv, f, N, W, H]) => {
        const c = document.getElementById('c'), x = c.getContext('2d'), t = f / N;                 // t: 0..1 through the loop
        const bg = { 1: '#2a62ad', 2: '#143a78', 3: '#040d24' }[lv];
        x.fillStyle = bg; x.fillRect(0, 0, W, H);
        let seed = 7 * lv; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;    // same flakes every frame
        const HH = H + 24;
        // snow: more, bigger and faster flakes at each level; every flake falls a whole number of screens per loop, so the loop is seamless
        const flakes = { 1: 26, 2: 60, 3: 120 }[lv];
        for (let i = 0; i < flakes; i++) {
          const big = rnd() < { 1: 0, 2: .2, 3: .35 }[lv], r = big ? 3 + rnd() * 2.2 : 1.5 + rnd() * 1.2, laps = lv === 1 ? 1 : lv === 2 ? 1 + (rnd() < .5) : 2 + (rnd() < .5);
          const fx = rnd() * W, fy = (rnd() * HH + t * laps * HH) % HH - 12, sway = Math.sin((t * laps + rnd()) * Math.PI * 2) * 5;
          x.globalAlpha = { 1: .55, 2: .65, 3: .8 }[lv] * (big ? .9 : 1); x.fillStyle = '#fff'; x.beginPath(); x.arc(fx + sway, fy, r, 0, 7); x.fill();
        }
        // words that swell and fade in turn: one small "pow", three "POW", five big "POW!"
        const words = { 1: [[.76, .52, 0]], 2: [[.68, .5, 0], [.87, .42, .34], [.77, .62, .67]], 3: [[.66, .44, 0], [.85, .6, .2], [.75, .36, .4], [.9, .5, .6], [.71, .62, .8]] }[lv];   // kept to the right of the title
        const txt = { 1: 'pow', 2: 'POW', 3: 'POW!' }[lv], size = { 1: 30, 2: 38, 3: 46 }[lv];
        for (const [wx, wy, ph] of words) {
          const p = ((t - ph) % 1 + 1) % 1, span = .5; if (p > span) continue; const q = p / span;       // q: 0..1 through one pop
          const op = q < .25 ? q / .25 * .75 : q < .6 ? .75 - (q - .25) / .35 * .2 : .55 * (1 - (q - .6) / .4), sc = .3 + q * 1.6;
          x.save(); x.translate(wx * W, wy * H); x.rotate(-8 * Math.PI / 180); x.scale(sc, sc); x.globalAlpha = op;
          x.fillStyle = lv === 3 ? '#8cc2ff' : '#ffffff'; x.font = `italic 800 ${size}px Inter, Arial, sans-serif`; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(txt, 0, 0); x.restore();
        }
        // the title, always readable: a soft dark plate behind it, then the words
        x.globalAlpha = 1; const flake = '\u2744'.repeat(lv), title = 'POW ALERT';
        x.font = `800 ${lv === 3 ? 36 : 33}px Inter, Arial, sans-serif`; x.textAlign = 'left'; x.textBaseline = 'middle';
        const tw = x.measureText(flake + '  ' + title).width; x.fillStyle = bg; x.globalAlpha = .72; x.beginPath(); x.roundRect(14, H / 2 - 30, tw + 28, 60, 10); x.fill();
        x.globalAlpha = 1; x.fillStyle = '#fff'; x.fillText(flake + '  ' + title, 28, H / 2 + 1);
        return c.toDataURL('image/png');
      }, [lv, f, N, W, H]);
      fs.writeFileSync(`lv${lv}/f${String(f).padStart(2, '0')}.png`, Buffer.from(url.split(',')[1], 'base64'));
    }
  }
  await b.close(); console.log('frames done');
})();

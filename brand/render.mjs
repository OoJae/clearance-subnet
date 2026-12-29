// The brand's pictures and its film.   node brand/render.mjs http://127.0.0.1:PORT/ [names…]   needs playwright-core (PLAYWRIGHT_CORE=its folder), Chrome and ffmpeg
import { createRequire } from 'module';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const [url, ...names] = process.argv.slice(2), out = fileURLToPath(new URL('pictures/', import.meta.url)), want = n => !names.length || names.includes(n);
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
const open = async (w, h, what, scale = 1) => { const p = await (await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: scale })).newPage(); p.on('pageerror', e => { console.log(String(e)); process.exitCode = 1; }); await p.goto(url + what); return p; };
for (const [n, w, h] of [['share', 1200, 630], ['cover', 1600, 900], ['header', 1500, 500], ['seal', 1600, 900]]) if (want(n)) { const p = await open(w, h, 'brand/pictures.html?' + n); await p.waitForFunction(() => document.title === 'ready'); await p.screenshot({ path: `${out}${n}.jpg`, quality: 92 }); await p.close(); }
for (const [n, file, size] of [['avatar', 'avatar', 512], ['icon', 'avatar', 180]]) if (want(n)) { const p = await open(size, size, 'brand/logo/' + file + '.svg'); await p.screenshot({ path: `${out}${n}-${size}.png` }); await p.close(); }
if (want('clip')) {
  // three pages draw a third of the film each; the frames go to ffmpeg in order
  const FPS = 30, N = 3, pages = await Promise.all(Array.from({ length: N }, async () => { const p = await open(1920, 1080, 'brand/pictures.html?clip'); await p.waitForFunction(() => document.title === 'ready'); return p; }));
  const total = Math.round(await pages[0].evaluate(() => END) * FPS), f = spawn('ffmpeg', ['-loglevel', 'error', '-y', '-f', 'image2pipe', '-c:v', 'mjpeg', '-r', FPS, '-i', '-', '-c:v', 'libx264', '-crf', '19', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out + 'clip.mp4'], { stdio: ['pipe', 'inherit', 'inherit'] });
  for (let i = 0; i < total; i += N) for (const s of await Promise.all(pages.map(async (p, k) => { if (i + k >= total) return null; await p.evaluate(s => seek(s), (i + k) / FPS); return p.screenshot({ type: 'jpeg', quality: 95 }); }))) if (s && !f.stdin.write(s)) await new Promise(r => f.stdin.once('drain', r));
  f.stdin.end(); await new Promise(r => f.on('close', r));
}
await b.close();

// The chapters of the landing page as pictures, made from the live scene itself (page/static/story.js), so that both always agree.
//   node page/stills.mjs http://127.0.0.1:PORT/ OUT_DIR      needs playwright-core (PLAYWRIGHT_CORE=its folder) and Chrome
import { createRequire } from 'module';
import { writeFileSync } from 'fs';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const [url, out] = process.argv.slice(2);
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
p.on('pageerror', e => { console.log(String(e)); process.exitCode = 1; });
await p.goto(url);
const roots = await p.evaluate(() => JSON.parse(document.querySelector('script[type=module]').textContent.match(/\{"left".*?\}/)[0]));
for (let i = 0; i < 8; i++) for (const [name, w, h] of [['wide', 1600, 1000], ['tall', 780, 1688]]) {
  const png = await p.evaluate(async ([i, w, h, roots]) => {
    window.__s ||= (await import('./static/story.js')).start(document.querySelector('.story'), roots, { capture: true });
    return window.__s.still(i, w, h);
  }, [i, w, h, roots]);
  writeFileSync(`${out}/${i}-${name}.png`, Buffer.from(png.split(',')[1], 'base64'));
}
await b.close();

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
// The bands that open the other pages: the same cloth, dyed, and raw for the page of the replay.
const band = { gap: 6, fold: 1, light: .2, band: .6, bw: 2.4, cy: .5 }, chapters = [0, 1, 2, 3, 4, 5, 6, 7].map(i => [i, i, ['wide', 1600, 1000], ['tall', 780, 1688]]);
const wide = ['wide', 2000, 860], tall = ['tall', 780, 1040], raw = { ...band, fold: .45, dye: 0, key: 1.2, low: 1.1, shine: .4, band: .4 }, bands = [
  ['red', { ...band, view: 5.6, cx: -6, bx: -5.2, text: [.5, .8, 1, 1.4] }, wide], ['red', { ...band, view: 2.7, cx: -6.2, bx: -5.9, text: [.9, 1.4, 1, 1.4] }, tall],
  ['raw', { ...raw, view: 5.6, cx: -6, bx: -4.6 }, wide], ['raw', { ...raw, view: 2.7, cx: -6.2, bx: -5.3 }, tall]];
for (const [file, i, ...sizes] of [...chapters, ...bands]) for (const [name, w, h] of sizes) {
  const png = await p.evaluate(async ([i, w, h, roots]) => {
    window.__s ||= (await import('./static/story.js')).start(document.querySelector('.story'), roots, { capture: true });
    return window.__s.still(i, w, h);
  }, [i, w, h, roots]);
  writeFileSync(`${out}/${file}-${name}.png`, Buffer.from(png.split(',')[1], 'base64'));
}
await b.close();

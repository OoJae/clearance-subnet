// The scroll story of the landing page. The page scrolls by itself; this only reads where it is and shows the cloth
// in the matching state. pose() is a plain function of the scroll position, so every picture can be made again.
import { Cloth, REST } from './cloth.js';

// One state for each chapter: `wide` for screens, `tall` for phones held upright. `drift` moves on while a chapter stays.
// `text` tells the cloth where white words lie, so that it stays dark enough behind them.
const spot = Cloth.spot({ gap: 8, hx: 426.5, hy: 380.5 });
export const SCENES = [
  { wide: { view: 7.6, cx: -.76, gap: .42, light: .2, band: .8, bx: -1.9, bw: 2.9 }, tall: { view: 3.3, cx: -.98, gap: .27, light: .2, band: .75, bx: -1.3, bw: 1.6 }, text: [.36, .62, .74, .98], textTall: [.9, 1.3, .72, .95] },
  { wide: { view: 8.4, gap: 4.9, light: .25, band: .5, bx: -3, bw: 3 }, tall: { view: 3.6, gap: 3.05, light: .25, band: .3, bx: -1.6, bw: 2 } },
  { wide: { fold: .05, view: 15.4, gap: 8, cx: -11.62, cy: .38, light: .2, low: .25, band: .8, bx: -8.6, bw: 2.9, shade: .5 }, tall: { fold: .05, shade: .5, view: 9.7, gap: 8, cx: -8.26, cy: -5.6, light: .2, low: .25, band: .7, bx: -9.6, bw: 3 }, drift: { bx: 5 } },
  { wide: { fold: 0, view: .36, gap: 8, cx: spot.cx - .074, cy: spot.cy, hole: 6.7, light: .25 }, tall: { fold: 0, view: .165, gap: 8, cx: spot.cx, cy: spot.cy - .083, hole: 5.6, light: .25 }, text: [.44, .56, 1, 1.4], textTall: [1, 1.4, .5, .66] },
  { wide: { fold: .34, view: 6.9, gap: 8, cx: -7.75, dye: 0, light: .2, key: .86, shine: .6, band: .55, bx: -9.6, bw: 3 }, tall: { fold: .34, view: 3.2, gap: 8, cx: -7.4, dye: 0, light: .2, band: .4, bx: -8, bw: 2 } },
  { wide: { view: 7.2, cx: -.86, gap: .216, lock: 1, light: .24, band: .8, bx: -2.4, bw: 2.6 }, tall: { view: 3.3, cx: -.98, gap: .099, lock: 1, light: .22, band: .7, bx: -1.2, bw: 1.6 }, text: [.40, .60, 1, 1.4], textTall: [.9, 1.3, 1, 1.4] },
  { wide: { fold: .5, view: 6.6, cx: -3.75, gap: .4, turn: 1, shine: .10, key: .62, low: .9, light: .42 }, tall: { fold: .5, view: 3.2, cx: -3, gap: .4, turn: 1, shine: .10, key: .62, low: .9, light: .42 }, text: [1, 1.4, 1, 1.4], textTall: [1, 1.4, 1, 1.4] },
  { wide: { fold: .7, view: 7, cx: 0, gap: 9.4, turn: 1, shine: .3, key: .8, light: .3 }, tall: { fold: .7, view: 3.3, cx: 0, gap: 4.6, turn: 1, shine: .3, key: .8, light: .3 } },
];
const NONE = [0, .001, 0, .001], HOLD = .2, smooth = t => t * t * t * (t * (6 * t - 15) + 10), mix = (a, b, t) => a + (b - a) * t;

export function pose(p, tall) {
  p = Math.min(SCENES.length - 1, Math.max(0, p));
  const k = tall ? 'tall' : 'wide', tk = tall ? 'textTall' : 'text', i = Math.min(SCENES.length - 2, Math.floor(p)), f = p - i;
  const t = smooth(Math.min(1, Math.max(0, (f - HOLD) / (1 - 2 * HOLD)))), A = { ...REST, ...SCENES[i][k] }, B = { ...REST, ...SCENES[i + 1][k] };
  for (const [s, X, d] of [[SCENES[i], A, f], [SCENES[i + 1], B, f - 1]]) for (const n in s.drift || {}) X[n] += s.drift[n] * d;
  const out = {}; for (const n in A) out[n] = mix(A[n], B[n], t);
  // zoom by equal steps, and let the point that we close in on travel straight across the screen
  out.view = Math.exp(mix(Math.log(A.view), Math.log(B.view), t));
  for (const n of ['cx', 'cy']) { const goal = A.view < B.view ? A[n] : B[n]; out[n] = goal - mix((goal - A[n]) / A.view, (goal - B[n]) / B.view, t) * out.view; }
  if (B.hole > A.hole) out.hole = B.hole * smooth(Math.max(0, (t - .72) / .28)); else if (A.hole > B.hole) out.hole = A.hole * smooth(Math.max(0, 1 - t / .3));
  out.dye = mix(A.dye, B.dye, smooth(Math.min(1, Math.max(0, (t - .1) / .5))));
  const a = SCENES[i][tk] || NONE, b = SCENES[i + 1][tk] || NONE;
  return { state: out, text: a.map((v, j) => mix(v, b[j], t)) };
}

export function start(story, roots, { capture = false } = {}) {
  const root = document.documentElement, canvas = story.querySelector('canvas'), chapters = [...story.querySelectorAll('.ch')], small = Math.min(innerWidth, innerHeight) < 600;
  const cloth = new Cloth(canvas, { ...roots, quality: small ? .5 : 1, keep: capture });
  let tall, w, h, top, step, dpr = Math.min(devicePixelRatio || 1, small ? 1.75 : 1.8), shown = null, goal = 0, active = -1, seen = true, frame = 0, t0 = 0, time = 0, last = 0, slow = 0, count = 0;
  const point = { x: 0, y: 0, on: 0, px: 0, py: 0, p: 0 }, held = () => root.classList.contains('held');
  const measure = () => {
    const b = canvas.parentNode.getBoundingClientRect(), s = story.getBoundingClientRect();
    top = s.top + scrollY; step = chapters[0].offsetHeight; w = Math.round(b.width); h = Math.round(b.height); tall = w / h < .8; cloth.size(w, h, dpr); wake();
  };
  const read = () => { goal = Math.min(SCENES.length - 1, Math.max(0, (scrollY - top) / step)); };
  const words = () => {
    const i = Math.round(goal);
    if (i !== active) { active = i; chapters.forEach((c, k) => c.classList.toggle('on', k === i)); }
  };
  const paint = now => {
    frame = 0;
    const dt = Math.min(.1, (now - last) / 1000 || .016); last = now; read(); words();
    const want = held() ? Math.round(goal) : goal;
    shown = shown === null || held() ? want : shown + (want - shown) * (1 - Math.exp(-dt * 7.5));      // about a tenth of the way each frame
    if (Math.abs(want - shown) < .0004) shown = want;
    if (!held()) time += dt;
    const { state, text } = pose(shown, tall);
    if (!held()) {
      // the light crosses the cloth once, when the page opens
      const first = Math.min(1, Math.max(0, (now - t0 - 250) / 2600)), e = 1 - Math.pow(1 - first, 3); if (shown < .5) state.bx = mix(state.bx - 5.5 * (1 - shown * 2), state.bx, e);
      point.p += (point.on - point.p) * (1 - Math.exp(-dt * 5)); point.px += (point.x - point.px) * (1 - Math.exp(-dt * 9)); point.py += (point.y - point.py) * (1 - Math.exp(-dt * 9));
      state.press = point.p * Math.min(1, state.fold * 1.4); state.px = state.cx + (point.px - .5) * state.view; state.py = state.cy - (point.py - .5) * state.view * h / w;
    } else state.sway = 0;
    cloth.draw(state, time, text);
    if (!canvas.classList.contains('ready')) canvas.classList.add('ready');
    // a device that cannot keep up gets fewer pixels, then the still pictures
    if (++count > 12 && !held()) { slow = dt > .045 ? slow + 1 : Math.max(0, slow - .25); if (slow > 24) { slow = 0; count = 0; if (dpr > 1) { dpr = 1; cloth.size(w, h, dpr); } else return stop(); } }
    if (seen && !document.hidden && (!held() || shown !== want)) frame = requestAnimationFrame(paint);
  };
  const wake = () => { if (!frame && seen && !document.hidden) { last = performance.now(); frame = requestAnimationFrame(paint); } };
  const stop = () => { cancelAnimationFrame(frame); seen = false; root.classList.remove('live'); };
  if (capture) { measure(); cancelAnimationFrame(frame); seen = false; return { cloth, still(i, W, H) { cloth.size(W, H, 1); const { state, text } = pose(i, W / H < .8); state.sway = 1; cloth.draw(state, 0, text); return canvas.toDataURL('image/png'); } }; }
  new ResizeObserver(() => { const b = canvas.parentNode; if (Math.round(b.clientWidth) !== w || Math.abs(b.clientHeight - h) > 1 || chapters[0].offsetHeight !== step) measure(); }).observe(canvas.parentNode);
  new IntersectionObserver(l => { seen = l[0].isIntersecting && root.classList.contains('live'); wake(); }, { rootMargin: '80px' }).observe(story);
  addEventListener('scroll', wake, { passive: true }); addEventListener('held', wake); addEventListener('pageshow', measure); document.addEventListener('visibilitychange', wake);
  if (matchMedia('(hover:hover)').matches) { story.addEventListener('pointermove', k => { point.x = k.clientX / innerWidth; point.y = k.clientY / innerHeight; point.on = 1; }, { passive: true }); story.addEventListener('pointerleave', () => { point.on = 0; }); }
  canvas.addEventListener('webglcontextlost', k => { k.preventDefault(); stop(); });
  matchMedia('(prefers-reduced-motion:reduce)').addEventListener('change', k => { if (k.matches) stop(); });
  // a link inside a chapter that is out of sight brings its chapter along when it gets the focus
  story.addEventListener('focusin', k => { const i = chapters.indexOf(k.target.closest('.ch')); if (i >= 0 && i !== active) scrollTo({ top: top + i * step + 1, behavior: 'instant' }); });
  t0 = performance.now(); measure(); read(); shown = goal; words();
  return { cloth, measure };
}

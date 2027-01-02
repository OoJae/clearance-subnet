// A seal drawn as cloth. The same outline as clearance/weave.py, character for character.
export function cells(root) {
  if (!/^[0-9a-f]{64}$/i.test(root)) throw new Error('a seal has 64 hex digits');
  const b = root.replace(/./g, h => parseInt(h, 16).toString(2).padStart(4, '0')), q = [];
  for (let y = 0; y < 16; y++) { const r = Array.from(b.slice(16 * y, 16 * y + 16), Number); q.push(r.concat(r.slice().reverse())); }
  return q.concat(q.slice().reverse());
}

export function outline(root) {
  const c = cells(root), n = 32, on = (x, y) => x >= 0 && y >= 0 && x < n && y < n && c[y][x] === 1;
  const start = new Map(), at = (x, y) => start.get(x + ',' + y) || [];
  const add = (x, y, d) => { const k = x + ',' + y; start.has(k) ? start.get(k).push(d) : start.set(k, [d]); };
  const find = (list, d) => list.findIndex(w => w[0] === d[0] && w[1] === d[1]);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (c[y][x]) {
    if (!on(x, y - 1)) add(x, y, [1, 0]);
    if (!on(x + 1, y)) add(x + 1, y, [0, 1]);
    if (!on(x, y + 1)) add(x + 1, y + 1, [-1, 0]);
    if (!on(x - 1, y)) add(x, y + 1, [0, -1]);
  }
  let out = '';
  for (let y = 0; y <= n; y++) for (let x = 0; x <= n; x++) for (let k; (k = find(at(x, y), [1, 0])) >= 0;) {
    at(x, y).splice(k, 1);
    const loop = [];
    let p = [x + 1, y], d = [1, 0], run = 1;
    for (;;) {
      const ways = at(p[0], p[1]), right = [-d[1], d[0]];
      if (p[0] === x && p[1] === y && !ways.length) { loop.push([run, d]); break; }
      const turn = find(ways, right) >= 0 ? right : find(ways, d) >= 0 ? d : [d[1], -d[0]], i = find(ways, turn);
      if (i < 0) { loop.push([run, d]); break; }
      ways.splice(i, 1);
      if (turn[0] === d[0] && turn[1] === d[1]) run++; else { loop.push([run, d]); run = 1; d = turn; }
      p = [p[0] + turn[0], p[1] + turn[1]];
    }
    let x0 = x;
    const last = loop[loop.length - 1];
    if (loop.length > 1 && loop[0][1][0] === last[1][0] && loop[0][1][1] === last[1][1]) { loop[0] = [loop[0][0] + last[0], loop[0][1]]; x0 = x - loop.pop()[0]; }
    out += `M${2 * x0 + 1} ${2 * y}`;
    loop.forEach(([len, [dx, dy]], i) => {
      if (len > 1) out += (dx ? 'h' : 'v') + 2 * (len - 1) * (dx || dy);
      const [ex, ey] = loop[(i + 1) % loop.length][1];
      out += `q${dx} ${dy} ${dx + ex} ${dy + ey}`.replace(/ -/g, '-');
    });
    out += 'z';
  }
  return out;
}

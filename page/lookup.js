// The lookup page: one application by its number, or a list that a firm got from us. Built into the page by lookup.py,
// after HASH (proof.py). Everything that is not ours, a typed number or an opened file, reaches the page as text only.
var M = JSON.parse(document.getElementById('meta').textContent), PT = document.documentElement.lang !== 'en', BASE = PT ? '../lookup/' : 'lookup/';
var L = PT ? 1 : 0, LOC = PT ? 'pt-BR' : 'en-GB', KINDS = [
  ['decided', 'decidido'], ['approved', 'deferido'], ['refused over an earlier mark', 'indeferido por marca anterior'],
  ['suspended over an earlier mark', 'sobrestado por marca anterior'], ['refused for another reason', 'indeferido por outro motivo'],
  ['suspended, with no earlier mark named', 'sobrestado, sem marca anterior indicada'],
  ['refused, naming only marks that are still undecided', 'indeferido, com base apenas em marcas ainda não decididas']];
var KIND = { none: 1, xix: 2, sob: 3, other_refusal: 4, suspend_noblock: 5, xix_pending_only: 6 };

function t(en, pt) { return PT ? pt : en }
function h(tag, attrs) {
  var n = document.createElement(tag);
  for (var k in attrs || {}) if (k === 'on') n.addEventListener('click', attrs.on); else if (attrs[k] != null) n.setAttribute(k, attrs[k]);
  [].slice.call(arguments, 2).forEach(function add(c) { if (Array.isArray(c)) c.forEach(add); else if (c != null && c !== false) n.append(c) });
  return n;
}
function num(x) { return x.toLocaleString(LOC) }
function pct(x, d) { return (100 * x).toLocaleString(LOC, { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }) + '%' }
function p9(n) { return ('00000000' + n).slice(-9) }
function dayOf(issue) {
  var i = issue - M.dates.from, all = M.dates.all, last = all.length - 1;
  if (i < 0) return null;
  var d = new Date(all[Math.min(i, last)] + 'T12:00:00Z');
  d.setUTCDate(d.getUTCDate() + 7 * Math.max(0, i - last));
  return d;
}
function show(d) { return d ? d.toLocaleDateString(LOC, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).replace(/^(\d+) (de )?/, function (x) { return x.replace(/ /g, '\u00a0') }) : '' }      // the day stays on the line of its month
function gazette(n) { var d = show(dayOf(n)); return t('gazette ' + n, 'RPI ' + n) + (d ? t(' of ', ', de ') + d : '') }
function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1) }
function weeks(n) { return n === 1 ? t('1 week', '1 semana') : n + t(' weeks', ' semanas') }

// ---------------------------------------------------------------- the proof
function unleaf(x) {      // the layout of clearance/protocol/leaf.py; null for anything else
  if (typeof x !== 'string' || !/^([0-9a-f]{2}){10,50}$/.test(x)) return null;
  var b = un(x), at = function (i) { return b[i] * 16777216 + b[i + 1] * 65536 + b[i + 2] * 256 + b[i + 3] }, marks = [];
  if (hex(b.slice(0, 3)) !== '434c31' || b[9] > 10 || b.length !== 10 + 4 * b[9]) return null;
  for (var i = 10; i < b.length; i += 4) marks.push(p9(at(i)));
  return { p: p9(at(3)), risk: (b[7] * 256 + b[8]) / 1000, marks: marks };
}
function sealOf(x, i, n, path, hotkey, bound) {      // the seal that a row and its proof lead to
  var top = climb(sha([0].concat(un(x))), i, n, path);
  return top && hex(bound ? sha(txt('clearance/bind/v1').concat(top, txt(hotkey))) : top);
}
function known(hotkey, week) { var s = (M.seals[hotkey] || {})[week]; return s && { root: s[0], n: s[1], bound: s[2], block: s[3] } }
function blockLink(block) {
  if (M.rehearsal) return t('block ' + block + ' of our private rehearsal chain', 'bloco ' + block + ' da nossa rede de ensaio');
  return h('a', { href: 'https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai#/explorer/query/' + block }, t('block ', 'bloco ') + num(block));
}

// ---------------------------------------------------------------- the cloth of a seal: dyed when it is on chain, raw for a rehearsal
var RAW = M.rehearsal ? ' raw' : '', WEAVE = import(PT ? '../static/weave.js' : './static/weave.js').catch(function () { });
function svg(tag, attrs) { var n = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) n.setAttribute(k, attrs[k]); return n }
function weave(root, attrs) {      // plain at first; the figure follows as soon as the weaver is loaded
  var s = svg('svg', Object.assign({ viewBox: '0 0 64 64', 'aria-hidden': 'true' }, attrs));
  WEAVE.then(function (w) { if (w) s.append(svg('path', { d: w.outline(root) })) });
  return s;
}

// ---------------------------------------------------------------- names
var SMALL = 'de da do das dos e a o the and of em para com'.split(' ');
function key(s) { return (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim() }
function reason(a, b) {
  var x = key(a), y = key(b);
  if (!x || !y) return '';
  if (x === y) return t('same name', 'nome idêntico');
  if (x.replace(/ /g, '') === y.replace(/ /g, '')) return t('same name, spaced differently', 'mesmo nome, com outra divisão de palavras');
  var both = x.split(' ').filter(function (w, i, all) { return SMALL.indexOf(w) < 0 && y.split(' ').indexOf(w) >= 0 && all.indexOf(w) === i }).slice(0, 3);
  if (both.length) return t(both.length > 1 ? 'shared words: ' : 'shared word: ', both.length > 1 ? 'palavras em comum: ' : 'palavra em comum: ') + both.join(', ');
  return t('similar spelling or sound', 'grafia ou som parecido');
}
function named(marks, p) {
  var m = marks && Object.prototype.hasOwnProperty.call(marks, p) && marks[p] || {}, a = Array.isArray(m) ? m : [m.name, m.nice, m.status], s = function (x) { return typeof x === 'string' ? x : '' };
  return { name: s(a[0]), nice: Array.isArray(a[1]) ? a[1].map(String) : [], status: s(a[2]) };
}
function nameOf(m) { return m.name || t('(no name on file)', '(sem nome no arquivo)') }
function classes(m) { return m.nice.length ? t('class ', 'classe ') + m.nice.join(', ') : '' }
function gone(m) { return /extint|definitivamente arquivad|\bnulo\b|inexistente|indeferido \((sem|mantido)/i.test(m.status) }      // INPI's own words for a mark that can no longer block
var WORDS = PT ? [] : [[/^registro de marca em vigor/i, 'registration in force'], [/^registro (de marca )?extinto/i, 'registration ended'], [/definitivamente arquivad/i, 'application archived for good'],
  [/indeferid[oa] \((sem|mantid)/i, 'application refused for good'], [/recurso contra o indeferimento/i, 'application refused, an appeal is possible or pending'], [/^aguardando prazo de apresentação de oposição/i, 'application open for opposition'],
  [/manifestação sobre oposição/i, 'application opposed'], [/exame de mérito/i, 'application waiting for a decision'], [/exigência de mérito/i, 'application waiting for an answer to INPI’s question'], [/fim de sobrestamento/i, 'application suspended'], [/^registro de marca nulo/i, 'registration annulled'],
  [/recurso contra cancelamento/i, 'registration cancelled, an appeal is possible or pending'], [/concessão do registro/i, 'application approved, registration under way']];
function status(m) { var w = WORDS.filter(function (x) { return x[0].test(m.status) })[0]; return w ? w[1] : m.status }      // INPI's words, in English where we have them
function facts() { return [].slice.call(arguments).filter(Boolean).join('; ') }
function markLine(p, mine, marks, note) {
  var m = named(marks, p);
  return [h('b', null, nameOf(m)), ' ', h('span', { class: 'mono' }, p), h('small', null, facts(note, mine && reason(mine.name, m.name), classes(m), status(m)))];
}

// ---------------------------------------------------------------- one application
var out = document.getElementById('out'), tries = [].slice.call(document.querySelectorAll('[data-try]')), asked = 0;
function say() {
  out.parentNode.classList.add('asked'); out.textContent = '';
  [].slice.call(arguments).forEach(function add(c) { if (Array.isArray(c)) c.forEach(add); else if (c != null && c !== false) out.append(c) });
  var head = out.querySelector('h2'), sum = out.querySelector(head ? '.big' : 'p');      // a screen reader hears the gist, not the whole answer
  document.getElementById('heard').textContent = [head, sum].map(function (n) { return n ? n.textContent : '' }).filter(Boolean).join('. ');
}
function side(title) { return h('div', { class: 'side' }, h('h2', null, title), [].slice.call(arguments, 1)) }
function state() { return h('div', { class: 'state' }, [].slice.call(arguments)) }      // paper only: the heading left, the rest right
function fact(title) { return h('div', { class: 'fact' }, title && h('h3', null, title), [].slice.call(arguments, 1)) }
function big(text) { return h('p', { class: 'big' }, text) }
function soft() { return h('p', { class: 'soft' }, [].slice.call(arguments)) }
function p() { return h('p', null, [].slice.call(arguments)) }

function get(url, how) { return fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r[how]() }) }
function find(pid) {      // the record of an application in its part of the index: 15 bytes each, in the order of the numbers
  var part = ('0' + (pid % 256).toString(16)).slice(-2);
  return get(BASE + 'i/' + part + '.bin?v=' + M.version, 'arrayBuffer').then(function (buf) {
    var v = new DataView(buf), lo = 0, hi = buf.byteLength / 15 - 1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1, o = 15 * mid, x = v.getUint32(o, true);
      if (x < pid) lo = mid + 1; else if (x > pid) hi = mid - 1;
      else return { pid: pid, part: part, pos: v.getUint32(o + 4, true), pub: v.getUint16(o + 8, true), question: v.getUint16(o + 10, true), end: v.getUint16(o + 12, true),
        opposed: !!(v.getUint8(o + 14) & 1), closed: !!(v.getUint8(o + 14) & 2), row: !!(v.getUint8(o + 14) & 4), kind: v.getUint8(o + 14) >> 4 };
    }
    return null;
  });
}
function lookup(text) {
  var s = text.replace(/[\s.\-]/g, ''), me = ++asked;
  scrollTo(0, 0);
  tries.forEach(function (b) { if (b.dataset.try === s) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current') });
  field.setAttribute('aria-invalid', !/^\d{9}$/.test(s) || +s === 0);
  if (!/^\d{9}$/.test(s) || +s === 0) return say(state(side(t('That is not an application number', 'Esse não é um número de pedido')),
    fact('', p(t('An application number has 9 digits, for example ', 'O número do pedido tem 9 dígitos, por exemplo '), h('span', { class: 'mono' }, M.examples[0] || '930000000'), '.'))));
  history.replaceState(null, '', '#' + s);
  say(h('p', { class: 'lede' }, t('Looking…', 'Consultando…')));
  find(+s).then(function (r) {
    if (me !== asked) return;
    if (!r) return missing(s);
    if (!r.end) return waiting(s, r);
    if (!r.row) return unopened(s, r);
    return get(BASE + 'd/' + r.end + '/' + r.part + '.json', 'json').then(function (d) { if (me === asked) decided(s, r, d) });
  }).catch(function () { if (me === asked) say(state(side(t('The data did not load', 'Os dados não carregaram')), fact('', p(t('Check your connection and try again.', 'Verifique a conexão e tente de novo.'))))) });
}
function missing(s) {
  say(state(side(t('We have no row for ', 'Não temos o pedido ') + s), fact(t('The usual reasons', 'Motivos mais comuns'), h('ul', null,
    h('li', null, t('INPI had closed or decided it by ' + gazette(M.first) + ', when we started.', 'O INPI já o tinha decidido ou encerrado até a ' + gazette(M.first) + ', quando começamos.')),
    h('li', null, t('It has not been published for opposition yet.', 'Ele ainda não foi publicado para oposição.')),
    h('li', null, t('It has no words to compare (a logo alone, a shape or a position mark), or it came through the Madrid system.', 'Ele não tem palavras para comparar (marca figurativa, tridimensional ou de posição), ou veio pelo Protocolo de Madri.')),
    h('li', null, t('A digit is wrong.', 'Há um dígito errado.'))))));
}
function unopened(s, r) {
  var when = gazette(r.end), head = side(t('Application ', 'Pedido ') + s);
  if (r.closed) return say(state(head, fact('', big(t('Closed without a decision on the mark', 'Encerrado sem decisão sobre a marca')),
    p(t('It was closed in ' + when + ' without a decision on the mark itself, so we do not grade it.', 'Foi encerrado na ' + when + ', sem decisão sobre a marca em si, e por isso não entra na nossa conferência.')))));
  say(state(head, fact(t('What INPI decided', 'O que o INPI decidiu'), big(cap(KINDS[r.kind][L])), soft(t('In ', 'Na ') + when + '.')),
    fact(t('Our row for it is not open', 'Nossa linha para ele não está aberta'), p(r.opposed ? t('Somebody opposed this application. We do not grade those, because the opposition itself can name the mark that blocks it.', 'Houve oposição a este pedido. Não conferimos esses casos, porque a própria oposição pode indicar a marca que impede o registro.') :
      r.end > M.scored ? t('It opens when the scores of this gazette are out, on the Saturday after it.', 'Ela abre quando sair o resultado desta RPI, no sábado seguinte.') :
      r.kind >= 4 ? t('We grade approvals, and refusals and suspensions over an earlier mark. This one is neither.', 'Conferimos deferimentos, e indeferimentos ou sobrestamentos por marca anterior. Este caso não é nenhum deles.') :
      t('No row of ours was opened for it, so we cannot show what we had said.', 'Nenhuma linha nossa foi aberta para ele, e por isso não mostramos o que tínhamos dito.')))));
}

function decided(s, r, d) {
  var x = d.r[s], hk = M.issues[r.end], seal = known(hk, x[1]), path = [], raw = atob(x[3]), lf = unleaf(x[2]);
  for (var i = 0; i < raw.length; i += 32) path.push(hex(raw.slice(i, i + 32).split('').map(function (c) { return c.charCodeAt(0) })));
  var ok = !!lf && !!seal && lf.p === s && sealOf(x[2], x[0], seal.n, path, hk, seal.bound) === seal.root;
  if (!ok) return say(state(side(t('Application ', 'Pedido ') + s), fact('', big(t('This row does not match its seal', 'Esta linha não confere com o lacre')), p(t('So we show nothing from it. Please tell us.', 'Por isso não mostramos nada dela. Por favor, avise-nos.')))));
  var me = named(d.m, s), cited = x[4], hits = cited.filter(function (c) { return lf.marks.indexOf(c) >= 0 }), blocked = r.kind === 2 || r.kind === 3;
  var receipt = { format: 'clearance-list/1', network: M.rehearsal ? null : 'test', netuid: M.rehearsal ? null : 756, hotkey: hk, week: x[1], n: seal.n, root: seal.root, bound: seal.bound,
    block: seal.block, sealed_at: null, rows: [{ p: s, i: x[0], leaf: x[2], path: path, decided: { issue: r.end, kind: Object.keys(KIND)[r.kind - 1], cited: cited } }], not_in_table: [], marks: {} };
  [s].concat(lf.marks, cited).forEach(function (q) { var m = named(d.m, q); receipt.marks[q] = m });
  say(h('div', { class: 'head' }, h('h2', null, nameOf(me)), h('p', { class: 'who' }, t('Application ', 'Pedido '), h('span', { class: 'mono' }, s), classes(me) ? ', ' + classes(me) : '')),
    h('div', { class: 'deal' },
      h('div', { class: 'fall' }, h('div', { class: 'cloth' + RAW },      // before the decision it is cloth
        h('div', { class: 'weft' }, weave(seal.root, { preserveAspectRatio: 'xMidYMid slice' }), h('h3', null, t('What we had sealed', 'O que tínhamos lacrado')), h('p', null, pct(lf.risk, 1))),
        h('div', { class: 'hem' }, p(lf.marks.length ? t('risk of a conflict with an earlier mark. The average is ' + pct(M.average) + '.', 'de risco de conflito com marca anterior. A média é ' + pct(M.average) + '.') :
          t('This is the default. We had made no forecast of its own for this application.', 'Este é o valor padrão. Não tínhamos feito uma estimativa própria para este pedido.')),
          p(t('Sealed after ' + gazette(x[1]) + ', in ', 'Lacrado após a ' + gazette(x[1]) + ', no '), blockLink(seal.block), '.'),
          M.rehearsal && p(t('This was a rehearsal, so the cloth is not dyed.', 'Como foi um ensaio, o tecido não foi tingido.'))))),
      h('div', { class: 'paper' }, h('h3', null, t('What INPI decided', 'O que o INPI decidiu')), big(cap(KINDS[r.kind][L])),      // after it, paper
        blocked && p(!lf.marks.length ? t('We had listed no marks for it.', 'Não tínhamos listado nenhuma marca para ele.') : !hits.length ? t('The cited mark was not on our list.', 'A marca citada não estava na nossa lista.') :
          t('The cited mark was number ' + (lf.marks.indexOf(hits[0]) + 1) + ' on our list.', 'A marca citada estava em ' + (lf.marks.indexOf(hits[0]) + 1) + 'º lugar na nossa lista.')),
        soft(t('In ', 'Na ') + gazette(r.end) + '.', r.opposed || r.kind > 3 ? t(' This row is open, but it does not count in the score', ' Esta linha está aberta, mas não conta na conferência') + (r.opposed ? t(', because the application was opposed.', ', porque houve oposição ao pedido.') : '.') : null),
        blocked && cited.length ? h('div', { class: 'marks' }, h('h3', null, t('Cited by the examiner', 'Citadas pelo examinador')), h('ul', { class: 'marks' }, cited.map(function (c) {
          var i = lf.marks.indexOf(c); return h('li', null, markLine(c, me, d.m, i >= 0 ? t('number ' + (i + 1) + ' on our list', i + 1 + 'º lugar na nossa lista') : lf.marks.length ? t('not on our list', 'fora da nossa lista') : '')) }))) : null),
      lf.marks.length ? h('details', { class: 'ours' + RAW, open: blocked ? '' : null }, h('summary', null, t('The ' + lf.marks.length + ' marks we had listed, most likely first', 'As ' + lf.marks.length + ' marcas que tínhamos listado, da mais provável para a menos')),
        h('ol', { class: 'marks' }, lf.marks.map(function (c) { var hit = cited.indexOf(c) >= 0; return h('li', { class: hit ? 'hit' : null }, markLine(c, me, d.m, hit ? t('cited by the examiner', 'citada pelo examinador') : '')) }))) : null,
      h('div', { class: 'proof' }, h('h3', null, t('Your browser checked it: this row was in the sealed table', 'Seu navegador conferiu: esta linha estava na tabela lacrada')), h('div', null,
        p(t('Row ' + num(x[0] + 1) + ' of ' + num(seal.n) + '. The ' + path.length + ' hashes of its proof lead to the seal ', 'Linha ' + num(x[0] + 1) + ' de ' + num(seal.n) + '. Os ' + path.length + ' códigos da prova levam ao lacre '), h('span', { class: 'mono' }, seal.root), '.',
          t(' The pattern on the cloth is that seal.', ' O desenho do tecido é feito com esse lacre.')),
        save(t('Save the proof', 'Salvar a prova'), 'clearance-' + s + '.json', JSON.stringify(receipt), 'application/json')))));
}

function pace(age, T) {      // the time it has waited, against that of the decided ones; the sentence under it says the same
  var end = 1.02 * Math.max(age, T[1]), at = function (x) { return (100 * x / end).toFixed(2) + '%' }, back = function (x) { return 'right:' + at(end - x) };
  return h('div', { class: 'pace', 'aria-hidden': 'true' }, h('i', { style: 'width:' + at(age) }), h('u', { style: 'left:' + at(T[0]) + ';width:' + at(T[1] - T[0]) }),
    h('b', { style: age > end / 2 ? back(age) : 'left:' + at(age) }, t('now', 'agora')), h('span', { style: back(T[1]) }, t('8 in 10 decisions came here', '8 em cada 10 decisões saíram aqui')));
}
function waiting(s, r) {
  var age = M.last - r.pub, g = r.opposed ? 'opposed' : 'plain', T = M.timing[g], A = M.question, q = r.question ? Math.min(M.last - r.question, A.archived.length - 1) : null, body = [];
  if (r.question) {
    var due = dayOf(r.question), open; due.setUTCDate(due.getUTCDate() + 60); open = due >= dayOf(M.last);
    var share = A.archived[q];
    body.push(fact('', big(open ? t('INPI has asked a question, and the deadline is still open', 'Há uma exigência com prazo em aberto') : t('INPI asked a question about it', 'O INPI fez uma exigência')),
      p(t('The question came out in ' + gazette(r.question) + '. The answer is due within 60 days, so around ' + show(due) + '. Check the exact date at INPI. We cannot see whether it was answered.',
        'A exigência saiu na ' + gazette(r.question) + '. O prazo para responder é de 60 dias, ou seja, por volta de ' + show(due) + '. Confira a data exata no INPI. Não temos como ver se ela já foi respondida.')),
      p(q ? t('Of the applications that were still waiting ' + weeks(q) + ' after such a question, ' + pct(share) + ' were archived instead of decided.', 'Dos pedidos que ainda aguardavam ' + weeks(q) + ' depois de uma exigência, ' + pct(share) + ' foram arquivados em vez de decididos.') :
        t('Of the applications that got such a question, ' + pct(share) + ' were archived instead of decided.', 'Dos pedidos que receberam uma exigência, ' + pct(share) + ' foram arquivados em vez de decididos.'))));
  }
  var from = r.pub + T[0], to = r.pub + T[1], basis = t('Of the applications ' + (r.opposed ? 'with' : 'without') + ' an opposition that were decided in the last ' + M.timing.issues + ' gazettes, the middle 80% had waited ' + T[0] + ' to ' + T[1] + ' weeks since publication. This one has waited ' + weeks(age) + '.',
    'Entre os pedidos ' + (r.opposed ? 'com' : 'sem') + ' oposição decididos nas últimas ' + M.timing.issues + ' RPIs, os 80% centrais esperaram de ' + T[0] + ' a ' + T[1] + ' semanas desde a publicação. Este já esperou ' + weeks(age) + '.');
  if (!r.question) body.push(fact('', big(from > M.last ? t('A decision is likely between ' + show(dayOf(from)) + ' and ' + show(dayOf(to)), 'A decisão deve sair entre ' + show(dayOf(from)) + ' e ' + show(dayOf(to))) :
    to > M.last ? t('A decision can come any week now', 'A decisão pode sair a qualquer semana') : t('It has waited longer than most', 'Este pedido já esperou mais que a maioria')),
    pace(age, T), p(basis), soft(t('INPI’s pace can change.', 'O ritmo do INPI pode mudar.'))));
  else if (M.last - r.question < A.weeks[1]) body.push(fact(t('When the decision may come', 'Quando a decisão pode sair'), p(t('Applications with such a question that were decided got their decision ' + A.weeks[0] + ' to ' + A.weeks[1] + ' weeks after it (the middle 80%). Here that means between ' + show(dayOf(r.question + A.weeks[0])) + ' and ' + show(dayOf(r.question + A.weeks[1])) + '.', 'Os pedidos com exigência que foram decididos tiveram a decisão de ' + A.weeks[0] + ' a ' + A.weeks[1] + ' semanas depois dela (os 80% centrais). Neste caso, entre ' + show(dayOf(r.question + A.weeks[0])) + ' e ' + show(dayOf(r.question + A.weeks[1])) + '.'))));
  else body.push(fact(t('It has waited longer than most', 'Este pedido já esperou mais que a maioria'), p(t('Of the applications with such a question that were decided, 9 in 10 got their decision within ' + A.weeks[1] + ' weeks of it. For this one it is already ' + (M.last - r.question) + '.', 'Dos pedidos com exigência que foram decididos, 9 em cada 10 tiveram a decisão em até ' + A.weeks[1] + ' semanas depois dela. Para este, já são ' + (M.last - r.question) + '.'))));
  if (r.opposed) body.push(fact(t('Somebody has opposed it', 'Há oposição a este pedido'), p(t('We make no forecast of our own for opposed applications.', 'Não fazemos estimativa própria para pedidos com oposição.'))));
  say(state(side(t('Application ' + s + ' is still waiting', 'O pedido ' + s + ' ainda aguarda decisão'),
    h('p', { class: 'who' }, t('Published for opposition in ' + gazette(r.pub) + '. Status up to ' + gazette(M.last) + '.', 'Publicado para oposição na ' + gazette(r.pub) + '. Situação até a ' + gazette(M.last) + '.'))), body,
    r.pos !== 4294967295 && fact(t('Our row for it is sealed, and it stays closed for now', 'Nossa linha para ele está lacrada e continua fechada'),
      p(t('It is row ' + num(r.pos + 1) + ' of ' + num(M.table.n) + ' in the table sealed in ', 'É a linha ' + num(r.pos + 1) + ' de ' + num(M.table.n) + ' na tabela lacrada no '), blockLink(M.table.block), '.'),
      p(t('We do not show the risk of a waiting application here. A public list of weak applications would help the fraudsters who write to applicants. A firm can get such a list only for its own applications, after we confirm who is asking.',
        'Não mostramos aqui o risco de um pedido em andamento. Uma lista pública de pedidos frágeis ajudaria os golpistas que escrevem a titulares. Um escritório só pode receber a lista dos seus próprios pedidos, depois de confirmarmos quem está pedindo.')))));
}

// ---------------------------------------------------------------- a list from us
function save(label, name, text, type) {
  return h('button', { type: 'button', class: 'go', on: function () {
    var a = h('a', { href: URL.createObjectURL(new Blob([text], { type: type })), download: name });
    document.body.append(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href) }, 5000);
  } }, label);
}
function cell(x) { x = String(x == null ? '' : x); return '"' + (/^[=+\-@\t\r]/.test(x) ? "'" + x : x).replace(/"/g, '""') + '"' }      // a spreadsheet must not run a mark's name
function openList(d) {
  var bad = function (why) { say(state(side(t('This file cannot be used', 'Este arquivo não pode ser usado')), fact('', p(why)))) };
  var hash = /^[0-9a-f]{64}$/, whole = Number.isInteger;
  if (!d || d.format !== 'clearance-list/1' || typeof d.hotkey !== 'string' || !/^[1-9A-HJ-NP-Za-km-z]{40,60}$/.test(d.hotkey) || !whole(d.week) || !whole(d.n) || !hash.test(d.root) || typeof d.bound !== 'boolean' || !Array.isArray(d.rows))
    return bad(t('It is not a list from Clearance.', 'Não é uma lista da Clearance.'));
  var rows = [], wrong = 0, seen = {};
  d.rows.forEach(function (r) {
    var lf = r && unleaf(r.leaf), fine = !!lf && lf.p === r.p && !seen[r.p] && whole(r.i) && r.i >= 0 && r.i < d.n && Array.isArray(r.path) && r.path.length < 40 && r.path.every(function (x) { return hash.test(x) });
    if (!fine || sealOf(r.leaf, r.i, d.n, r.path, d.hotkey, d.bound) !== d.root) return wrong++;
    seen[r.p] = 1; rows.push({ p: r.p, risk: lf.risk, marks: lf.marks, own: Array.isArray(r.own) ? r.own : [], decided: r.decided && KIND[r.decided.kind] && whole(r.decided.issue) && Array.isArray(r.decided.cited) ? r.decided : null });
  });
  if (!d.rows.length) return bad(t('It holds no application.', 'Ele não tem nenhum pedido.'));
  if (wrong) return bad(t(wrong + ' of its ' + d.rows.length + (wrong === 1 ? ' rows does' : ' rows do') + ' not match the seal. The file was changed or damaged, so we show nothing from it.', wrong + ' das ' + d.rows.length + (wrong === 1 ? ' linhas não confere' : ' linhas não conferem') + ' com o lacre. O arquivo foi alterado ou está danificado, e por isso não mostramos nada dele.'));
  var k = known(d.hotkey, d.week), same = !!k && k.root === d.root && k.n === d.n && k.bound === d.bound, own = rows.filter(function (r) { return r.marks.length }), rest = rows.length - own.length;
  if (!same && !d.bound) return bad(t('Its seal is not one that this page knows.', 'O lacre dele não é um dos que esta página conhece.'));
  own.sort(function (a, b) { return b.risk - a.risk || (a.p < b.p ? -1 : 1) });
  var some = own.some(function (r) { return r.decided }), kind = function (r) { return r.decided ? KINDS[KIND[r.decided.kind]][L] : '' };
  var csv = [[t('risk', 'risco'), t('application', 'pedido'), t('mark', 'marca'), t('class', 'classe'), t('decision', 'decisão'), t('earlier marks', 'marcas anteriores')]].concat(own.map(function (r) {
    var m = named(d.marks, r.p); return [pct(r.risk, 1), r.p, m.name, m.nice.join(' '), kind(r), r.marks.map(function (c) { return c + ' ' + named(d.marks, c).name }).join(' | ')] })).map(function (r) { return r.map(cell).join(';') }).join('\r\n');
  function line(r) {
    var top = r.marks.filter(function (c) { return !gone(named(d.marks, c)) }).slice(0, 3), more = r.marks.filter(function (c) { return top.indexOf(c) < 0 });
    var me = named(d.marks, r.p), li = function (c) { var hit = r.decided && r.decided.cited.indexOf(c) >= 0; return h('li', null, markLine(c, me, d.marks, facts(hit && t('cited by the examiner', 'citada pelo examinador'), r.own.indexOf(c) >= 0 && t('same owner', 'mesmo titular')))) };
    return h('tr', null, h('td', { class: 'n' }, h('b', null, pct(r.risk))), h('td', null, h('b', null, nameOf(me)), h('small', null, r.p + (classes(me) ? ', ' + classes(me) : ''))),
      some ? h('td', null, r.decided ? [KINDS[KIND[r.decided.kind]][L], h('small', null, gazette(r.decided.issue))] : t('waiting', 'aguarda')) : null,
      h('td', null, top.length ? h('ol', { class: 'marks' }, top.map(li)) : h('small', null, t('None of the marks on our list is still in force.', 'Nenhuma marca da nossa lista continua em vigor.')),
        more.length ? h('details', null, h('summary', null, t('more', 'mais')), h('ol', { class: 'marks' }, more.map(li))) : null));
  }
  say(state(side(t(num(rows.length) + (rows.length === 1 ? ' application, forecast made after ' : ' applications, forecasts made after '), num(rows.length) + (rows.length === 1 ? ' pedido, estimativa feita após a ' : ' pedidos, estimativas feitas após a ')) + gazette(d.week), same && weave(d.root, { class: 'swatch cloth' + RAW })),
    fact(same ? t('Every row matches the seal', 'Todas as linhas conferem com o lacre') : t('Every row matches the seal in the file, but this page does not know that seal', 'Todas as linhas conferem com o lacre do arquivo, mas esta página não conhece esse lacre'),
      same ? p(t('These forecasts were in the table sealed in ', 'Estas estimativas estavam na tabela lacrada no '), blockLink(k.block), t('. Nobody has changed them since.', '. Ninguém as alterou desde então.')) :
        p(t('Ask the chain: ', 'Consulte a rede: '), h('span', { class: 'mono' }, 'python -m clearance.deliver check ' + t('list', 'lista') + '.json --network test --netuid 756')),
      soft(t('The file stayed on your computer.', 'O arquivo não saiu do seu computador.'))),
    fact(t('How to read the risk', 'Como ler o risco'), p(t('The risk is the chance of a refusal or a suspension over an earlier mark. The average is ' + pct(M.average) + '. It is a statistic and does not replace a lawyer’s reading.', 'O risco é a chance de indeferimento ou sobrestamento por marca anterior. A média é ' + pct(M.average) + '. É estatística e não substitui a análise de um profissional.')),
      h('div', { class: 'acts noprint' }, h('button', { type: 'button', class: 'btn', on: function () { print() } }, h('span', null, t('Print or save as PDF', 'Imprimir ou salvar em PDF'))),
        save(t('Save as a spreadsheet (CSV)', 'Salvar em planilha (CSV)'), 'clearance-' + d.week + '.csv', '\ufeff' + csv, 'text/csv')))),
    own.length ? h('div', { class: 'wrap list' }, h('table', null, h('thead', null, h('tr', null, [t('Risk', 'Risco'), t('Application', 'Pedido')].concat(some ? [t('Decision', 'Decisão')] : [], [t('Earlier marks most likely to be cited', 'Marcas anteriores com mais chance de citação')]).map(function (x) { return h('th', { scope: 'col' }, x) }))),
      h('tbody', null, own.map(line)))) : null,
    rest ? p(t((rest === 1 ? 'One more application has' : num(rest) + ' more applications have') + ' no forecast of their own yet: too far from a decision, or opposed.', (rest === 1 ? 'Mais um pedido ainda não tem' : 'Mais ' + num(rest) + ' pedidos ainda não têm') + ' estimativa própria: estão longe do exame ou têm oposição.')) : null,
    Array.isArray(d.not_in_table) && d.not_in_table.length ? p(t('Not in our table: ', 'Fora da nossa tabela: '), h('span', { class: 'mono' }, d.not_in_table.slice(0, 200).map(String).join(', ')), '.') : null);
}
function read(file) {
  asked++;
  if (!file) return;
  say(p(t('Checking every row…', 'Conferindo cada linha…')));
  file.text().then(function (s) { var d = null; try { d = JSON.parse(s) } catch (e) { } openList(d); out.scrollIntoView() }).catch(function () { openList(null) });
}

// ---------------------------------------------------------------- the form
var field = document.getElementById('number');
document.getElementById('ask').addEventListener('submit', function (x) { x.preventDefault(); if (matchMedia('(pointer:coarse)').matches) field.blur(); lookup(field.value) });      // the keyboard would hide the answer
field.addEventListener('input', function () { field.removeAttribute('aria-invalid'); var c = field.value.replace(/[\s.\-]/g, ''); if (c !== field.value) field.value = c });      // 939.979.837 fills the nine places too
document.getElementById('file').addEventListener('change', function () { read(this.files[0]); this.value = '' });
tries.forEach(function (b) { b.addEventListener('click', function () { field.value = b.dataset.try; lookup(b.dataset.try) }) });
function fromHash() { var s = location.hash.slice(1); if (/^\d{9}$/.test(s)) { field.value = s; lookup(s) } }
addEventListener('hashchange', fromHash);
document.getElementById('app').hidden = false; fromHash();

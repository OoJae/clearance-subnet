"""The public results page (Portuguese and English) and the attack ledger, from a validator's archive.

    python -I -m clearance.report --bundle BUNDLE_DIR --miners miners.json --out SITE_DIR
                                  [--data FULL_ARCHIVE] [--verify-url URL] [--netuid N]

BUNDLE_DIR is written by clearance.bundle --archive. miners.json says who is who:
    {"<hotkey ss58>": {"name": "R1", "kind": "r1"}}     kinds: owner, r1, copy, late, none, idle, miner
A name may differ by language: {"name": {"pt": "Copiador", "en": "Copier"}, "kind": "copy"}.
Every number is recomputed from the archive, the gazette labels and the head's published reveals; nothing is
typed in by hand. The ten riskiest forecasts are always shown, right or wrong. --data adds the marks' names to
them. A rehearsal (shifted deadlines) labels itself as one.

The head's forecasts come from the bundle's copy, or from its mirror if that still serves the very file that was
scored. Otherwise the page leaves them out and says so: a head could choose what we show by thinning its file.

A miner's error is its average from its first on-time week on. Archives without that number show the average over
every decision, which counts the weeks before a miner joined as the worst case.
"""
from __future__ import annotations

import argparse
import html
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .archive import deadline_ts
from .protocol.horizon import beacon_time_for_issue
from .rpi.queue import QueueIndex, load_items, scored_items
from .validator.run import read_miner
from .validator.scoring import miner_result, score_issue
from .verify import archived_miner, changed, kept_copy, load_archive, missed, rehearsal_shift

BANDS = [(0, 100), (100, 200), (200, 300), (300, 400), (400, 1001)]
ATTACKS = ("copy", "late", "none")
T = {
    "pt": {
        "lang": "pt-BR", "other": ("en.html", "English"), "title": "Clearance: previsões seladas de decisões de marcas",
        "lede": "Toda semana, modelos concorrentes preveem quais pedidos de marca o INPI vai recusar por conflito com marca anterior. As previsões são seladas antes das decisões. Depois, a própria Revista da Propriedade Industrial (RPI) dá a nota.",
        "rehearsal": "Ensaio. Estes números vêm de uma rede de teste privada, com prazos deslocados e decisões já publicadas. Eles mostram como a página funciona, não um resultado ao vivo.",
        "head": "RPI {n}, de {d}: {items} decisões conferidas",
        "sub": "O melhor modelo errou {gain} menos que a comparação por nome idêntico. {conf} desses pedidos foram recusados ou suspensos por marca anterior.",
        "sub0": "{conf} desses pedidos foram recusados ou suspensos por marca anterior.",
        "cal": "O risco previsto se confirma?", "cal_p": "Pedidos agrupados pelo risco que o melhor modelo selou para cada um. Se o modelo é honesto, as duas porcentagens ficam próximas.",
        "cal_h": ["Risco selado", "Pedidos", "Previsão média", "Recusados ou suspensos"], "to": "{a} a {b}%", "over": "{a}% ou mais",
        "gone": "O arquivo com as previsões do líder não está mais disponível como foi avaliado. Por isso esta página não mostra essas previsões.",
        "top": "Os dez pedidos de maior risco", "top_p": "Sempre os dez maiores riscos da semana, acertando ou errando.",
        "top_h": ["Pedido", "Risco selado", "Decisão", "Marca citada estava na lista?"],
        "dec": {"xix": "Indeferido por marca anterior", "sob": "Sobrestado por marca anterior", "other": "Sem conflito apontado"},
        "rank": "Sim, em {r}º lugar", "norank": "Não", "na": "Não se aplica", "class": "classe",
        "min": "Quem participou", "min_p": "Erro médio por decisão: quanto menor, melhor. Previsão inválida recebe o pior erro possível.",
        "min_h": ["Participante", "Erro médio", "Situação", "Peso"], "since": "{n} decisões, desde a semana {w}",
        "since_p": "As semanas antes do primeiro selo no prazo não contam. Quem perde uma semana recomeça no selo seguinte, exceto o líder.",
        "att": "Tentativas de fraude", "att_p": "Estes participantes são nossos. Eles atacam de propósito, para mostrar em público o que as regras barram.",
        "att_h": ["Ataque", "O que barrou", "Peso recebido"],
        "kind": {"owner": "Referência do dono: nome idêntico na mesma classe. Não recebe peso de mineração.", "r1": "Modelo de referência: busca por semelhança e classificação treinada.",
                 "copy": "Copia o selo do líder minutos depois de ele aparecer.", "late": "Espera a RPI e só então sela a resposta perfeita.",
                 "none": "Diz sempre “sem conflito”.", "idle": "Registrado, mas não selou nada.", "miner": "Participante independente."},
        "gate": {"ok": "Previsões válidas", "G1_late": "Selado depois do prazo", "G2_queue": "Lista de pedidos errada", "G3_proof": "A prova não confere para esta chave",
                 "G3_copy": "Selo repetido de outro participante", "G3_unbound": "Selo sem vínculo com a chave", "G4_leaf": "Previsão malformada", "missing_reveal": "Não revelou a previsão",
                 "no_commitment": "Nada selado", "no_week": "Fora do prazo do sorteio"},
        "beaten": "Válido, mas não supera o líder", "head_tag": "líder", "won": "Este ataque recebeu peso nesta semana",
        "when": "Linha do tempo", "when_h": ["Etapa", "Quando (UTC)"], "seal": "Previsões da semana {w} seladas pelo líder, no bloco {b}", "dl": "Prazo final para selar a semana {w}",
        "pub": "RPI {n} publicada com as decisões", "beacon": "Sorteio público (drand, rodada {r}) escolhe a semana avaliada", "score": "Fim do prazo para revelar; cálculo das notas",
        "shifted": "prazo deslocado no ensaio", "hist": "Semana a semana", "hist_h": ["RPI", "Decisões", "Melhor modelo", "Nome idêntico"],
        "check": "Confira você mesmo", "check_p": "O comando abaixo baixa os arquivos públicos, refaz todas as notas e os pesos e compara com os resultados que o validador publicou.",
        "foot": "Feito somente com dados públicos do INPI, sem vínculo com o INPI. As previsões são estatísticas e não substituem a análise de um profissional.",
        "num": lambda x, k=0: f"{x:,.{k}f}".replace(",", "\0").replace(".", ",").replace("\0", "."), "date": lambda d: d.strftime("%d/%m/%Y"),
    },
    "en": {
        "lang": "en", "other": ("index.html", "Português"), "title": "Clearance: sealed forecasts of trademark decisions",
        "lede": "Every week, competing models forecast which trademark applications Brazil's INPI will refuse for conflict with an earlier mark. The forecasts are sealed before the decisions. The official gazette (RPI) then grades them.",
        "rehearsal": "Rehearsal. These numbers come from a private test chain, with shifted deadlines and decisions that were already published. They show how the page works, not a live result.",
        "head": "RPI {n}, {d}: {items} decisions checked",
        "sub": "The best model made {gain} less error than exact name matching. {conf} of these applications were refused or suspended over an earlier mark.",
        "sub0": "{conf} of these applications were refused or suspended over an earlier mark.",
        "cal": "Does the forecast risk come true?", "cal_p": "Applications grouped by the risk the best model sealed for each. If the model is honest, the two percentages stay close.",
        "cal_h": ["Sealed risk", "Applications", "Average forecast", "Refused or suspended"], "to": "{a} to {b}%", "over": "{a}% or more",
        "gone": "The file with the leader's forecasts is no longer available as it was scored, so this page does not show those forecasts.",
        "top": "The ten riskiest applications", "top_p": "Always the ten highest risks of the week, right or wrong.",
        "top_h": ["Application", "Sealed risk", "Decision", "Was the cited mark on the list?"],
        "dec": {"xix": "Refused over an earlier mark", "sob": "Suspended over an earlier mark", "other": "No conflict found"},
        "rank": "Yes, ranked {r}", "norank": "No", "na": "Does not apply", "class": "class",
        "min": "Who took part", "min_p": "Average error per decision: lower is better. An invalid forecast gets the worst possible error.",
        "min_h": ["Miner", "Average error", "Status", "Weight"], "since": "{n} decisions, since week {w}",
        "since_p": "Weeks before a miner's first on-time seal do not count. A miner that misses a week starts again at its next seal, except the leader.",
        "att": "Attacks", "att_p": "These miners are ours. They attack on purpose, to show in public what the rules stop.",
        "att_h": ["Attack", "What stopped it", "Weight received"],
        "kind": {"owner": "The owner's baseline: exact name in the same class. It gets no miner weight.", "r1": "Reference model: similarity search and a trained ranker.",
                 "copy": "Copies the leader's seal minutes after it appears.", "late": "Waits for the gazette, then seals the perfect answer.",
                 "none": "Always says “no conflict”.", "idle": "Registered, but sealed nothing.", "miner": "Independent miner."},
        "gate": {"ok": "Valid forecasts", "G1_late": "Sealed after the deadline", "G2_queue": "Wrong list of applications", "G3_proof": "The proof does not match this key",
                 "G3_copy": "Seal repeated from another miner", "G3_unbound": "Seal not bound to a key", "G4_leaf": "Malformed forecast", "missing_reveal": "Forecast not revealed",
                 "no_commitment": "Nothing sealed", "no_week": "No table could cover it"},
        "beaten": "Valid, but does not beat the leader", "head_tag": "leader", "won": "This attack received weight this week",
        "when": "Timeline", "when_h": ["Step", "When (UTC)"], "seal": "Week {w} forecasts sealed by the leader, in block {b}", "dl": "Deadline for sealing week {w}",
        "pub": "RPI {n} published with the decisions", "beacon": "Public draw (drand, round {r}) picks the week that is scored", "score": "Reveals due; scores computed",
        "shifted": "deadline shifted in the rehearsal", "hist": "Week by week", "hist_h": ["RPI", "Decisions", "Best model", "Exact name"],
        "check": "Check it yourself", "check_p": "This command downloads the public files, recomputes every score and weight, and compares them with the results that the validator published.",
        "foot": "Built only from INPI's public data, with no link to INPI. Forecasts are statistical and do not replace professional advice.",
        "num": lambda x, k=0: f"{x:,.{k}f}", "date": lambda d: d.strftime("%-d %B %Y"),
    },
}
CSS = """
:root{color-scheme:light dark;--bg:#fff;--ink:#191919;--soft:#666;--line:#dcdcdc;--bar:#257de0;--note:#fff4d6;--code:#f4f4f2}
@media(prefers-color-scheme:dark){:root{--bg:#191919;--ink:#efefef;--soft:#9c9c9c;--line:#3a3a3a;--bar:#338ced;--note:#3a3117;--code:#242424}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:880px;margin:0 auto;padding:32px 20px 64px}h1{font-size:30px;line-height:1.2;margin:0 0 12px;text-wrap:balance}
h2{font-size:21px;margin:48px 0 6px}p{max-width:66ch;margin:0 0 12px}.soft,small{color:var(--soft)}small{display:block;font-size:14px;line-height:1.4}
.top{display:flex;justify-content:space-between;gap:16px;font-size:15px;margin-bottom:28px}a{color:inherit}
.note{background:var(--note);padding:12px 16px;border-radius:6px;margin:20px 0;max-width:none}.big{font-size:23px;font-weight:600;line-height:1.3;margin:28px 0 6px;text-wrap:balance}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;margin-top:10px}th{text-align:left;font-size:14px;font-weight:600;color:var(--soft);border-bottom:1px solid var(--ink);padding:6px 14px 6px 0;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:10px 14px 10px 0;vertical-align:top}.n{font-variant-numeric:tabular-nums;white-space:nowrap}
.b{display:flex;align-items:center;gap:8px;min-width:170px}.b i{display:block;height:14px;background:var(--bar);border-radius:0 4px 4px 0;min-width:2px}
code{display:block;background:var(--code);padding:12px 14px;border-radius:6px;font-size:14px;overflow-x:auto;white-space:pre}
@media(max-width:560px){body{font-size:16px}h1{font-size:25px}.b{min-width:120px}}
"""


class Num(str):
    """A table cell holding only a number or a time: aligned digits, never wrapped."""


def when(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def facts(rec: dict, dates, items: pd.DataFrame, qi: QueueIndex, miners: dict, copies: dict[str, str], names: dict[str, str],
          url: str | None = None) -> dict:
    """Everything one issue's page says, language-free. `url` is the bundle's address, for the reveals kept in it."""
    n, head, of = int(rec["issue"]), rec["head"], rec["miners"].get(rec["head"], {})
    s = scored_items(items, n)
    base = next((hk for hk in rec["miners"] if miners.get(hk, {}).get("kind") == "owner"), None)
    # The head and the baseline are compared on the same decisions. When the head joined late, that takes both files.
    first = of.get("first_week") if of.get("items_since_first_week") != of.get("items") else None
    read = {head, base} if first is not None else {head}
    leaves = {}

    def fetch(m, wanted: set) -> dict:
        if m.hotkey not in read:
            return {}
        if records := kept_copy(url, m.hotkey, n, wanted)[1] if url else {}:
            return records
        shift = rehearsal_shift(rec)
        records, now = read_miner(m, n, wanted, missed(rec, m.hotkey), public=not shift, copies=copies if shift else None, attempts=2)
        return {} if changed(rec, m.hotkey, now) else records
    res = score_issue(n, s, qi, rec["randomness"], [archived_miner(rec, hk) for hk in rec["commitments"]], genesis=int(rec["genesis_week"]),
                      fetch=fetch, leaves=leaves)

    def error(hk: str | None) -> float | None:
        if hk is None or first is None:
            return rec["miners"].get(hk, {}).get("mean_error")
        r = miner_result(res, hk, first)          # only if its file is still the one that was scored
        return r["mean_error_since_first_week"] if r["mean_error"] == rec["miners"][hk]["mean_error"] else None
    rows = []
    for r in s.itertuples():
        lf = leaves.get((head, int(r.pid)))
        if lf is None:
            continue
        ranks = [i + 1 for i, e in enumerate(lf.earlier) if e in r.cited]
        rows.append({"pid": int(r.pid), "p": lf.p_conflict, "y": int(r.y), "kind": r.label_kind if r.y else "other",
                     "rank": ranks[0] if ranks else None, "nice": r.nice1, "name": names.get(r.p)})
    d = pd.DataFrame(rows, columns=["pid", "p", "y", "kind", "rank", "nice", "name"])
    bands = []
    for a, b in BANDS:
        g = d[(d.p >= a) & (d.p < b)]
        if len(g):
            bands.append({"a": a // 10, "b": b // 10, "n": len(g), "p": g.p.mean() / 1000, "y": g.y.mean()})
    weight = {hk: 0.0 for hk in rec["miners"]}
    uid = {int(u): hk for hk, u in rec["uid_of"].items()}
    for u, w in zip(rec["uids"], rec["weights"]):
        if uid.get(int(u)) in weight:
            weight[uid[int(u)]] = w / max(1, sum(rec["weights"]))
    ms = []
    for hk, m in rec["miners"].items():
        who, joined = miners.get(hk, {}), m.get("mean_error_since_first_week") is not None
        gates = Counter({k: v for k, v in m["gates_since_first_week" if joined else "gates"].items() if k != "no_week"})
        ms.append({"hotkey": hk, "name": who.get("name", hk[:8]), "kind": who.get("kind", "miner"),
                   "error": m["mean_error_since_first_week" if joined else "mean_error"],
                   "since": (m["items_since_first_week"], m["first_week"]) if joined and m["items_since_first_week"] != m["items"] else None,
                   "gate": gates.most_common(1)[0][0] if gates else "no_week", "weight": weight[hk], "head": hk == head})
    ms.sort(key=lambda m: (m["error"] is None, m["error"], m["hotkey"]))
    m = archived_miner(rec, head)
    w = max((w for w in m.commitments if m.on_time.get(w)), default=None)
    block = m.commitments[w].block if w is not None else None
    return {"n": n, "date": datetime.strptime(dates[n], "%Y-%m-%d"), "items": sum(x.gate_fail.get(head) != "no_week" for x in res),
            "conflicts": float(s.y.mean()), "bands": bands, "gone": not bands and (of.get("gates") or {}).get("ok", 0) > 0, "top": d.sort_values(["p", "pid"], ascending=[False, True]).head(10).to_dict("records"),
            "miners": ms, "head_error": error(head), "base_error": error(base), "rehearsal": bool(rehearsal_shift(rec)),
            "week": w, "block": block, "block_time": (rec.get("block_times") or {}).get(str(block)), "drand_round": rec["drand_round"],
            "deadline_w": deadline_ts(dates[w]) if w is not None else None, "beacon": beacon_time_for_issue(dates[n]), "due": deadline_ts(dates[n])}


def table(head: list[str], rows: list[list[str]]) -> str:
    return ("<div class=wrap><table><thead><tr>" + "".join(f"<th scope=col>{html.escape(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td{' class=n' if isinstance(c, Num) else ''}>{c}</td>" for c in r) + "</tr>" for r in rows)
            + "</tbody></table></div>")


def bar(share: float, text: str) -> str:
    return f'<div class="b n"><i style="width:{max(0.0, min(1.0, share)) * 120:.0f}px"></i>{text}</div>'


def called(m: dict, lang: str) -> str:
    return m["name"][lang] if isinstance(m["name"], dict) else m["name"]


def since(m: dict, t: dict) -> str:
    """How many decisions a late starter's error covers, and from which week."""
    return t["since"].format(n=t["num"](m["since"][0]), w=m["since"][1])


def md(text: str) -> str:
    """Any text as one Markdown table cell: whatever could be markup becomes a character reference."""
    return "".join(c if c.isalnum() or c in " .,()-" or c > "\x7f" and c.isprintable() else f"&#{ord(c)};" for c in text)


def status(m: dict, t: dict) -> str:
    if m["gate"] == "ok" and m["kind"] in ATTACKS and not m["weight"]:
        return t["beaten"]
    return t["gate"].get(m["gate"], m["gate"])


def page(lang: str, F: list[dict], verify_url: str, netuid: int | None) -> str:
    t, f, e = T[lang], F[-1], html.escape
    num, pct = (lambda x, k=0: Num(t["num"](x, k))), (lambda x, k=0: Num(t["num"](100 * x, k) + "%"))
    out = [f'<div class=top><strong>Clearance</strong><a href="{t["other"][0]}">{t["other"][1]}</a></div><h1>{e(t["title"])}</h1><p>{e(t["lede"])}</p>']
    if f["rehearsal"]:
        out.append(f'<p class=note>{e(t["rehearsal"])}</p>')
    gain = 1 - f["head_error"] / f["base_error"] if f["base_error"] and f["head_error"] is not None else 0
    out.append(f'<p class=big>{e(t["head"].format(n=f["n"], d=t["date"](f["date"]), items=num(f["items"])))}</p>'
               f'<p>{e(t["sub" if gain > 0 else "sub0"].format(gain=pct(gain), conf=pct(f["conflicts"], 1)))}</p>')
    if f["gone"]:
        out.append(f'<p class=note>{e(t["gone"])}</p>')
    if f["bands"]:
        out.append(f'<h2>{e(t["cal"])}</h2><p class=soft>{e(t["cal_p"])}</p>' + table(t["cal_h"], [
            [t["over"].format(a=b["a"]) if b["b"] >= 100 else t["to"].format(a=b["a"], b=b["b"]), num(b["n"]), pct(b["p"]),
             bar(b["y"], pct(b["y"]))] for b in f["bands"]]))
        out.append(f'<h2>{e(t["top"])}</h2><p class=soft>{e(t["top_p"])}</p>' + table(t["top_h"], [
            [f'{e(str(r["name"]))}<small>{r["pid"]:09d}, {t["class"]} {e(str(r["nice"]))}</small>' if isinstance(r["name"], str) and r["name"] else f'<span class=n>{r["pid"]:09d}</span><small>{t["class"]} {e(str(r["nice"]))}</small>',
             pct(r["p"] / 1000), e(t["dec"][r["kind"]]),
             e(t["na"] if not r["y"] else t["norank"] if not r["rank"] or r["rank"] != r["rank"] else t["rank"].format(r=int(r["rank"])))] for r in f["top"]]))
    worst = max((m["error"] or 0 for m in f["miners"]), default=1) or 1
    about = t["min_p"] + (" " + t["since_p"] if any(m["since"] for m in f["miners"]) else "")
    out.append(f'<h2>{e(t["min"])}</h2><p class=soft>{e(about)}</p>' + table(t["min_h"], [
        [f'<strong>{e(called(m, lang))}</strong>{" (" + t["head_tag"] + ")" if m["head"] else ""}<small>{e(t["kind"].get(m["kind"], ""))}</small>',
         bar((m["error"] or 0) / worst, num(m["error"], 3) if m["error"] is not None else "")
         + (f'<small>{e(since(m, t))}</small>' if m["since"] else ""), e(status(m, t)), pct(m["weight"])] for m in f["miners"]]))
    att = [m for m in f["miners"] if m["kind"] in ATTACKS]
    if att:
        out.append(f'<h2>{e(t["att"])}</h2><p class=soft>{e(t["att_p"])}</p>' + table(t["att_h"], [
            [f'<strong>{e(called(m, lang))}</strong><small>{e(t["kind"][m["kind"]])}</small>', e(t["won"] if m["weight"] else status(m, t)), pct(m["weight"])] for m in att]))
    if len(F) > 1:
        out.append(f'<h2>{e(t["hist"])}</h2>' + table(t["hist_h"], [
            [Num(x["n"]), num(x["items"]), *(num(x[k], 3) if x[k] is not None else "" for k in ("head_error", "base_error"))] for x in reversed(F)]))
    if f["week"] is not None:
        sh = f' <small>{e(t["shifted"])}</small>' if f["rehearsal"] else ""
        steps = [(t["seal"].format(w=f["week"], b=f["block"]), when(f["block_time"]) if f["block_time"] else ""),
                 (t["dl"].format(w=f["week"]), when(f["deadline_w"]) + sh), (t["pub"].format(n=f["n"]), f["date"].strftime("%Y-%m-%d")),
                 (t["beacon"].format(r=f["drand_round"]), when(f["beacon"])), (t["score"], when(f["due"]) + sh)]
        out.append(f'<h2>{e(t["when"])}</h2>' + table(t["when_h"], [[e(a), Num(b)] for a, b in steps]))
    if verify_url:
        chain = f" --network test --netuid {netuid}" if netuid is not None and not f["rehearsal"] else ""
        out.append(f'<h2>{e(t["check"])}</h2><p>{e(t["check_p"])}</p><code>python -m clearance.verify --url {e(verify_url)}{chain}</code>')
    out.append(f'<p class=soft style="margin-top:48px;font-size:15px">{e(t["foot"])}</p>')
    return (f'<!DOCTYPE html>\n<html lang="{t["lang"]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(t["title"])}</title><style>{CSS}</style></head><body><main>{"".join(out)}</main></body></html>\n')


def ledger(F: list[dict]) -> str:
    t = T["en"]
    out = ["# Attack ledger", "", "Written by `clearance.report` from the validator's archive. The attackers are ours and run on purpose.", ""]
    for f in reversed(F):
        out += [f"## RPI {f['n']}, {f['date']:%Y-%m-%d}{' (rehearsal on a private chain, shifted deadlines)' if f['rehearsal'] else ''}", "",
                f"{f['items']:,} decisions scored. Error is the mean per decision; lower is better.", "",
                "| Miner | What it does | Error | Outcome | Weight |", "|---|---|---|---|---|"]
        out += [f"| {md(called(m, 'en'))}{' (leader)' if m['head'] else ''} | {t['kind'].get(m['kind'], '')} | {m['error']:.3f}{f' ({since(m, t)})' if m['since'] else ''} "
                f"| {status(m, t)} (`{m['gate']}`) | {100 * m['weight']:.0f}% |" for m in f["miners"] if m["error"] is not None] + [""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, help="directory written by clearance.bundle --archive")
    ap.add_argument("--miners", required=True, help="JSON: hotkey -> {name, kind}")
    ap.add_argument("--out", required=True)
    ap.add_argument("--data", default=None, help="a full gazette archive, for the names of the ten riskiest marks")
    ap.add_argument("--verify-url", default="")
    ap.add_argument("--netuid", type=int, default=None)
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.bundle, "bundle.json")))
    url = Path(os.path.abspath(a.bundle)).as_uri()
    copies = {k: f"{url}/{v}" for k, v in meta.get("mirror_copies", {}).items()}
    tables = os.path.join(a.bundle, "tables")
    dates = pd.read_parquet(os.path.join(tables, "issues.parquet")).set_index("n").date.astype(str).str[:10]
    recs, items, miners = load_archive(os.path.join(a.bundle, "archive")), load_items(tables), json.load(open(a.miners))
    if not recs:
        raise SystemExit("the bundle holds no scored issue yet")
    names = {}
    if a.data:
        last = int(recs[-1]["issue"])
        nm = pd.read_parquet(os.path.join(a.data, "tables", "items.parquet"), columns=["p", "name", "merit_n"], filters=[("merit_n", "==", last)])
        names = dict(zip(nm.p, nm.name))
    qi = QueueIndex(items)
    F = [facts(r, dates, items, qi, miners, copies, names if r is recs[-1] else {}, url) for r in recs]
    os.makedirs(a.out, exist_ok=True)
    for fn, body in (("index.html", page("pt", F, a.verify_url, a.netuid)), ("en.html", page("en", F, a.verify_url, a.netuid)), ("LEDGER.md", ledger(F))):
        with open(os.path.join(a.out, fn), "w", encoding="utf-8") as fh:
            fh.write(body)
    print(json.dumps({"issues": [f["n"] for f in F], "out": a.out, "rehearsal": F[-1]["rehearsal"]}), flush=True)


if __name__ == "__main__":
    main()

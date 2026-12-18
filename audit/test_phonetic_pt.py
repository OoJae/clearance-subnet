"""Plain-assert tests and speed check for phonetic_pt.py.

    cd audit && .venv/bin/python -I test_phonetic_pt.py
    .venv/bin/python -I test_phonetic_pt.py --bench ../data/rpi/parsed/RM2900.jsonl.gz [...]

-I removes the script directory from sys.path, so the module is loaded by explicit path.
--bench reads mark names (mk.nm), blocking-mark names (sob[].m) and holder names (tit[].n)
from rpi_parse.py output files (treated as data: JSON only) and times the functions on them.
"""
import gzip
import importlib.util
import json
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("phonetic_pt", os.path.join(_HERE, "phonetic_pt.py"))
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


# ---------------------------------------------------------------- BuscaBR: paper vectors
# Every (word, code) printed in Lucena's section 2.5. Perspectiva/Pespectiva are printed
# as PSPT; no rule deletes V, so we expect PSPTV (misprint; equality still holds).
PAPER = """Broco BK|Bloco BK|Casa KS|Kasa KS|Cela SR|Sela SR|Circo SRK|Sirco SRK|Coroar KR|
Koroar KR|Cuba KB|Kuba KB|Roça RS|Rosa RS|Ameixa MS|Ameicha MS|TORACS TR|TORAX TR|
Compactar KMPT|Compatar KMPT|Gana GM|Gene JM|Gibi JB|Gostar GT|Guabiru GBR|Fleuma FRM|
Fleugma FRM|Hieróglifo RGF|Hierógrifo RGF|Negro MG|Nego MG|Luminar RM|Ruminar RM|Mudez MD|
Nudez MD|Comendo KM|Comeno KM|Bunginganga BJG|Bugiganga BJG|Philipe FRP|Felipe FRP|
Estupro TP|Estrupo TP|Queijo KJ|Keijo KJ|Lagarto RGT|Largato RGT|Perspectiva PSPTV|
Pespectiva PSPTV|Lagartixa RGTS|Largatixa RGTS|Mesmo MSM|Mermo MSM|Virgem VJ|Vige VJ|
Superstição SPTS|Supertição SPTS|Contrato KMT|Contlato KMT|Kubitscheck KBSK|Kubixeque KBSK|
Walter VT|Valter VT|Exceder SD|Esceder SD|Yara R|Iara R|Caza KS"""


def test_paper_vectors():
    items = [x.split() for x in PAPER.replace("\n", "").split("|")]
    assert len(items) == 68
    for word, code in items:
        got = P.buscabr(word)
        check(got == code, f"buscabr({word!r}) = {got!r}, paper {code!r}")


# Pairs from the paper's spelling-error tables (section 2.3) that BuscaBR merges.
PAPER_23_MATCH = [
    ("Yara", "Iara"), ("Yuri", "Iuri"), ("Henrique", "Enrique"), ("Habitação", "Abitação"),
    ("Hábil", "Ábil"), ("Galpão", "Galpao"), ("Alçapão", "Alçapao"), ("Campeão", "Campeao"),
    ("Keila", "Queila"), ("Karla", "Carla"), ("Kibutz", "Quibutz"), ("Gelatina", "Jelatina"),
    ("Geléia", "Jeléia"), ("Gelo", "Jelo"), ("Gemido", "Jemido"), ("Geração", "Jeração"),
    ("Gergelim", "Jerjelim"), ("Conectar", "Conetar"), ("Compactar", "Compatar"),
    ("Prospecto", "Prospeto"), ("Retrospectivo", "Retrospetivo"), ("Contem", "Conten"),
    ("Pedem", "Peden"), ("Falam", "Falan"), ("Contam", "Comtam"), ("Wagner", "Vagner"),
    ("Walter", "Valter"), ("Wanderson", "Vanderson"), ("Começo", "Comesso"),
    ("Comissão", "Comição"), ("Concessão", "Conseção"), ("Massa", "Maça"), ("Moção", "Mossão"),
    ("Mordaça", "Mordassa"), ("Ameixa", "Ameicha"), ("Brocha", "Broxa"), ("Casa", "Caza"),
    ("Chuchu", "Xuxu"), ("Concha", "Conxa"), ("Alteração", "Auteração"), ("Altura", "Autura"),
    ("Asfalto", "Asfauto"), ("Babel", "Babeu"), ("Caiu", "Cail"), ("Cerol", "Cerou"),
    ("Curau", "Cural"), ("Ramos", "Ramo"), ("Santos", "Santo"), ("Lemos", "Lemo"),
    ("Chaves", "Chave"), ("Campos", "Campo"), ("Sales", "Sale"),
    ("Antônio", "antônio"), ("Comendo", "Comeno"), ("Dizendo", "Dizeno"), ("Vamos", "Vamo"),
    ("Virgem", "Virge"), ("Aspas", "Aspras"), ("Bater", "Batê"), ("Perspectiva", "Pespectiva"),
    ("Superstição", "Supertição"), ("Chiclete", "Chicrete"), ("Cérebro", "Celebro"),
    ("Umbu", "Imbu"), ("Emprego", "Imprego"), ("Ouro", "Ôro"), ("Cacique", "Caçique"),
    ("Bobagem", "Bobage"), ("Bom", "Bão"), ("Waffle", "Vafle"), ("Pedindo", "Pedino"),
    ("Intitular", "Entitular"), ("Ifigênia", "Efigênia"), ("Umbigo", "Imbigo"),
]
# Pairs the paper lists as errors but its own rules do NOT merge (kept visible on purpose).
# Watts=VT vs Vats=V: TS->S runs after the doubled T, and only one final S is removed.
PAPER_23_NO_MATCH = [("Watts", "Vats")]


def test_paper_section_23():
    for a, b in PAPER_23_MATCH:
        check(P.buscabr(a) == P.buscabr(b), f"expected match {a}/{b}: {P.buscabr(a)} {P.buscabr(b)}")
    for a, b in PAPER_23_NO_MATCH:
        check(P.buscabr(a) != P.buscabr(b), f"now matches (update docs) {a}/{b}")


def test_ruby_port_pairs():
    # sobrinho/fonetica test-suite pairs: these hold under the paper's rules too ...
    for a, b in [("broco", "bloco"), ("roça", "rosa"), ("toracs", "torax"),
                 ("lagarto", "largarto"), ("órgãozinho", "órgaozinho"), ("wagner", "vagner"),
                 ("kubitscheck", "kubixeque"), ("mesmo", "mermo"), ("yara", "iara")]:
        check(P.buscabr(a) == P.buscabr(b), f"ruby pair {a}/{b}")
    # ... these need the port's non-paper extras (PT->T, initial U->V, [MRS]+ strip).
    for a, b in [("batista", "baptista"), ("óptico", "ótico"), ("wilson", "uilson"),
                 ("alison", "allisonn")]:
        check(P.buscabr(a) != P.buscabr(b), f"ruby-only pair unexpectedly matches {a}/{b}")


# ---------------------------------------------------------------- required equivalences
REQUIRED = [("Ksa", "Casa"), ("Chiq", "Xique"), ("Philipe", "Felipe"), ("Thiago", "Tiago"),
            ("Ricardo", "Rikardo"), ("Vinicius", "Vinícius"), ("Sorvete", "Sorveti")]
MORE_EQUIV = [("Wagner Batista", "Vagner Batista"), ("Kasa Bahia", "Casa Bahya"),
              ("SHOP", "XOP"), ("Chic", "Chiq"), ("Xuxa", "Chucha"), ("Luz", "Lus"),
              ("Raphael", "Rafael"), ("Matheus", "Mateus"), ("Ygor", "Igor"),
              ("Kátia", "Catia"), ("Info Shop", "Infoshop"), ("INFO-SHOP", "info shop"),
              ("Johnson & Johnson", "JOHNSON AND JOHNSON"), ("Pão de Açúcar", "PAO DE ASSUCAR"),
              ("Natura Cosméticos S.A.", "NATURA COSMETICOS"), ("Café do Ponto Ltda ME", "Cafe Ponto"),
              ("Hering", "Ering"), ("Calçados Beira Rio", "Calsados Beyra Rio")]
NO_COLLIDE = [("Casa", "Cama"), ("Rosa", "Roma"), ("Gato", "Pato"), ("Thiago", "Diego"),
              ("Felipe", "Filipeta"), ("Natura", "Nativa"), ("Sadia", "Seara"), ("Gripe", "Jipe"),
              ("Grêmio", "Gêmeo"), ("Ricardo", "Rinaldo"), ("Vivo", "Tim"), ("Sorvete", "Sorriso"),
              ("Bradesco", "Banrisul"), ("Oi", "Ai"), ("Oi", "Ohio"), ("3M", "3"), ("Fox 5", "Fox 50"),
              ("Casa Verde", "Casa Vermelha"), ("Ação Social", "Social"), ("Ação", "Acao")]
KNOWN_LOSSY = [("Coca", "Coco"), ("Coca", "Caco"), ("Havaianas", "Havana"), ("Casa", "Coisa"),
               ("Natura", "Nature")]


def test_equivalences():
    for a, b in REQUIRED + MORE_EQUIV:
        check(P.phon_key(a) == P.phon_key(b), f"phon_key({a!r})={P.phon_key(a)!r} != phon_key({b!r})={P.phon_key(b)!r}")
    for a, b in NO_COLLIDE:
        check(P.phon_key(a) != P.phon_key(b), f"collision {a!r}/{b!r} -> {P.phon_key(a)!r}")
    for a, b in KNOWN_LOSSY:   # documented BuscaBR weakness, asserted so it stays visible
        check(P.phon_key(a) == P.phon_key(b), f"known-lossy pair no longer collides {a}/{b}")
    check(P.phon_key("Ksa") == "KS" and P.phon_key("Chiq") == "SK", "codes Ksa/Chiq")
    check(P.phon_key("Philipe") == "FRP" and P.phon_key("Thiago") == "TG", "codes Philipe/Thiago")
    check(P.phon_key("Ricardo") == "RKRD" and P.phon_key("Sorvete") == "SRVT", "codes Ricardo/Sorvete")


# ---------------------------------------------------------------- normalize / tokens / compact
def test_normalize():
    cases = [
        (None, ""), ("", ""), ("   ", ""), ("Vinícius", "vinicius"), ("AÇÃO", "acao"),
        ("Johnson & Johnson", "johnson e johnson"), ("A&B", "a e b"), ("S.A.", "sa"),
        ("Coca-Cola®", "cocacola"), ("Marca™ Nova", "marca nova"), ("D'Ávila", "davila"),
        ("  Info\t\nShop  ", "info shop"), ("Rua Augusta", "rua augusta"),
        ("FOX 1000", "fox 1000"), ("Straße", "strasse"), ("Ñandú", "nandu"), ("1ª Opção", "1a opcao"),
        ("ÉLÉGANCE!!!", "elegance"), ("小米 Brasil", "小米 brasil"), ("e-TCCs", "etccs"),
    ]
    for raw, want in cases:
        got = P.normalize(raw)
        check(got == want, f"normalize({raw!r}) = {got!r}, want {want!r}")
        check(P.normalize(got) == got, f"normalize not idempotent on {raw!r}")


def test_tokens_compact_trigrams():
    cases = [
        ("Padaria Pão Quente Ltda - ME", ["padaria", "pao", "quente"]),
        ("Banco do Brasil S. A.", ["banco", "brasil"]), ("Banco do Brasil S.A.", ["banco", "brasil"]),
        ("Silva & Filhos Ltda", ["silva", "filhos"]), ("The Body Shop", ["body", "shop"]),
        ("Me Leva", ["me", "leva"]), ("ACME Inc", ["acme"]), ("Foo LLC", ["foo"]),
        ("XYZ EIRELI EPP", ["xyz"]), ("Coca Co", ["coca"]), ("The", ["the"]), ("Ltda", ["ltda"]),
        ("De Ltda", ["de", "ltda"]), ("S A", ["s", "a"]), ("", []), (None, []),
        ("Casa da Mãe Joana", ["casa", "mae", "joana"]),
    ]
    for raw, want in cases:
        got = P.tokens(raw)
        check(got == want, f"tokens({raw!r}) = {got!r}, want {want!r}")
    check(P.compact("Info Shop") == P.compact("infoshop") == "infoshop", "compact Info Shop")
    check(P.compact("Pão de Açúcar") == "paodeacucar", "compact keeps stopwords")
    check(P.compact(None) == "", "compact(None)")
    check(P.trigrams("Info Shop") == P.trigrams("infoshop"), "trigrams spacing")
    check(P.trigrams("ab") == {"#ab", "ab#"}, f"trigrams ab {P.trigrams('ab')}")
    check(P.trigrams("A") == {"#a#"}, "trigrams single char")
    check(P.trigrams("") == set() and P.trigrams(None) == set(), "trigrams empty")
    check(len(P.trigrams("Natura")) == 6, "trigrams count = len+2-2")


def test_phon_details():
    check(P.buscabr(None) == "" and P.buscabr("") == "", "buscabr empty")
    check(P.buscabr("Oi") == "", "buscabr vowel-only is empty (paper behaviour)")
    check(P.phon_tokens("Oi") == ["oi"] and P.phon_key("Hoi") == "oi", "vowel-only fallback")
    check(P.phon_tokens("小米") == ["小米"], "non-Latin fallback keeps token")
    check(P.phon_key("") == "" and P.phon_key(None) == "", "phon_key empty")
    check(P.phon_tokens("Wagner Batista") == ["VM", "BT"], "README example VM BT")
    check(P.buscabr("Roça") == "RS" and P.buscabr("ROÇA") == "RS", "cedilla (NFC and NFD)")
    check(P.phon_key("Ação") == P.phon_key("Assão") == "S", "cedilla in phon_key")
    check(P.phon_key("3M") == "3M" and P.phon_key("7UP") == "7P", "digits kept")
    check(P.phon_key("Kit 100") != P.phon_key("Kit 1000"), "digits not deduplicated")
    check(P.phon_key("Super Mercado") != P.phon_key("Supermercado"), "documented per-token boundary effect")
    check(P.phon_key_compact("Super Mercado") == P.phon_key_compact("Supermercado"), "compact key spacing")
    check(P.phon_key_compact("Casa Sol") == P.phon_key_compact("Casasol"), "compact key spacing 2")
    check(P.phon_key("Bom Bril") != P.phon_key("Bombril"), "per-token: final M of Bom is dropped")
    check(P.phon_key_compact("Bom Bril") == P.phon_key_compact("Bombril"), "compact key Bom Bril")
    check(P.phon_key_compact("Natura Ltda") == P.phon_key_compact("NATURA"), "compact key stoplist")
    check(P.phon_key_compact("") == "", "compact key empty")
    check(P.buscabr("Info Shop") == P.phon_key_compact("Info Shop"), "buscabr glues words")
    for w in ["  ", "123", "Hh", "Ç", "!!!", "́", "ß", "Ⅻ", "x" * 500, "Ŀł Øre"]:
        out = P.buscabr(w)
        check(isinstance(out, str) and all(c in "ABDFGJKMPRSTV0123456789" for c in out),
              f"buscabr({w!r}) -> {out!r} outside the code alphabet")
        check(isinstance(P.phon_key(w), str) and isinstance(P.trigrams(w), set), f"types for {w!r}")
    check(P.buscabr("123") == "123" and P.buscabr("Ç") == "", "digits / lone cedilla")


# ---------------------------------------------------------------- speed
_SYL = ["ba", "be", "bra", "ca", "ce", "cha", "ci", "co", "ção", "da", "de", "do", "fa", "fe",
        "ga", "ge", "gui", "gra", "ja", "lha", "li", "lo", "ma", "me", "mi", "na", "ne", "nha",
        "pa", "pe", "phi", "pra", "que", "qui", "ra", "re", "ri", "sa", "se", "so", "ta", "te",
        "ti", "tra", "va", "ve", "xa", "xi", "za", "ze", "ki", "wa", "ya", "rr", "ss", "ã", "é",
        "í", "ó", "ú", "ô", "lt", "st", "ct", "rs", "rm", "nd", "mp"]
_SUF = ["", "", "", "", " Ltda", " S.A.", " - ME", " & Cia", " do Brasil", " Inc."]


def synthetic_names(n, seed=7):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        words = []
        for _ in range(rnd.choice([1, 1, 2, 2, 2, 3, 4])):
            w = "".join(rnd.choice(_SYL) for _ in range(rnd.randint(2, 4)))
            words.append(w.upper() if rnd.random() < 0.5 else w.capitalize())
        out.append(" ".join(words) + rnd.choice(_SUF))
    return out


def _rate(fn, names, repeat=3, clear=False):
    """Best-of-`repeat` rate in names/s as (wall clock, process CPU time).

    The machine is shared with other jobs, so wall-clock rates can fall well below the
    CPU-time rates (which reflect one uncontended core).
    """
    best_w = best_c = float("inf")
    for _ in range(repeat):
        if clear:
            P._encode.cache_clear()
        t0, c0 = time.perf_counter(), time.process_time()
        for x in names:
            fn(x)
        best_w = min(best_w, time.perf_counter() - t0)
        best_c = min(best_c, time.process_time() - c0)
    return len(names) / best_w, len(names) / max(best_c, 1e-9)


def _norm_and_compact(x):
    P.normalize(x)
    P.compact(x)


def bench(names, label):
    """normalize+compact = both public functions called on every name."""
    r_nc = _rate(_norm_and_compact, names)
    r_norm = _rate(P.normalize, names)
    r_cold = _rate(P.phon_key, names, repeat=1, clear=True)   # one pass from an empty cache
    info = P._encode.cache_info()
    r_warm = _rate(P.phon_key, names)
    r_cmp = _rate(P.phon_key_compact, names, repeat=1, clear=True)
    P._encode.cache_clear()
    nonascii = sum(1 for x in names if not x.isascii()) / max(1, len(names))
    try:
        load = "load avg %.1f" % os.getloadavg()[0]
    except OSError:
        load = "load avg n/a"
    f = lambda r: f"{r[0]:,.0f}/s wall ({r[1]:,.0f}/s cpu)"
    print(f"[{label}] n={len(names):,} non-ascii={nonascii:.0%} {load}\n"
          f"  normalize+compact : {f(r_nc)}\n"
          f"  normalize         : {f(r_norm)}\n"
          f"  phon_key cold     : {f(r_cold)}  [token cache misses {info.misses:,} of {info.hits + info.misses:,}]\n"
          f"  phon_key warm     : {f(r_warm)}\n"
          f"  phon_key_compact  : {f(r_cmp)} (cold)")
    return r_nc, r_cold


def test_speed():
    names = synthetic_names(60000)
    r_nc, r_cold = bench(names, "synthetic")
    # Thresholds are checked on the wall clock (the stricter number).
    check(r_nc[0] >= 100_000, f"normalize+compact too slow: {r_nc[0]:,.0f}/s wall")
    check(r_cold[0] >= 30_000, f"phon_key (cold cache) too slow: {r_cold[0]:,.0f}/s wall")


def load_rpi_names(paths):
    names = []
    for p in paths:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            next(f)                                   # issue header
            for line in f:
                r = json.loads(line)
                mk = r.get("mk") or {}
                if mk.get("nm"):
                    names.append(mk["nm"])
                names.extend(s["m"] for s in (r.get("sob") or []) if s.get("m"))
                names.extend(t["n"] for t in (r.get("tit") or []) if t.get("n"))
    return names


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--bench":
        rpi = load_rpi_names(sys.argv[2:])
        bench(rpi, "rpi")
        uniq = list(dict.fromkeys(rpi))
        bench(uniq, "rpi-unique")
        sys.exit(0)
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        n0 = len(FAILS)
        t()
        print(f"{t.__name__}: {'ok' if len(FAILS) == n0 else f'{len(FAILS) - n0} FAIL'}")
    for m in FAILS:
        print("  FAIL:", m)
    print(f"{len(tests)} test groups, {len(FAILS)} failures")
    sys.exit(1 if FAILS else 0)

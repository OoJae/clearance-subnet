"""Derive examiner labels from parsed RPI records (see rpi_parse.py for the record schema).

Public functions
    refusal_parse(text) -> dict
        grounds:   sorted list like ["124:VI", "124:XIX", "125", "128:§1"]
        xix:       True if the refusal invokes Art. 124 XIX
        cited:     9-digit processes cited in the XIX sentence, in text order, deduplicated
        cited_names: {process: name in parentheses or ""}
        pending:   9-digit processes listed as 'anterioridades, ainda nao decididas'
        method:    "lead" (standard XIX sentence found), "fallback" (XIX invoked but the
                   standard sentence was not found; numbers taken from the whole text
                   minus the anterioridades sentence), or "none" (not XIX)
    merit_label(acts) -> (kind, payload) for the first merit act among one record's acts
        kind in {"approve", "refuse", "suspend", None}
    MERIT, PUBLICATION, OPPOSITION codes.
"""
import re

PUBLICATION = {"IPAS009"}            # national application published for opposition
PUBLICATION_MADRID = {"IPAS756"}     # Madrid designation published for opposition
REPUBLICATION = {"IPAS421", "IPAS135", "IPAS757"}
APPROVE = {"IPAS029"}
REFUSE = {"IPAS024"}
SUSPEND = {"IPAS142"}
MERIT = APPROVE | REFUSE | SUSPEND
OPPOSITION = {"IPAS423"}
ANNUL = {"IPAS402", "IPAS403"}

_PROC = re.compile(r"Processo\s*(?:n[º°o.]*\s*)?(\d{9})(?:\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\))?", re.I)
_NUM9 = re.compile(r"(?<!\d)(\d{9})(?!\d)")
_XIX_LEAD = re.compile(
    r"irregistr[áa]vel,?\s+de\s+acordo\s+com\s+o\s+inciso\s+XIX\s+do\s+Art\.?\s*124\s+da\s+LPI\s*:", re.I)
_STAT_QUOTE = re.compile(r"Art\.?\s*124\s*[-–]\s*N[ãa]o\s+s[ãa]o\s+registr[áa]veis", re.I)
_ANTER = re.compile(r"anterioridades,?\s+ainda\s+n[ãa]o\s+decididas[^:]*:", re.I)
_INCISOS = re.compile(r"\bincisos?\s+((?:[IVXL]+)(?:\s*(?:,|e)\s*[IVXL]+)*)\s+do\s+Art\.?\s*(\d+)", re.I)
_ART_ONLY = re.compile(r"\bde\s+acordo\s+com\s+o\s+Art\.?\s*(\d+)", re.I)
_PARAG = re.compile(r"Par[áa]grafo\s+(\d+)\s*[º°o]?\s+(?:do\s+)?Art\.?\s*(\d+)", re.I)


def _grounds(text):
    g = set()
    for m in _INCISOS.finditer(text):
        art = m.group(2)
        for inc in re.split(r"\s*(?:,|e)\s*", m.group(1)):
            if inc:
                g.add(f"{art}:{inc.upper()}")
    for m in _ART_ONLY.finditer(text):
        g.add(m.group(1))
    for m in _PARAG.finditer(text):
        g.add(f"{m.group(2)}:§{m.group(1)}")
    return sorted(g)


def refusal_parse(text):
    text = text or ""
    out = {"grounds": _grounds(text), "xix": False, "cited": [], "cited_names": {},
           "pending": [], "method": "none"}
    # 'anterioridades ainda nao decididas' sentence: runs from its colon to the next sentence
    anter_spans = []
    for m in _ANTER.finditer(text):
        start = m.end()
        nxt = re.search(r"\.\s+(?=A\s+marca|O\s+requerente|Art\.)", text[start:])
        end = start + nxt.start() if nxt else len(text)
        anter_spans.append((m.start(), end))
        for n in _NUM9.findall(text[start:end]):
            if n not in out["pending"]:
                out["pending"].append(n)
    xix_invoked = "124:XIX" in out["grounds"] or bool(re.search(r"\bXIX\s*[-–]\s*reprodu", text))
    lead = _XIX_LEAD.search(text)
    if lead:
        start = lead.end()
        q = _STAT_QUOTE.search(text, start)
        seg = text[start:q.start() if q else len(text)]
        out["method"] = "lead"
    elif xix_invoked:
        # remove anterioridades spans, then take every 'Processo NNNNNNNNN'
        seg, last = [], 0
        for a, b in anter_spans:
            seg.append(text[last:a])
            last = b
        seg.append(text[last:])
        seg = " ".join(seg)
        out["method"] = "fallback"
    else:
        return out
    out["xix"] = True
    for m in _PROC.finditer(seg):
        n = m.group(1)
        if n not in out["cited_names"]:
            out["cited"].append(n)
            out["cited_names"][n] = (m.group(2) or "").strip()
    return out


def merit_label(acts):
    """First merit act within one record's despacho list, in document order."""
    for a in acts:
        c = a.get("c")
        if c in APPROVE:
            return "approve", None
        if c in REFUSE:
            return "refuse", refusal_parse(a.get("t"))
        if c in SUSPEND:
            return "suspend", None
    return None, None

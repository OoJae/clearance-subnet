"""Name matching helpers for Brazilian trademark names (pure stdlib).

Functions
---------
normalize(name)        casefold, strip accents (NFKD), '&' -> ' e ', delete punctuation,
                       collapse whitespace, keep digits. None/'' -> ''.
tokens(name)           normalized tokens minus a small stoplist (see below).
compact(name)          normalize(name) with every space removed ('Info Shop' == 'infoshop').
buscabr(word)          BuscaBR phonetic code of one word (rules below).
phon_tokens(name)      [BuscaBR code of each token of tokens(name)] (cedilla-aware, see below).
phon_key(name)         ''.join(phon_tokens(name)): an exact-match blocking key that is the
                       same for 'Info Shop' and 'Infoshop' whenever the word boundary does
                       not trigger a rule. 'Super Mercado' (SP+MRKD) differs from
                       'Supermercado' (SPSMRKD). On 46k unique RPI mark names (RM2900-2902),
                       removing the spaces changed phon_key for 18,729 of 32,263
                       multi-token names, mostly through final S/R/M/L deletion.
phon_key_compact(name) BuscaBR of the tokens glued together; a second blocking key that
                       ignores spacing completely ('Super Mercado' == 'Supermercado').
trigrams(s)            character trigrams of '#' + compact(s) + '#'.

Stoplist used by tokens() / phon_tokens()
-----------------------------------------
* Function words, dropped anywhere: de da do das dos e the of and.
* Corporate suffixes, dropped only from the END of the name (repeatedly):
  ltda me eireli sa epp inc llc co corp, and the two-token form 's a' (from 'S. A.').
  Trailing-only is deliberate: 'Me Leva' or 'Co Working' keep their first word, while
  'Padaria X Ltda - ME' and 'X S. A.' lose the suffixes.
* Nothing is dropped if that would leave no tokens ('The', 'Ltda' stay as they are).

BuscaBR: source and exact rule list
-----------------------------------
Source: Fred Jorge Tavares de Lucena, "Busca fonética em português do Brasil",
Jornada Científica, UNIBRATEC (Recife), c. 2006 (its web references are dated Feb 2006;
the archive snapshot is from April 2010). The original URL
http://www.unibratec.com.br/jornadacientifica/diretorio/NOVOB.pdf is offline. Archived
copy (23-page PDF, read in full on 2026-12-14):
https://web.archive.org/web/20100401020325/http://www.unibratec.com.br/jornadacientifica/diretorio/NOVOB.pdf
It is the paper cited by the README of github.com/sobrinho/fonetica, the usual BuscaBR port.
The paper gives three things: an ordered 19-step list ("O ALGORÍTIMO", Anexos, p. 21),
an unordered substitution table (Tabela 2, pp. 12 and 21) and worked examples with
output codes (section 2.5, pp. 13-17). The paper's 19 steps, verbatim:
   1. Converter todas as letras para Maiúsculo;
   2. Eliminar todos os acentos;
   3. Substituir Y por I;
   4. Substituir BR por B;
   5. Substituir PH por F;
   6. Substituir GR, MG, NG, RG por G;
   7. Substituir GE, GI, RJ, MJ, NJ por J;
   8. Substituir Q, CA, CO, CU, C por K;
   9. Substituir LH por L;
  10. Substituir N, RM, GM, MD, SM e Terminação AO por M;
  11. Substituir NH por N;
  12. Substituir PR por P;
  13. Substituir Ç, X, TS, C, Z, RS por S;
  14. Substituir LT, TR, CT, RT, ST por T;
  15. Substituir W por V;
  16. Eliminar as terminações S, Z, R, R, M, N, AO e L;
  17. Substituir R por L;
  18. Eliminar todas as vogais e o H;
  19. Eliminar todas as letras em duplicidade;
Tabela 2 (DE -> PARA): BL,BR->B  CA->K  CE,CI->S  CO,CU,CK->K  Ç,CH->S  CT->T
  GE,GI->J  GM->M  GL,GR->G  L->R  N,MD->M  MG->G  MJ->J  PH->F  PR->P  Q->K  RG->G
  RS->S  RT->T  RM->SM  RJ->J  ST,TR,TL->T  TS->S  W->V  X->S  ST->T  Y->I  Z->S.

The step list and the table disagree in places. This module applies each substitution as
its own left-to-right pass (str.replace), in the step-list order, except where the
paper's own worked examples show otherwise. Every deviation is listed here:
  a. Step 17 says R->L. Tabela 2 says L->R, and every printed code uses R (Cela=SR,
     Luminar=RM, Felipe=FRP). We map L->R. The merged classes are the same either way;
     only the output letter differs.
  b. Step 10 says RM->M and SM->M. Tabela 2 says RM->SM, and the printed example is
     Mesmo = Mermo = MSM, which SM->M would turn into M. We use RM->SM and no SM->M.
  c. Step 8 turns every C into K, which would make step 13's C->S and step 14's CT->T
     dead and contradicts Cela=SR, Circo=SRK and Compactar=KMPT. Step 8 here resolves
     C by context first, using Tabela 2: CH->S, CS->S (the "CS=S" example TORACS=TORAX=TR),
     CT->T, CE->S, CI->S, CK->K, then CA, CO, CU and any remaining C ->K.
  d. Ç->S (step 13) is applied before accents are removed, because NFKD would
     otherwise turn the cedilla into a plain C (Roça = Rosa = RS in the paper).
  e. Steps 6 and 7 are swapped (GE/GI/RJ/MJ/NJ->J runs before GR/GL/MG/NG/RG->G). In the
     printed order, GL->G turns HIEROGLIFO into HIEROGIFO and GI->J then gives RJF, but the
     paper prints RGF. The swap reproduces RGF and keeps the hard G of Gripe, Grife and Glicose.
     All other printed codes are the same under either order.
  f. Rules that are in Tabela 2 but not in the step list are added to their natural step:
     BL->B (4), GL->G (6), TL->T (14, needed for Contlato=Contrato=KMT).
  g. Step 11 (NH->N) can never fire after step 10's N->M. It is kept in place; NH ends up
     as M, the same as N. Step 16's "AO" is likewise already M after step 10.
  h. Step 16 removes ONE final letter from {S,Z,R,M,N,L} (AO is already M). The paper's
     Superstição = SPTS (not SPT) shows the removal is not repeated.
  i. The paper prints Perspectiva = PSPT. These rules give PSPTV (no rule deletes V), and
     both Perspectiva and Pespectiva still get the same code. We treat PSPT as a misprint.
  j. Extensions outside the paper: digits pass through unchanged as opaque characters,
     so they are never deleted or deduplicated. Step 19 collapses runs of the same letter
     only. Step 16 is skipped when the final letter follows a digit, so '3M' stays 3M and
     does not become '3'. Non-Latin letters are dropped from the code, and phon_tokens()
     falls back to the token itself when the code is empty (see below).
With these choices, 66 of the 68 codes printed in section 2.5 are reproduced exactly; the
other two are the Perspectiva/Pespectiva misprint in (i). test_phonetic_pt.py checks all 68.

The widely reused Ruby port (github.com/sobrinho/fonetica, MIT, 2010-2014) is NOT followed.
It changes the rules: AO/AUM/OM/ON->M anywhere in the word, PT->T, U/W->V only at the start
of a word, every final run of M/R/S stripped, a bare C (as in CR or CL) left as C, and a
different rule order. Pairs it matches that this implementation does not:
Batista/Baptista, Óptico/Ótico, Wilson/Uilson, Alison/Allisonn.

Cedilla caveat: 'Ação' codes as S (Ç->S, final AO dropped) but ASCII-folded 'ACAO' codes
as K (CA->K). INPI data that lost its accents will therefore not match its accented form
on phon_key. compact()/trigrams() are unaffected.

Empty codes. Vowel/H-only tokens such as 'Oi', 'Ai', 'Eu' and 'H', and non-Latin tokens,
have the empty BuscaBR code. In phon_tokens()/phon_key() they fall back to the lowercase
token with h deleted and y->i ('oi', 'ai'). Codes are uppercase, so a fallback can never
equal a real code. buscabr() itself returns '' for them.

Known lossy collisions (inherent to BuscaBR: vowels are dropped): Coca = Coco = Caco = K,
Havaianas = Havana = VM, Casa = Caso = Coisa = KS. Use phon_key for blocking, not as a verdict.
"""
import re
import unicodedata
from functools import lru_cache

__all__ = [
    "normalize", "tokens", "compact", "buscabr", "phon_tokens", "phon_key",
    "phon_key_compact", "trigrams", "FUNCTION_WORDS", "CORPORATE_SUFFIXES",
]

FUNCTION_WORDS = frozenset({"de", "da", "do", "das", "dos", "e", "the", "of", "and"})
CORPORATE_SUFFIXES = frozenset({"ltda", "me", "eireli", "sa", "epp", "inc", "llc", "co", "corp"})

# ---------------------------------------------------------------- normalization
_ASCII_TABLE = {}
for _i in range(128):
    _c = chr(_i)
    if _c in "\t\n\r\x0b\x0c":
        _ASCII_TABLE[_i] = " "
    elif not (_c.isalnum() or _c == " "):
        _ASCII_TABLE[_i] = None          # delete punctuation (and control chars)
# Symbols that NFKD would expand into letters ('™' -> 'TM') or that are pure marks.
_PRE_NFKD = {ord(c): None for c in "™℠®©℗"}
# Combining Diacritical Marks block: deleted with one C-level translate after NFKD; any
# other leftover non-ASCII character goes through the slower per-character filter.
_COMBINING = {i: None for i in range(0x300, 0x370)}


def _norm(name, cedilla_s):
    """Shared normalizer. cedilla_s=True maps c-cedilla to 's' before NFKD (phonetic use)."""
    if not name:
        return ""
    if not isinstance(name, str):
        name = str(name)
    if name.isascii():
        s = name.lower()
    else:
        s = name.casefold()
        if cedilla_s:
            if "ç" in s:
                s = s.replace("ç", "s")
            if "̧" in s:            # already-decomposed c + combining cedilla
                s = s.replace("ç", "s")
        s = unicodedata.normalize("NFKD", s.translate(_PRE_NFKD)).translate(_COMBINING)
        if not s.isascii():
            # drops combining marks and non-ASCII punctuation; keeps letters/digits/spaces
            s = "".join(ch for ch in s if ch.isascii() or ch.isalnum() or ch.isspace())
    if "&" in s:
        s = s.replace("&", " e ")
    s = s.translate(_ASCII_TABLE)
    return " ".join(s.split())


def normalize(name):
    """Casefold, strip accents, '&'->' e ', delete punctuation, collapse spaces, keep digits."""
    return _norm(name, False)


def compact(name):
    """normalize(name) with all spaces removed."""
    return _norm(name, False).replace(" ", "")


_ALL_STOP = FUNCTION_WORDS | CORPORATE_SUFFIXES | {"s"}


def _filter_tokens(toks):
    if _ALL_STOP.isdisjoint(toks):
        return toks
    out = list(toks)
    while out:                           # trailing corporate suffixes
        if out[-1] in CORPORATE_SUFFIXES:
            out.pop()
        elif len(out) >= 2 and out[-1] == "a" and out[-2] == "s":
            del out[-2:]
        else:
            break
    out = [t for t in out if t not in FUNCTION_WORDS]
    return out if out else list(toks)


def tokens(name):
    """Normalized tokens without function words / trailing corporate suffixes (if any remain)."""
    return _filter_tokens(_norm(name, False).split())


def trigrams(s):
    """Character trigrams of '#' + compact(s) + '#'. Empty input -> empty set."""
    c = compact(s)
    if not c:
        return set()
    p = "#" + c + "#"
    return {p[i:i + 3] for i in range(len(p) - 2)}


# ---------------------------------------------------------------- BuscaBR
# Each pair is one str.replace pass, applied in this order (see module docstring).
_RULES_A = (
    ("Y", "I"),                                                         # 3
    ("BR", "B"), ("BL", "B"),                                           # 4 (+BL, Tab. 2)
    ("PH", "F"),                                                        # 5
    ("GE", "J"), ("GI", "J"), ("RJ", "J"), ("MJ", "J"), ("NJ", "J"),    # 7 (before 6: note e)
    ("GR", "G"), ("GL", "G"), ("MG", "G"), ("NG", "G"), ("RG", "G"),    # 6 (+GL, Tab. 2)
    ("Q", "K"), ("CH", "S"), ("CS", "S"), ("CT", "T"), ("CE", "S"),     # 8 (C by context,
    ("CI", "S"), ("CK", "K"), ("CA", "K"), ("CO", "K"), ("CU", "K"),    #    note c)
    ("C", "K"),
    ("LH", "L"),                                                        # 9
    ("N", "M"), ("RM", "SM"), ("GM", "M"), ("MD", "M"),                 # 10 (note b)
)
# step 10 continues with: terminal AO -> M
_RULES_B = (
    ("NH", "N"),                                                        # 11 (no-op, note g)
    ("PR", "P"),                                                        # 12
    ("X", "S"), ("TS", "S"), ("Z", "S"), ("RS", "S"),                   # 13 (C-cedilha: note d)
    ("LT", "T"), ("TR", "T"), ("TL", "T"), ("RT", "T"), ("ST", "T"),    # 14 (+TL; CT in 8)
    ("W", "V"),                                                         # 15
)
_TERMINAL = frozenset("SZRMNL")                                         # 16
_DIGITS = frozenset("0123456789")
_DEL_VOWELS_H = str.maketrans("", "", "AEIOUH")                         # 18
_DEDUP = re.compile(r"([A-Z])\1+")                                      # 19 (letters only)
_KEEP_AZ09 = re.compile(r"[^A-Z0-9]+")


@lru_cache(maxsize=1 << 16)   # token vocabulary repeats heavily; bounded (~15 MB worst case)
def _encode(w):
    """BuscaBR steps 3-19 on an uppercase [A-Z0-9]* string."""
    for a, b in _RULES_A:
        w = w.replace(a, b)
    if w.endswith("AO"):                                                # 10: terminal AO
        w = w[:-2] + "M"
    for a, b in _RULES_B:
        w = w.replace(a, b)
    if w and w[-1] in _TERMINAL and not (len(w) > 1 and w[-2] in _DIGITS):  # 16 (h, j)
        w = w[:-1]
    w = w.replace("L", "R")                                             # 17 (note a)
    w = w.translate(_DEL_VOWELS_H)                                      # 18
    return _DEDUP.sub(r"\1", w)                                         # 19


def _upper_az09(tok):
    u = tok.upper()
    if not (u.isascii() and u.isalnum()):
        u = _KEEP_AZ09.sub("", u)
    return u


def buscabr(word):
    """BuscaBR code of one word ('' for None, vowel-only or non-Latin input).

    Steps 1-2 (uppercase, strip accents; c-cedilla -> S first) are done here; spaces and
    punctuation are deleted, so a multi-word string is coded as one glued word.
    """
    return _encode(_upper_az09(_norm(word, True).replace(" ", "")))


def _code_or_fallback(tok):
    code = _encode(_upper_az09(tok))
    if code:
        return code
    fb = tok.replace("h", "").replace("y", "i")
    return fb or tok


def phon_tokens(name):
    """BuscaBR code per token of tokens(name); empty codes fall back to the lowercase token."""
    return [_code_or_fallback(t) for t in _filter_tokens(_norm(name, True).split())]


def phon_key(name):
    """Per-token BuscaBR codes joined with no separator ('Info Shop' == 'Infoshop' == 'MFSP').

    Joins are not deduplicated: that would let a one-letter token vanish into its neighbour
    ('Acao Social' would equal 'Social'). Use phon_key_compact for full spacing invariance.
    """
    return "".join(phon_tokens(name))


def phon_key_compact(name):
    """BuscaBR of the (stoplist-filtered) tokens glued into one word: spacing-invariant."""
    toks = _filter_tokens(_norm(name, True).split())
    return _code_or_fallback("".join(toks)) if toks else ""


def _main(argv):
    for name in argv:
        print(f"{name!r}: norm={normalize(name)!r} tokens={tokens(name)} "
              f"compact={compact(name)!r} phon_tokens={phon_tokens(name)} "
              f"phon_key={phon_key(name)!r} phon_key_compact={phon_key_compact(name)!r}")


if __name__ == "__main__":
    import sys
    _main(sys.argv[1:])

"""Evidence. Built by page/build.py."""
from clearance import theme


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: evidence", "", B.nav_en(bool(F)), theme.top(("Evidence,", "and every doubt we have."), raw=True), B.FOOT, full=True, here="evidence.html")

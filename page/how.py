"""How it works. Built by page/build.py."""
from clearance import theme


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: how it works", "", B.nav_en(bool(F)), theme.top(("How it works",), raw=False), B.FOOT, full=True, here="how.html")

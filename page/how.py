"""How it works. Built by page/build.py."""


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: how it works", "", B.nav_en(bool(F)), "<h1>How it works</h1>", B.FOOT, here="how.html")

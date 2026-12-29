"""Evidence. Built by page/build.py."""


def page(N: dict, L: dict, S: dict | None, F: list[dict], M: dict, B) -> str:
    return B.shell("en", "Clearance: evidence", "", B.nav_en(bool(F)), "<h1>Evidence</h1>", B.FOOT, here="evidence.html")

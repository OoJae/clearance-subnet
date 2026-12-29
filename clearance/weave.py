"""A seal drawn as cloth: the 256 bits of a table's fingerprint on a 16 x 16 grid, mirrored in both directions.

Row by row, a set bit is a cell of the figure and a clear bit is ground. Weavers call the mirroring a point repeat.
Nothing is chosen by us: another table gives another cloth, and two equal fingerprints give the same one.
page/static/weave.js draws the same outline, character for character (tests/test_weave.py).
"""
from __future__ import annotations

N = 16
FIGURE, GROUND = "#A3183A", "#6E0F27"            # dyed: this table was really sealed on chain
UNDYED, UNDYED_GROUND = "#B4B1AB", "#9F9B94"     # a replay, or a week that is not sealed yet


def cells(root: str) -> list[list[int]]:
    """The 32 x 32 repeat of a fingerprint of 64 hex digits."""
    if len(root) != 64:
        raise ValueError("a seal has 64 hex digits")
    b = f"{int(root, 16):0256b}"
    q = [[int(b[N * y + x]) for x in range(N)] for y in range(N)]
    half = [r + r[::-1] for r in q]
    return half + half[::-1]


def outline(root: str) -> str:
    """The figure as one SVG path in a 64 x 64 box (two units a cell), its corners rounded by half a cell.

    Cells that only touch at a corner stay apart, so every cell can still be read back from the drawing."""
    c = cells(root)
    n = len(c)
    on = lambda x, y: 0 <= x < n and 0 <= y < n and c[y][x]      # noqa: E731
    # Edges run with the figure on their right hand: east on top, south on the right, west below, north on the left.
    start = {}
    for y in range(n):
        for x in range(n):
            if c[y][x]:
                if not on(x, y - 1):
                    start.setdefault((x, y), []).append((1, 0))
                if not on(x + 1, y):
                    start.setdefault((x + 1, y), []).append((0, 1))
                if not on(x, y + 1):
                    start.setdefault((x + 1, y + 1), []).append((-1, 0))
                if not on(x - 1, y):
                    start.setdefault((x, y + 1), []).append((0, -1))
    out = []
    for y in range(n + 1):
        for x in range(n + 1):
            while (1, 0) in start.get((x, y), []):
                start[(x, y)].remove((1, 0))
                loop, p, d = [], (x + 1, y), (1, 0)
                run = 1
                while True:
                    ways = start.get(p, [])
                    right = (-d[1], d[0])
                    if p == (x, y) and (1, 0) not in ways and not ways:
                        loop.append((run, d))
                        break
                    turn = right if right in ways else d if d in ways else (d[1], -d[0])
                    if turn not in ways:
                        loop.append((run, d))
                        break
                    ways.remove(turn)
                    if turn == d:
                        run += 1
                    else:
                        loop.append((run, d))
                        run, d = 1, turn
                    p = (p[0] + turn[0], p[1] + turn[1])
                if len(loop) > 1 and loop[0][1] == loop[-1][1]:      # the walk began in the middle of a side
                    loop[0] = (loop[0][0] + loop[-1][0], loop[0][1])
                    x0 = x - loop.pop()[0]
                else:
                    x0 = x
                s = [f"M{2 * x0 + 1} {2 * y}"]
                for i, (length, (dx, dy)) in enumerate(loop):
                    if length > 1:
                        s.append(f"{'h' if dx else 'v'}{2 * (length - 1) * (dx or dy)}")
                    ex, ey = loop[(i + 1) % len(loop)][1]
                    s.append(f"q{dx} {dy} {dx + ex} {dy + ey}".replace(" -", "-"))
                out.append("".join(s) + "z")
    return "".join(out)


def swatch(root: str | None, label: str = "", dyed: bool = True, cls: str = "swatch") -> str:
    """An inline SVG of the cloth. Without a fingerprint it is plain: nothing has been woven yet."""
    fig, ground = (FIGURE, GROUND) if dyed and root else (UNDYED_GROUND, UNDYED)
    name = f'role="img" aria-label="{label}"' if label else 'aria-hidden="true"'
    body = f'<path fill="{fig}" d="{outline(root)}"/>' if root else ""
    return f'<svg class="{cls}" viewBox="0 0 64 64" {name}><path fill="{ground}" d="M0 0h64v64H0z"/>{body}</svg>'


def threads(rows: int, warp: int = 852) -> tuple[int, int, int]:
    """How a table of so many rows fills a cloth of 852 threads: full picks, and what is left on the last one."""
    return warp, rows // warp, rows % warp

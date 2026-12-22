"""Reference miner: seal a forecast table every week, reveal only decided items.

    python -I -m clearance.miner.run --data DIR --netuid N --genesis-week W \
        --wallet NAME --hotkey NAME --mirror-url URL --mirror-dir DIR [--forecaster r0] [--apply] [--once]

Every poll:
  1. fetch newly published gazette issues into the shared archive (clearance.archive)
  2. seal: for the newest issue w (>= genesis) not yet sealed and before its deadline (Saturday 03:00
     UTC after w), fit the forecaster on the archive as of w, build the table on the canonical queue Q_w,
     keep it on disk, and commit its root, size and queue hash on chain (channel w % 16)
  3. reveal: for every issue n after genesis whose drand beacon is out and that has no reveal file yet,
     draw each decided item's scored week, take that week's leaf and Merkle proof, and write
     <mirror-dir>/reveals/<n>.jsonl.gz; then run --publish-cmd (for example a git push), so validators
     can fetch <mirror-url>/reveals/<n>.jsonl.gz before the deadline
Nothing about an undecided application is ever revealed, so reveals are worthless to copiers.
Without --apply the commitment is printed, not signed.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor

from .. import archive
from ..chain import Chain, drand_randomness
from ..protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at
from ..rpi.queue import QueueIndex, load_items
from .forecast import BaseRateForecaster, NoConflictForecaster, R0Forecaster
from .table import Table, reveals_for_issue, write_reveals

DAY = 86400
QUEUE_COLS = ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"]
BEACON_SLACK = 120          # seconds after the beacon round before asking drand for it


def plain(x):
    """JSON fallback for forecaster statistics: numpy scalars and arrays by value, anything else as text.
    A seal is recorded right after it is committed on chain, so saving it must never fail on a type."""
    return x.tolist() if hasattr(x, "tolist") else str(x)


def make_forecaster(name: str):
    """A built-in forecaster by name, or your own as "path/to/file.py:ClassName" (docs/MINER.md)."""
    if ".py:" in name:
        import importlib.util
        path, cls = name.rsplit(":", 1)
        spec = importlib.util.spec_from_file_location("custom_forecaster", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return getattr(mod, cls)()
    if name == "base":
        return BaseRateForecaster()
    if name == "r0":
        return R0Forecaster()
    if name == "none":
        return NoConflictForecaster()
    if name == "r1":
        from .forecast_r1 import R1Forecaster
        return R1Forecaster()
    raise SystemExit(f"unknown forecaster {name!r}")


def hotkey_address(wallet: str, required: bool) -> str:
    """ss58 address of a "coldkey/hotkey" wallet's hotkey: table roots are bound to it. A dry run may name a
    wallet that does not exist, and binds to the name instead."""
    try:
        import bittensor as bt
        return bt.Wallet(wallet).hotkey.ss58_address
    except Exception:
        if required:
            raise
        return wallet


def in_child(fn, *args):
    """fn(*args) in a fresh process. Fitting needs 7 to 10 GB, and a long-running process would keep several
    of them between weeks; a child gives everything back when it exits, and nothing it caches goes stale."""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as ex:
        return ex.submit(fn, *args).result()


def build_table(data: str, forecaster: str, w: int, path: str, mirror_url: str, hotkey: str) -> tuple:
    """Fit on the archive as of w, write the full table to `path`; (commitment, facts for the log)."""
    tables = os.path.join(data, "tables")
    q = QueueIndex(load_items(tables, QUEUE_COLS)).queue(w)
    f = make_forecaster(forecaster)
    f.fit(tables, w)
    default_p, overrides = f.forecast(q)
    table = Table.build_fast(w, q, default_p, overrides)
    table.save(path)
    return table.commitment(mirror_url, hotkey), {"table_root": table.root.hex(), "default_p": default_p, "overrides": len(overrides), "forecaster": f.name,
                                          "fit": getattr(f, "fit_stats", None) or getattr(f, "stats", None)}


def build_reveals(data: str, tdir: str, n: int, rnd: str, genesis: int, path: str) -> dict:
    """Write the reveal file of issue n from the sealed tables kept in tdir."""
    items = load_items(os.path.join(data, "tables"), ["p", "pub_n", "merit_n"])
    dec = items[items.merit_n == n]
    decided = list(zip(dec.pid.astype(int).tolist(), dec.pub_n.astype(int).tolist()))
    del items
    tables = {}
    for w in range(max(genesis, n - H_WEEKS), n):
        p = os.path.join(tdir, f"{w}.jsonl.gz")
        if os.path.exists(p):
            tables[w] = Table.load(p)
    recs = reveals_for_issue(n, decided, rnd, tables, genesis=genesis)
    write_reveals(path, recs)
    return {"decided": len(decided), "revealed": len(recs), "weeks_held": sorted(tables)}


class Miner:
    def __init__(self, a):
        self.a = a
        self.D = a.data
        self.mdir = os.path.join(self.D, "miner", a.hotkey)
        self.tdir = os.path.join(self.mdir, "tables")
        os.makedirs(self.tdir, exist_ok=True)
        self.chain = Chain(a.network, a.netuid, dry_run=not a.apply)
        self.wallet = f"{a.wallet}/{a.hotkey}"
        self.hotkey_ss58 = hotkey_address(self.wallet, a.apply)
        self.sp = os.path.join(self.mdir, "state.json")
        self.st = json.load(open(self.sp)) if os.path.exists(self.sp) else {"sealed": {}, "revealed": {}}
        self.shift = int(a.deadline_shift_days * DAY)

    def save(self) -> None:
        with open(self.sp + ".tmp", "w") as f:
            json.dump(self.st, f, indent=1, sort_keys=True, default=plain)
        os.replace(self.sp + ".tmp", self.sp)

    def deadline(self, date: str) -> int:
        return archive.deadline_ts(date) + self.shift

    def log(self, **kw) -> None:
        print(json.dumps(kw, default=str), flush=True)

    # ------------------------------------------------------------------ seal
    def seal(self, w: int) -> dict:
        t0 = time.time()
        # the archive lock is held while fitting: no rebuild under the fit, and miners sharing the archive
        # on one machine take turns instead of both needing their peak memory at once
        with archive.consistent(self.D):
            c, facts = in_child(build_table, self.D, self.a.forecaster, w,
                                os.path.join(self.tdir, f"{w}.jsonl.gz"), self.a.mirror_url,
                                self.hotkey_ss58)
        tx = self.chain.commit_table(self.wallet, c, max_burn_tao=self.a.max_burn_tao)
        ok = bool(getattr(tx, "success", False)) or (isinstance(tx, dict) and tx.get("dry_run"))
        rec = {"root": c.root.hex(), "n": c.n, "queue_hash": c.queue_hash.hex(), **facts,
               "seconds": round(time.time() - t0, 1), "committed": ok, "tx": repr(tx)[:300],
               "dry_run": not self.a.apply}
        if ok and self.a.apply:
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="seal", week=w, **rec)
        return rec

    # ------------------------------------------------------------------ reveal
    def reveal(self, n: int) -> dict:
        rnd_round = quicknet_round_at(beacon_time_for_issue(self.dates[n]))
        rnd = drand_randomness(rnd_round)
        path = os.path.join(self.a.mirror_dir, "reveals", f"{n}.jsonl.gz")
        with archive.consistent(self.D):
            facts = in_child(build_reveals, self.D, self.tdir, n, rnd, self.a.genesis_week, path)
        pub = None
        if self.a.publish_cmd:
            pub = subprocess.run(self.a.publish_cmd, shell=True, capture_output=True, text=True, timeout=600)
            pub = {"code": pub.returncode, "out": (pub.stdout + pub.stderr)[-400:]}
        rec = {"drand_round": rnd_round, **facts, "file": path, "publish": pub}
        if pub is None or pub["code"] == 0:      # a failed publish is retried at the next poll
            self.st["revealed"][str(n)] = rec
            self.save()
        self.log(event="reveal", issue=n, **rec)
        return rec

    # ------------------------------------------------------------------ loop
    @staticmethod
    def fetch_pack(url: str, data: str) -> list[int]:
        from ..starter import fetch
        return fetch(url, data)

    def refresh(self) -> bool:
        """Fetch new gazette issues and load the issue dates; False while the archive is incomplete."""
        try:
            pack = getattr(self.a, "pack_url", "")
            new = self.fetch_pack(pack, self.D) if pack else archive.update(self.D)
        except Exception as e:             # INPI unreachable: keep working from the archive we have
            new = []
            self.log(event="archive_update_failed", error=f"{type(e).__name__}: {e}"[:400])
        if new:
            self.log(event="archive", new_issues=new)
        try:
            with archive.consistent(self.D):
                self.dates = archive.issue_dates(self.D)
        except archive.ArchiveIncomplete as e:      # an interrupted rebuild: the next poll finishes it
            self.log(event="archive_incomplete", error=str(e))
            return False
        return True

    def poll(self) -> None:
        a = self.a
        if not self.refresh():
            return
        now = time.time()
        latest = int(self.dates.index.max())
        need_seal = (latest >= a.genesis_week and str(latest) not in self.st["sealed"]
                     and now < self.deadline(self.dates[latest]))
        # seal first (the deadline-critical step); a failure in one step does not stop the others,
        # and anything not recorded as done is retried at the next poll
        if need_seal:
            try:
                self.seal(latest)
            except Exception as e:
                self.log(event="seal_failed", week=latest, error=f"{type(e).__name__}: {e}"[:400])
        elif latest >= a.genesis_week and str(latest) not in self.st["sealed"]:
            self.log(event="missed", week=latest, deadline=self.deadline(self.dates[latest]))
        self.reveal_due(now)

    def reveal_due(self, now: float) -> None:
        """Reveal every issue whose beacon is out and that has no reveal file yet."""
        for n in sorted(int(n) for n in self.dates.index):
            if (n <= self.a.genesis_week or str(n) in self.st["revealed"]
                    or now < beacon_time_for_issue(self.dates[n]) + BEACON_SLACK):
                continue
            try:
                self.reveal(n)
            except Exception as e:
                self.log(event="reveal_failed", issue=n, error=f"{type(e).__name__}: {e}"[:400])


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--genesis-week", type=int, required=True)
    ap.add_argument("--forecaster", default="r0", help='base, none, r0, r1, or "path/to/file.py:ClassName"')
    ap.add_argument("--pack-url", default="", help="follow a published starter pack instead of building the archive")
    ap.add_argument("--mirror-url", required=True, help="public base URL validators fetch reveals from")
    ap.add_argument("--mirror-dir", required=True, help="local directory published at --mirror-url")
    ap.add_argument("--publish-cmd", default="", help="shell command run after each reveal file is written")
    ap.add_argument("--max-burn-tao", type=float, default=0.0, help="cap on a channel commitment burn")
    ap.add_argument("--apply", action="store_true", help="sign and send commitments (default: dry run)")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poll-seconds", type=int, default=900)
    ap.add_argument("--deadline-shift-days", type=float, default=0.0, help="local rehearsals only")
    return ap


def loop(m: Miner) -> None:
    a = m.a
    while True:
        try:
            m.poll()
        except Exception as e:             # chain or network trouble: log it and try again next poll
            if a.once:
                raise
            print(json.dumps({"poll": "failed", "error": f"{type(e).__name__}: {e}"[:600]}), flush=True)
        if a.once:
            break
        time.sleep(a.poll_seconds)


def main():
    loop(Miner(parser().parse_args()))


if __name__ == "__main__":
    main()

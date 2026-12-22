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
import contextlib
import fcntl
import json
import os
import subprocess
import time

import numpy as np
import pandas as pd

from .. import archive
from ..chain import Chain, drand_randomness
from ..protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at
from ..rpi.queue import QueueIndex, load_items
from .forecast import BaseRateForecaster, R0Forecaster
from .table import Table, reveals_for_issue, write_reveals

DAY = 86400
BEACON_SLACK = 120          # seconds after the beacon round before asking drand for it


@contextlib.contextmanager
def work_slot(data: str):
    """One seal or reveal pass at a time per data directory. Miners that share an archive on one machine
    (the reference R0 and R1) see a new issue at the same poll; fitting at once, with R1 alone peaking near
    9.5 GB, exhausted a 16 GB machine on 22 Dec 2026. The second miner now waits for the first."""
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, ".work.lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def plain(x):
    """JSON fallback for forecaster statistics: numpy scalars and arrays by value, anything else as text.
    A seal is recorded right after it is committed on chain, so saving it must never fail on a type."""
    return x.tolist() if hasattr(x, "tolist") else str(x)


def make_forecaster(name: str):
    if name == "base":
        return BaseRateForecaster()
    if name == "r0":
        return R0Forecaster()
    if name == "r1":
        from .forecast_r1 import R1Forecaster
        return R1Forecaster()
    raise SystemExit(f"unknown forecaster {name!r}")


class Miner:
    def __init__(self, a):
        self.a = a
        self.D = a.data
        self.mdir = os.path.join(self.D, "miner", a.hotkey)
        self.tdir = os.path.join(self.mdir, "tables")
        os.makedirs(self.tdir, exist_ok=True)
        self.chain = Chain(a.network, a.netuid, dry_run=not a.apply)
        self.wallet = f"{a.wallet}/{a.hotkey}"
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
    def seal(self, w: int, items: pd.DataFrame) -> dict:
        t0 = time.time()
        q = QueueIndex(items).queue(w)
        f = make_forecaster(self.a.forecaster)
        f.fit(os.path.join(self.D, "tables"), w)
        default_p, overrides = f.forecast(q)
        table = Table.build_fast(w, q, default_p, overrides)
        table.save(os.path.join(self.tdir, f"{w}.jsonl.gz"))
        c = table.commitment(self.a.mirror_url)
        tx = self.chain.commit_table(self.wallet, c, max_burn_tao=self.a.max_burn_tao)
        ok = bool(getattr(tx, "success", False)) or (isinstance(tx, dict) and tx.get("dry_run"))
        rec = {"root": c.root.hex(), "n": c.n, "queue_hash": c.queue_hash.hex(), "default_p": default_p,
               "overrides": len(overrides), "forecaster": f.name,
               "fit": getattr(f, "fit_stats", None) or getattr(f, "stats", None),
               "seconds": round(time.time() - t0, 1), "committed": ok, "tx": repr(tx)[:300],
               "dry_run": not self.a.apply}
        if ok and self.a.apply:
            self.st["sealed"][str(w)] = rec
            self.save()
        self.log(event="seal", week=w, **rec)
        return rec

    # ------------------------------------------------------------------ reveal
    def reveal(self, n: int, items: pd.DataFrame) -> dict:
        rnd_round = quicknet_round_at(beacon_time_for_issue(self.dates[n]))
        rnd = drand_randomness(rnd_round)
        dec = items[items.merit_n == n]
        decided = list(zip(dec.pid.astype(int).tolist(), dec.pub_n.astype(int).tolist()))
        lo = max(self.a.genesis_week, n - H_WEEKS)
        tables = {}
        for w in range(lo, n):
            p = os.path.join(self.tdir, f"{w}.jsonl.gz")
            if os.path.exists(p):
                tables[w] = Table.load(p)
        recs = reveals_for_issue(n, decided, rnd, tables, genesis=self.a.genesis_week)
        path = os.path.join(self.a.mirror_dir, "reveals", f"{n}.jsonl.gz")
        write_reveals(path, recs)
        pub = None
        if self.a.publish_cmd:
            pub = subprocess.run(self.a.publish_cmd, shell=True, capture_output=True, text=True, timeout=600)
            pub = {"code": pub.returncode, "out": (pub.stdout + pub.stderr)[-400:]}
        rec = {"drand_round": rnd_round, "decided": len(decided), "revealed": len(recs),
               "weeks_held": sorted(tables), "file": path, "publish": pub}
        if pub is None or pub["code"] == 0:      # a failed publish is retried at the next poll
            self.st["revealed"][str(n)] = rec
            self.save()
        self.log(event="reveal", issue=n, **rec)
        return rec

    # ------------------------------------------------------------------ loop
    def poll(self) -> None:
        a = self.a
        try:
            new = archive.update(self.D)
        except Exception as e:             # INPI unreachable: keep working from the archive we have
            new = []
            self.log(event="archive_update_failed", error=f"{type(e).__name__}: {e}"[:400])
        if new:
            self.log(event="archive", new_issues=new)
        with archive.locked(self.D):
            self.dates = archive.issue_dates(self.D)
            now = time.time()
            latest = int(self.dates.index.max())
            need_seal = (latest >= a.genesis_week and str(latest) not in self.st["sealed"]
                         and now < self.deadline(self.dates[latest]))
            need_reveal = [n for n in self.dates.index if n > a.genesis_week and str(n) not in self.st["revealed"]
                           and now >= beacon_time_for_issue(self.dates[n]) + BEACON_SLACK]
        if not need_seal and latest >= a.genesis_week and str(latest) not in self.st["sealed"]:
            self.log(event="missed", week=latest, deadline=self.deadline(self.dates[latest]))
        if not (need_seal or need_reveal):
            return
        # seal first (the deadline-critical step); a failure in one step does not stop the others,
        # and anything not recorded as done is retried at the next poll. The items are loaded only once
        # this miner holds the work slot, so a waiting miner holds no large data.
        with work_slot(self.D):
            with archive.locked(self.D):
                items = load_items(os.path.join(self.D, "tables"))
            if need_seal:
                try:
                    self.seal(latest, items)
                except Exception as e:
                    self.log(event="seal_failed", week=latest, error=f"{type(e).__name__}: {e}"[:400])
            for n in sorted(need_reveal):
                try:
                    self.reveal(int(n), items)
                except Exception as e:
                    self.log(event="reveal_failed", issue=int(n), error=f"{type(e).__name__}: {e}"[:400])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--genesis-week", type=int, required=True)
    ap.add_argument("--forecaster", default="r0", choices=["base", "r0", "r1"])
    ap.add_argument("--mirror-url", required=True, help="public base URL validators fetch reveals from")
    ap.add_argument("--mirror-dir", required=True, help="local directory published at --mirror-url")
    ap.add_argument("--publish-cmd", default="", help="shell command run after each reveal file is written")
    ap.add_argument("--max-burn-tao", type=float, default=0.0, help="cap on a channel commitment burn")
    ap.add_argument("--apply", action="store_true", help="sign and send commitments (default: dry run)")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poll-seconds", type=int, default=900)
    ap.add_argument("--deadline-shift-days", type=float, default=0.0, help="local rehearsals only")
    a = ap.parse_args()
    m = Miner(a)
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


if __name__ == "__main__":
    main()

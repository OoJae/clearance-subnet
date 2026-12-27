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
Forecasts for undecided applications are never revealed (what a proof does give away: clearance.miner.table).

DIR/miner/<hotkey>/tables/<w>.jsonl.gz is the table whose root the chain holds for week w. A table that was sent
but not confirmed waits beside it, named after its own root, until the chain shows whether it landed. One whose seal
was replaced by a run from another folder is set aside as <w>.jsonl.gz.replaced: it proves nothing any more.

Without --apply this is a dry run. It builds the newest week's table and prints the commitment, even after that
week's deadline, and says what --apply would do. It sends and publishes nothing, and leaves no table, reveal file
or record behind. With --once the exit status is 1 when a seal or a reveal that was due did not go through in time.
"""
from __future__ import annotations

import argparse
import contextlib
import glob
import gzip
import json
import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

from .. import archive
from ..chain import Chain, TableCommitment, drand_randomness
from ..protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at, scored_week
from ..protocol.merkle import bind_root
from ..rpi.queue import QueueIndex, load_items
from .forecast import BaseRateForecaster, NoConflictForecaster, R0Forecaster
from .table import Table, reveals_for_issue, write_reveals

DAY = 86400
QUEUE_COLS = ["p", "pub_n", "merit_n", "arch_n", "madri", "ap"]
BEACON_SLACK = 120          # seconds after the beacon round before asking drand for it
R1_NEEDS = ("r1 does not run on a starter pack: it reads two columns of items.parquet that a pack leaves out, the agent and "
            'the filing date. It needs the full gazette archive (docs/AUDIT.md, "Reproduce")')


class TooLate(Exception):
    """A table that was ready only after its deadline."""


def plain(x):
    """JSON fallback for forecaster statistics: numpy scalars and arrays by value, anything else as text.
    A seal is recorded right after it is committed on chain, so saving it must never fail on a type."""
    return x.tolist() if hasattr(x, "tolist") else str(x)


def why(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"[:400]


def when(ts: float) -> str:
    d = datetime.fromtimestamp(ts, tz=timezone.utc)
    return f"{d:%A} {d.day} {d:%B %Y}, {d:%H:%M} UTC"


def make_forecaster(name: str):
    """A built-in forecaster by name, or your own as "path/to/file.py:ClassName" (docs/MINER.md)."""
    if ".py:" in name:
        import importlib.util
        path, cls = name.rsplit(":", 1)
        folder, file = os.path.split(path := os.path.abspath(path))
        stem = file.removesuffix(".py")
        try:
            known = importlib.util.find_spec(stem)
            taken = known is not None and known.origin is not None and os.path.realpath(known.origin) != os.path.realpath(path)
        except (ImportError, ValueError):
            taken = True
        if taken:                            # a file may be called json.py, or like a library that is loaded later
            stem = "custom_forecaster"
        sys.path.append(folder)              # it may import files beside it, and so may processes that it starts
        spec = importlib.util.spec_from_file_location(stem, path)
        mod = sys.modules[stem] = importlib.util.module_from_spec(spec)      # dataclasses and pickle look there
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


def hotkey_address(wallet: str, required: bool, path: str | None = None) -> str:
    """ss58 address of a "coldkey/hotkey" wallet's hotkey: table roots are bound to it. A dry run may name a
    wallet that does not exist, and binds to the name instead."""
    try:
        import bittensor as bt
        return (bt.Wallet(wallet, path=path) if path else bt.Wallet(wallet)).hotkey.ss58_address
    except Exception:
        if required:
            raise
        return wallet


def in_child(fn, *args):
    """fn(*args) in a fresh process. Fitting needs 7 to 10 GB, and a long-running process would keep several
    of them between weeks; a child gives everything back when it exits, and nothing it caches goes stale."""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as ex:
        return ex.submit(readable, fn, *args).result()


def readable(fn, *args):
    """fn(*args). This process does not know the classes in a forecaster's file, so an error of its own comes as text."""
    try:
        return fn(*args)
    except SystemExit as e:                 # else a forecaster that calls sys.exit() ends the miner too, with status 0 and no word
        if str(e.code).startswith("unknown forecaster"):
            raise
        raise RuntimeError(f"it ended with sys.exit({e.code!r})") from None
    except Exception as e:
        if type(e).__module__ == "builtins" and {type(x) for x in e.args} <= {str, int, float}:
            raise
        raise RuntimeError(why(e)).with_traceback(e.__traceback__) from None


def fit_facts(f):
    """What a forecaster says about its fit, as plain JSON: for the log, and for state.json."""
    x = next((s for s in (getattr(f, "fit_stats", None), getattr(f, "stats", None)) if s is not None), None)
    try:
        return json.loads(json.dumps(x, default=plain))
    except (TypeError, ValueError):
        return str(x)[:1000]


def build_table(data: str, forecaster: str, w: int, path: str | None, mirror_url: str, hotkey: str) -> tuple:
    """Fit on the archive as of w, write the full table to `path` if there is one; (commitment, facts for the log)."""
    tables = os.path.join(data, "tables")
    q = QueueIndex(load_items(tables, QUEUE_COLS)).queue(w)
    f = make_forecaster(forecaster)
    f.fit(tables, w)
    default_p, overrides = f.forecast(q)
    table = Table.build_fast(w, q, default_p, overrides)
    if path:
        table.save(path)
    return table.commitment(mirror_url, hotkey), {"table_root": table.root.hex(), "default_p": default_p, "overrides": len(overrides), "forecaster": getattr(f, "name", type(f).__name__),
                                          "fit": fit_facts(f)}


def build_reveals(data: str, tdir: str, n: int, rnd: str, genesis: int, path: str | None) -> dict:
    """Write the reveal file of issue n to `path`, if there is one, from the sealed tables kept in tdir. Rows that the file
    has already and that these tables cannot give stay in it: a run from another folder may have made them."""
    items = load_items(os.path.join(data, "tables"), ["p", "pub_n", "merit_n"])
    dec = items[items.merit_n == n]
    decided = list(zip(dec.pid.astype(int).tolist(), dec.pub_n.astype(int).tolist()))
    del items
    tables = {}
    for w in range(max(genesis, n - H_WEEKS), n):
        p = os.path.join(tdir, f"{w}.jsonl.gz")
        if os.path.exists(p):
            try:
                tables[w] = Table.load(p)
            except Exception as e:
                raise RuntimeError(f"the table {p} is damaged ({why(e)}). Copy it here again, or move it away to reveal the rest") from None
    recs = reveals_for_issue(n, decided, rnd, tables, genesis=genesis)
    shown = {r["p"] for r in recs}
    if path:
        with contextlib.suppress(Exception), gzip.open(path, "rt") as f:
            recs += [r for r in map(json.loads, f) if r["p"] not in shown]
        if recs:                 # an empty file proves nothing, and may take the place of a full one from another computer
            write_reveals(path, recs)
        shown = {r["p"] for r in recs}
    drawn = {scored_week(pid, n, pub, rnd, genesis=genesis) for pid, pub in decided if f"{pid:09d}" not in shown}
    return {"decided": len(decided), "revealed": len(recs), "weeks_held": sorted(tables), "weeks_absent": sorted(drawn - {None} - tables.keys())}


class Miner:
    def __init__(self, a):
        self.a = a
        self.D = a.data
        self.mdir = os.path.join(self.D, "miner", a.hotkey)
        self.tdir = os.path.join(self.mdir, "tables")
        os.makedirs(self.tdir, exist_ok=True)
        self.chain = Chain(a.network, a.netuid, dry_run=not a.apply)
        self.wallet = f"{a.wallet}/{a.hotkey}"
        path = getattr(a, "wallet_path", None)
        self.chain.wallet_path = os.path.expanduser(path) if path else None
        self.hotkey_ss58 = hotkey_address(self.wallet, a.apply, self.chain.wallet_path)
        self.sp = os.path.join(self.mdir, "state.json")
        self.st = json.load(open(self.sp)) if os.path.exists(self.sp) else {"sealed": {}, "revealed": {}}
        self.shift = int(a.deadline_shift_days * DAY)
        self.built = None                   # the week a dry run has built already
        self.failed: list[str] = []         # what was due in this poll and did not go through, for --once

    @property
    def dry(self) -> bool:
        """A miner that does not really send its commitments must not publish, keep or record anything either."""
        return self.chain.dry_run

    def save(self) -> None:
        if self.dry:
            return
        with open(self.sp + ".tmp", "w") as f:
            json.dump(self.st, f, indent=1, sort_keys=True, default=plain)
        os.replace(self.sp + ".tmp", self.sp)

    def deadline(self, date: str) -> int:
        return archive.deadline_ts(date) + self.shift

    def log(self, **kw) -> None:
        print(json.dumps(kw, default=str), flush=True)

    # ------------------------------------------------------------------ what to tell the person who runs it
    def next_open(self) -> tuple[int, datetime, int]:
        """The first week after the newest issue here that can still be sealed: its number, the day its issue is
        published (INPI publishes every Tuesday) and its deadline."""
        n = int(self.dates.index.max())
        day = datetime.strptime(self.dates[n], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        day -= timedelta(days=(day.weekday() - 1) % 7)       # after a holiday it came on Wednesday; the next comes on Tuesday
        while True:
            n, day = n + 1, day + timedelta(days=7)
            end = self.deadline(f"{day:%Y-%m-%d}")
            if n >= self.a.genesis_week and time.time() < end:
                return n, day, end

    def next_week(self) -> str:
        n, day, end = self.next_open()
        if time.time() >= day.timestamp():
            return f"Week {n} is open until {when(end)}, but gazette issue {n} is not in the data here yet. Run this again later."
        pack = " and the new starter pack follows" if getattr(self.a, "pack_url", "") else ""
        return f"Week {n} opens on {day:%A} {day.day} {day:%B %Y}, when gazette issue {n} is published{pack}. It closes on {when(end)}."

    def outlook(self, w: int) -> str:
        """What --apply would do about week w now."""
        end = self.deadline(self.dates[w])
        if str(w) in self.st["sealed"]:
            return f"Week {w} is already sealed, so --apply would not seal it again. {self.next_week()}"
        if w < self.a.genesis_week:
            return f"Week {w} is before --genesis-week {self.a.genesis_week}, so --apply would not seal it. {self.next_week()}"
        if time.time() >= end:
            return f"The deadline for week {w} passed on {when(end)}, so --apply can no longer seal it. {self.next_week()}"
        return f"With --apply the commitment would be signed and sent. The deadline for week {w} is {when(end)}."

    def missed(self, w: int) -> str:
        return f"Week {w} was not sealed, and its deadline passed on {when(self.deadline(self.dates[w]))}. {self.next_week()}"

    def closing(self) -> str:
        """The last line of a real run with --once: what this week still needs, or when the next one starts."""
        n = int(self.dates.index.max())
        sealed = f"Week {n} is sealed. " if str(n) in self.st["sealed"] else ""
        weeks, done, end = range(max(self.a.genesis_week, n - H_WEEKS), n), self.st["revealed"].get(str(n)), self.deadline(self.dates[n])
        if done and done.get("sealed_elsewhere") == "unknown" and time.time() < end:
            return (f"{sealed}The chain did not say whether you sealed earlier weeks from another folder, so the reveals for issue {n} "
                    f"may lack some rows: run this again before {when(end)}.")
        lost = [] if done else self.elsewhere(weeks)
        if lost or not done and any(os.path.exists(self.table(w)) or self.unconfirmed(w) for w in weeks):
            draw = beacon_time_for_issue(self.dates[n]) + BEACON_SLACK
            return (f"{sealed}The reveals for issue {n} are still to come: run this again between {when(draw)} and "
                    f"{when(end)}, or they count as missing." + (f" Before that: {self.bring(lost)}" if lost else ""))
        waiting = time.time() >= self.next_open()[1].timestamp()      # for an issue that is due, but not here yet
        return f"{sealed}{'' if waiting else 'There is nothing else to do now. '}{self.next_week()}"

    def elsewhere(self, weeks) -> list[int] | None:
        """Those of `weeks` for which the chain holds a seal of ours and this folder no table. None: the chain does not answer."""
        with contextlib.suppress(Exception):
            return [w for w in weeks if not os.path.exists(self.table(w)) and not self.unconfirmed(w)
                    and self.chain.read_table_commitment(self.hotkey_ss58, w)]
        return None

    def replaced(self, w: int) -> bool:
        """Whether the chain holds another seal of ours for week w than that of the table here: a later run from another folder made it."""
        with contextlib.suppress(Exception):               # no table here, or the chain does not answer
            with gzip.open(self.table(w), "rt") as f:
                root = bytes.fromhex(json.loads(f.readline())["root"])
            c = self.chain.read_table_commitment(self.hotkey_ss58, w)
            return c is not None and c.root not in (root, bind_root(root, self.hotkey_ss58))
        return False

    def bring(self, weeks: list[int]) -> str:
        return (f"your seals of weeks {weeks} were made from another folder. Copy the tables of those weeks from there into "
                f"{self.tdir}, and replace no file that is here.")

    # ------------------------------------------------------------------ seal
    def due(self, w: int) -> bool:
        """Whether week w still has to be sealed. A dry run takes the newest week once, open or not: trying the miner
        should not have to wait for an open week."""
        if self.dry:
            return self.built != w
        return w >= self.a.genesis_week and str(w) not in self.st["sealed"] and not self.adopt(w)

    def table(self, w: int) -> str:
        return os.path.join(self.tdir, f"{w}.jsonl.gz")

    def unconfirmed(self, w: int) -> list[str]:
        return glob.glob(os.path.join(glob.escape(self.tdir), f"{w}.unconfirmed-*.jsonl.gz"))

    def settle(self, w: int) -> TableCommitment | None:
        """What the chain holds for week w, if its table is here. That table is then the sealed one."""
        sent, kept = self.unconfirmed(w), self.table(w)
        c = self.chain.read_table_commitment(self.hotkey_ss58, w) if sent or os.path.exists(kept) else None
        for p in sent:
            if c is not None and p.endswith(f"-{c.root.hex()[:16]}.jsonl.gz"):
                os.replace(p, kept)
            elif time.time() - os.path.getmtime(p) > DAY:      # a signed commitment can land for about half an hour
                os.remove(p)
        if c is None or not os.path.exists(kept):
            return None
        with gzip.open(kept, "rt") as f:
            root = json.loads(f.readline())["root"]
        return c if bind_root(bytes.fromhex(root), self.hotkey_ss58) == c.root else None

    def adopt(self, w: int) -> bool:
        """An earlier attempt at week w may be on chain without a record here: the connection broke, or the miner was
        stopped in between. It counts, and sealing again would replace it, perhaps after the deadline. Only a new
        mirror address needs a new commitment."""
        c = None
        with contextlib.suppress(Exception):                   # chain unreachable: go on as if nothing had been sent
            c = self.settle(w)
        if c is None or c.mirror != self.a.mirror_url:
            return False
        rec = {"root": c.root.hex(), "n": c.n, "queue_hash": c.queue_hash.hex(), "committed": True,
               "tx": f"found on chain, block {c.block}", "dry_run": False}
        self.record(w, rec, c.block)
        self.log(event="seal", week=w, **rec)
        return True

    def commit(self, w: int, build, arg, late: bool = False) -> tuple:
        """Build week w's table with build(data, arg, w, path, mirror_url, hotkey) and commit its root: (commitment,
        facts for the log, what the chain answered, whether it went through).

        Reveals are built from tables/<w>.jsonl.gz, so a table gets that name only once the chain holds its root. The
        call can fail without saying whether the commitment landed, and a second fit need not give the same table (a
        forecaster may be random), so every table that was sent waits under its own root until settle() has asked.

        After the deadline nothing is sent, except by the attacker that wants to be `late`: a late seal counts for nothing,
        and it would replace one that another run made in time."""
        new = None if self.dry else self.table(w) + ".new"
        # the archive lock is held while fitting: no rebuild under the fit, and miners sharing the archive
        # on one machine take turns instead of both needing their peak memory at once
        with archive.consistent(self.D):
            c, facts = in_child(build, self.D, arg, w, new, self.a.mirror_url, self.hotkey_ss58)
            self.chain._sub = None      # connect anew: a connection idle since last week's seal may have given up for good
            if new and not late and (time.time() >= self.deadline(self.dates[w]) or self.adopt(w)):
                os.remove(new)
                raise TooLate(f"while the table of week {w} was being built its deadline passed, or another run sealed the week: it was not sent")
            sent = os.path.join(self.tdir, f"{w}.unconfirmed-{c.root.hex()[:16]}.jsonl.gz")
            if new:
                os.replace(new, sent)
        tx = self.chain.commit_table(self.wallet, c, max_burn_tao=self.a.max_burn_tao)
        ok = self.landed(w, tx)
        if ok:
            with contextlib.suppress(FileNotFoundError):       # another run in this folder found it on chain, and has renamed it
                os.replace(sent, self.table(w))
        return c, facts, repr(tx)[:None if self.dry else 300], ok

    def landed(self, w: int, tx) -> bool:
        """Whether the chain confirmed the commitment of week w."""
        ok = bool(getattr(tx, "success", False))
        if not ok and not self.dry:
            self.failed.append(f"The seal of week {w} was not confirmed: {getattr(tx, 'message', '') or tx}")
        return ok

    def record(self, w: int, rec: dict, block: int | None = None) -> None:
        self.st["sealed"][str(w)] = rec
        self.save()
        made = time.time()
        if block is not None:
            with contextlib.suppress(Exception):               # a node may have forgotten the block
                made = self.chain.block_timestamp(block)
        if made >= self.deadline(self.dates[w]):
            self.failed.append(f"Week {w} is sealed, but its deadline passed before the chain confirmed it: it may not count.")

    def seal(self, w: int) -> dict:
        t0 = time.time()
        c, facts, tx, ok = self.commit(w, build_table, self.a.forecaster)
        rec = {"root": c.root.hex(), "n": c.n, "queue_hash": c.queue_hash.hex(), **facts,
               "seconds": round(time.time() - t0, 1), "committed": ok, "tx": tx, "dry_run": self.dry}
        if ok:
            self.record(w, rec)
        self.log(event="seal", week=w, **rec)
        if self.dry:
            self.built = w
            print(f"Dry run: the table for week {w} was built and its commitment is printed above. Nothing was sent, and "
                  f"the table was not kept. {self.outlook(w)}", flush=True)
            if self.hotkey_ss58 == self.wallet:
                print(f"The wallet {self.wallet} could not be read, so this root is bound to its name instead of its "
                      "hotkey. --apply needs the wallet.", flush=True)
        return rec

    # ------------------------------------------------------------------ reveal
    def reveal(self, n: int) -> dict:
        rnd_round = quicknet_round_at(beacon_time_for_issue(self.dates[n]))
        rnd = drand_randomness(rnd_round)
        path = os.path.join(self.a.mirror_dir, "reveals", f"{n}.jsonl.gz")
        weeks, away = range(max(self.a.genesis_week, n - H_WEEKS), n), []
        if not self.dry:
            for w in weeks:
                if self.unconfirmed(w):
                    self.settle(w)
                if self.replaced(w):                       # its rows prove nothing any more, and would take the place of good ones
                    os.replace(self.table(w), self.table(w) + ".replaced")
            away = self.elsewhere(weeks)
            if away != [] and self.a.publish_cmd:          # another computer may have published already: this brings its rows, and they are kept
                with contextlib.suppress(Exception):
                    subprocess.run(self.a.publish_cmd, shell=True, capture_output=True, timeout=600)
        with archive.consistent(self.D):
            facts = in_child(build_reveals, self.D, self.tdir, n, rnd, self.a.genesis_week, None if self.dry else path)
        pub = None
        if self.a.publish_cmd and not self.dry:
            pub = subprocess.run(self.a.publish_cmd, shell=True, capture_output=True, text=True, timeout=600)
            pub = {"code": pub.returncode, "out": (pub.stdout + pub.stderr)[-400:]}
        absent = facts.pop("weeks_absent")
        lost = "unknown" if away is None else [w for w in away if w in absent]
        rec = {"drand_round": rnd_round, **facts, "file": path, "publish": pub, **({"sealed_elsewhere": lost} if lost else {}),
               **({"dry_run": True} if self.dry else {})}
        if lost and away:
            self.failed.append(f"{'Only a part' if facts['revealed'] else 'Nothing'} was revealed for issue {n}: {self.bring(lost)} "
                               "Then run this again. What is not revealed counts as the worst case.")
        if pub is None or pub["code"] == 0:      # a failed publish is retried at the next poll, and so is one that may lack tables: see reveal_due
            self.st["revealed"][str(n)] = rec
            self.save()
            if not self.dry and facts["revealed"] and facts["weeks_held"] and time.time() >= self.deadline(self.dates[n]):
                self.failed.append(f"The reveals for issue {n} were published after its deadline, {when(self.deadline(self.dates[n]))}: "
                                   "they may count as missing.")
        else:
            self.failed.append(f"The reveals for issue {n} were not published: the publish command ended with code "
                               f"{pub['code']}. {pub['out'].strip()}")
        self.log(event="reveal", issue=n, **rec)
        if self.dry:
            print(f"Dry run: nothing was written or published. --apply would write {facts['revealed']} reveals for issue {n} "
                  f"to {path}" + (f" and then run: {self.a.publish_cmd}" if self.a.publish_cmd else ""), flush=True)
        return rec

    # ------------------------------------------------------------------ loop
    @staticmethod
    def fetch_pack(url: str, data: str) -> list[int]:
        from ..starter import fetch
        return fetch(url, data)

    def refresh(self) -> bool:
        """Fetch new gazette issues and load the issue dates; False while the archive is incomplete."""
        self.failed, err = [], ""
        try:
            pack = getattr(self.a, "pack_url", "")
            new = self.fetch_pack(pack, self.D) if pack else archive.update(self.D)
        except Exception as e:             # INPI unreachable: keep working from the archive we have
            new, err = [], why(e)
            self.log(event="archive_update_failed", error=err)
        if new:
            self.log(event="archive", new_issues=new)
        try:
            with archive.consistent(self.D):
                self.dates = archive.issue_dates(self.D)
        except archive.ArchiveIncomplete as e:      # an interrupted rebuild: the next poll finishes it
            self.log(event="archive_incomplete", error=str(e))
            self.failed.append(f"Nothing could be sealed or revealed: {e}")
            return False
        # An issue that is out but not here is a week that cannot be sealed. INPI's upload has always come before the
        # beacon; when the download failed, publication day is late enough to say so.
        _, day, _ = self.next_open()
        if not self.dry and time.time() - self.shift >= (day.timestamp() if err else beacon_time_for_issue(f"{day:%Y-%m-%d}")):
            self.failed.append(self.next_week() + (f" The download failed: {err}" if err else ""))
        return True

    def poll(self) -> None:
        if not self.refresh():
            return
        now = time.time()
        latest = int(self.dates.index.max())
        end = self.deadline(self.dates[latest])
        due = self.due(latest)
        # seal first (the deadline-critical step); a failure in one step does not stop the others,
        # and anything not recorded as done is retried at the next poll
        if due and (self.dry or now < end):
            try:
                self.seal(latest)
            except TooLate as e:
                self.log(event="seal_failed", week=latest, error=why(e))
                if str(latest) not in self.st["sealed"] and not self.adopt(latest):
                    self.failed.append(self.missed(latest))
            except Exception as e:
                self.log(event="seal_failed", week=latest, error=why(e))
                sent = not self.dry and (self.unconfirmed(latest) or os.path.exists(self.table(latest)))
                self.failed.append((f"The seal of week {latest} was not confirmed" if sent else
                                    f"The table for week {latest} was not built, and nothing was sent") + f": {why(e)}")
        elif due:
            self.log(event="missed", week=latest, deadline=end)
            self.failed.append(self.missed(latest))
        self.reveal_due(now)

    def reveal_due(self, now: float) -> None:
        """Reveal every issue whose beacon is out and that has no reveal file yet. One that lacked tables of another folder, or
        whose chain did not answer, is tried again until its deadline."""
        for n in sorted(int(n) for n in self.dates.index):
            done = self.st["revealed"].get(str(n))
            if (n <= self.a.genesis_week or done and (not done.get("sealed_elsewhere") or now >= self.deadline(self.dates[n]))
                    or now < beacon_time_for_issue(self.dates[n]) + BEACON_SLACK):
                continue
            try:
                self.reveal(n)
            except Exception as e:
                self.log(event="reveal_failed", issue=n, error=why(e))
                self.failed.append(f"The reveals for issue {n} did not go through: {why(e)}")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--wallet-path", help="folder that holds the wallets (default: ~/.bittensor/wallets)")
    ap.add_argument("--genesis-week", type=int, required=True)
    ap.add_argument("--forecaster", default="r0", help='base, none, r0, r1 (full archive only), or "path/to/file.py:ClassName"')
    ap.add_argument("--pack-url", default="", help="follow a published starter pack instead of building the archive")
    ap.add_argument("--mirror-url", required=True, help="public base URL validators fetch reveals from")
    ap.add_argument("--mirror-dir", required=True, help="local directory published at --mirror-url")
    ap.add_argument("--publish-cmd", default="", help="shell command that publishes --mirror-dir. It can run more than once per issue, and must end with 0 when nothing is new")
    ap.add_argument("--max-burn-tao", type=float, default=0.0, help="cap on a channel commitment burn")
    ap.add_argument("--apply", action="store_true", help="sign and send commitments, publish reveals (default: dry run)")
    ap.add_argument("--once", action="store_true", help="one poll; exit status 1 if a due seal or reveal did not go through in time")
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
            if m.failed:
                sys.exit("\n- ".join(["Not done.", *m.failed]))
            if not m.dry:
                print(m.closing(), flush=True)
            break
        time.sleep(a.poll_seconds)


def main():
    a = parser().parse_args()
    if a.forecaster == "r1" and a.pack_url:
        sys.exit(R1_NEEDS)
    loop(Miner(a))


if __name__ == "__main__":
    main()

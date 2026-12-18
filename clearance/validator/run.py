"""Weekly validator cycle against the live gazette and chain (first draft; chain paths untested until
testnet registration).

    python -I -m clearance.validator.run --data DIR --netuid N [--network test]
                                         [--wallet NAME --hotkey NAME] [--apply]

For each newly published gazette issue N:
  1. download RM<N>.zip, test it, and pin its SHA-256 on first fetch (INPI sometimes re-uploads a zip
     after publication; only the first-seen bytes are ever scored)
  2. parse it and rebuild the archive tables and items (clearance.rpi)
  3. take the scored items: eligible applications whose first merit decision is in N
  4. fetch the drand quicknet beacon for N, and draw each item's scored week
  5. for every miner hotkey, read its channel commitments for the drawn weeks, check each was made before
     its sealing deadline (Saturday 03:00 UTC after the week's issue), fetch <mirror>/reveals/<N>.jsonl.gz
  6. score with the gates (clearance.validator.scoring), update the crown state, compute weights
  7. set weights (only with --apply; dry run otherwise), and archive every input for `verify`
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import pickle
import subprocess
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..chain import Chain, drand_randomness
from ..protocol.horizon import H_WEEKS, beacon_time_for_issue, quicknet_round_at
from ..rpi.parse import parse_zip
from ..rpi.queue import QueueIndex, load_items, scored_items
from .scoring import MinerInputs, score_issue
from .state import CrownState

RPI_URL = "https://revistas.inpi.gov.br/txt/RM{n}.zip"
UA = "Mozilla/5.0 (research-client)"
MAX_ZIP = 64 << 20
MAX_REVEALS = 64 << 20


def _get(url: str, limit: int, timeout: float = 60.0) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                return None
            data = r.read(limit + 1)
            return data if len(data) <= limit else None
    except Exception:
        return None


def fetch_issue(n: int, zipdir: str, manifest: dict) -> str | None:
    path = os.path.join(zipdir, f"RM{n}.zip")
    if os.path.exists(path):
        return path
    data = _get(RPI_URL.format(n=n), MAX_ZIP)
    if not data:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.testzip() is not None:
                return None
    except zipfile.BadZipFile:
        return None
    sha = hashlib.sha256(data).hexdigest()
    pinned = manifest.get(str(n))
    if pinned and pinned != sha:
        print(f"RM{n}: re-uploaded zip differs from the pinned first fetch; keeping the pinned bytes", flush=True)
        return None
    os.makedirs(zipdir, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    manifest[str(n)] = sha
    return path


def rebuild(data: str) -> None:
    py = sys.executable
    parsed, tables = os.path.join(data, "parsed"), os.path.join(data, "tables")
    subprocess.run([py, "-I", "-m", "clearance.rpi.tables", parsed, tables], check=True)
    subprocess.run([py, "-I", "-m", "clearance.rpi.items", tables], check=True)


def deadline_ts(issue_date: str) -> int:
    """Sealing deadline for the table built on the issue of Tuesday `issue_date`: Saturday 03:00 UTC."""
    d = datetime.strptime(issue_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int((d + timedelta(days=4, hours=3)).timestamp())


def fetch_reveals(mirror: str, n: int) -> dict:
    raw = _get(f"{mirror.rstrip('/')}/reveals/{n}.jsonl.gz", MAX_REVEALS)
    out = {}
    if not raw:
        return out
    try:
        text = gzip.decompress(raw)[: 4 * MAX_REVEALS].decode("utf-8", "replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            r = json.loads(line)
            out[(int(r["p"]), int(r["w"]))] = r
        except (ValueError, KeyError, TypeError):
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--network", default="test")
    ap.add_argument("--wallet", default="default")
    ap.add_argument("--hotkey", default="default")
    ap.add_argument("--owner-hotkeys", default="", help="comma-separated hotkeys that never receive weight")
    ap.add_argument("--burn-uid", type=int, default=0)
    ap.add_argument("--apply", action="store_true", help="actually set weights (default: dry run)")
    ap.add_argument("--start-issue", type=int, default=None,
                    help="first issue to score when the archive is new (the archive must already hold all earlier issues)")
    a = ap.parse_args()
    D = a.data
    zipdir, parsed = os.path.join(D, "zip"), os.path.join(D, "parsed")
    man_path, state_path = os.path.join(D, "manifest.json"), os.path.join(D, "state.pkl")
    manifest = json.load(open(man_path)) if os.path.exists(man_path) else {}
    chain = Chain(a.network, a.netuid, dry_run=not a.apply)
    owners = {h for h in a.owner_hotkeys.split(",") if h}
    if os.path.exists(state_path):
        state = pickle.load(open(state_path, "rb"))
    else:
        state = CrownState(head=next(iter(owners), "owner"), owner_hotkeys=owners)
    if manifest:
        n = max(int(k) for k in manifest) + 1
    elif a.start_issue:
        n = a.start_issue
    else:
        sys.exit("new archive: bootstrap it with the audit fetch/parse scripts and pass --start-issue")
    while True:
        z = fetch_issue(n, zipdir, manifest)
        if z is None:
            break
        json.dump(manifest, open(man_path, "w"), indent=0)
        parse_zip((z, parsed, False))
        rebuild(D)
        items = load_items(os.path.join(D, "tables"))
        qi = QueueIndex(items)
        scored = scored_items(items, n)
        iss = pd.read_parquet(os.path.join(D, "tables", "issues.parquet")).set_index("n").date
        rnd_round = quicknet_round_at(beacon_time_for_issue(str(iss[n])[:10]))
        rnd = drand_randomness(rnd_round)
        uid_of = chain.hotkeys()
        miners = []
        for hk in uid_of:
            commits, on_time, reveals = {}, {}, {}
            for w in range(n - H_WEEKS, n):
                c = chain.read_table_commitment(hk, w)
                if c is None or w not in iss.index:
                    continue
                commits[w] = c
                on_time[w] = c.block is not None and chain.block_timestamp(c.block) < deadline_ts(str(iss[w])[:10])
                if on_time[w]:
                    state.register_commit(hk, w)
            mirrors = {c.mirror for c in commits.values()}
            for m in mirrors:
                reveals.update(fetch_reveals(m, n))
            miners.append(MinerInputs(hk, commits, on_time, reveals))
        res = score_issue(n, scored, qi, rnd, miners)
        meta = {int(r.pid): (r.agent, r.applicant, r.nice1) for r in scored.itertuples()}
        looks = state.on_issue(n, res, meta, rnd, list(uid_of))
        uids, wts, sh = state.weights(n, uid_of, a.burn_uid)
        print(json.dumps({"issue": n, "drand_round": rnd_round, "scored": len(scored), "head": state.head,
                          "uids": uids, "weights": wts, "looks": looks}, default=str), flush=True)
        print(chain.set_weights(a.wallet, a.hotkey, uids, wts), flush=True)
        os.makedirs(os.path.join(D, "archive"), exist_ok=True)
        with open(os.path.join(D, "archive", f"issue{n}.json"), "w") as f:
            json.dump({"issue": n, "drand_round": rnd_round, "randomness": rnd,
                       "commitments": {m.hotkey: {w: [c.week, c.root.hex(), c.n, c.queue_hash.hex(), c.mirror, c.block]
                                                  for w, c in m.commitments.items()} for m in miners},
                       "on_time": {m.hotkey: m.on_time for m in miners},
                       "weights": {"uids": uids, "weights": wts}}, f, default=str)
        pickle.dump(state, open(state_path, "wb"))
        n += 1


if __name__ == "__main__":
    main()

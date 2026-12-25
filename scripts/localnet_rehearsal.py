"""Rehearse a full Clearance cycle on a private local subtensor built from the testnet branch.

    # a dev node with fast blocks, //Alice funded and sudo: docs/TESTNET.md, "Rehearsal on a local chain"
    python -I scripts/localnet_rehearsal.py --data DATA_DIR --work WORK_DIR [--genesis 2915 --last 2919]

Throwaway dev keys only (//Alice and hotkeys derived from //Clearance/...). Nothing touches testnet or
mainnet. DATA_DIR is a live archive (scripts/bootstrap_archive.py); WORK_DIR receives the rehearsal's
own miner and validator state and the reveal mirror.

  A. chain   register a subnet owned by //Alice whose owner hotkey is the validator (Yuma lets the owner
             set weights before any validator permit exists), switch off timelocked weights (a local
             chain has no drand feed), register two miners. The owner's hotkey seals R0 tables as the
             starting head; miner1 runs --challenger (default base), miner2 the base rate
  B. cycle   replay past gazette weeks with the real miner and validator code: every miner seals one
             table per week genesis..last-1 (fitted as of that week) and commits it on chain; then for
             each decision issue genesis+1..last every miner publishes reveals to a local HTTP mirror
             and the validator reads commitments and block times from the chain, fetches and verifies
             the reveals, scores, runs the crown test and sets weights, which are read back from chain.
Deadlines are shifted so commitments made today count as on time for past weeks; the shift is printed.
Each step prints one JSON line; the script stops at the first failure.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import bittensor as bt
from bittensor.sp_core import Keypair

from clearance import archive
from clearance.chain import Chain
from clearance.miner.run import Miner
from clearance.rpi.queue import load_items
from clearance.validator.run import Validator

DAY = 86400


def keyed(cold, hot):
    return SimpleNamespace(coldkey=cold, coldkeypub=cold, hotkey=hot)


def emit(**kw):
    print(json.dumps(kw, default=str)[:4000], flush=True)


def step(name, fn):
    t = time.time()
    try:
        r = fn()
    except Exception as e:
        emit(step=name, ok=False, error=f"{type(e).__name__}: {e}"[:1500])
        raise SystemExit(1)
    emit(step=name, ok=True, s=round(time.time() - t, 1), result=repr(r)[:500])
    return r


def ok(res):
    rf = getattr(res, "raise_for_failure", None)
    return rf() if rf else res


def retry(fn, needle: str, tries: int = 60, wait: float = 1.0):
    """Retry while the chain refuses with a message containing `needle` (a timing window)."""
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            if needle not in str(e) or i == tries - 1:
                raise
            time.sleep(wait)


def registered_netuid(res) -> int:
    import re
    for ev in getattr(res, "events", None) or []:
        if not isinstance(ev, dict):
            continue
        e = ev.get("event", ev)
        if "NetworkAdded" in (ev.get("event_id"), e.get("event_id")):
            attrs = ev.get("attributes") or e.get("attributes")
            if isinstance(attrs, (list, tuple)) and attrs:
                return int(attrs[0])
            if isinstance(attrs, dict):
                for k in ("netuid", "0"):
                    if k in attrs:
                        return int(attrs[k])
    m = re.search(r"Subnet (\d+) registered", getattr(res, "message", "") or "")
    if m:
        return int(m.group(1))
    raise RuntimeError(f"no netuid in {res!r}"[:500])


def setup_chain(sub, network, alice, hk, netuid):
    owner = keyed(alice, hk["validator"])
    if netuid is None:
        res = step("register_subnet", lambda: ok(sub.execute(
            bt.RegisterSubnet(hotkey_ss58=hk["validator"].ss58_address), owner)))
        netuid = registered_netuid(res)
        emit(netuid=netuid)
    def start():
        try:
            return retry(lambda: ok(sub.execute(bt.StartCall(netuid=netuid), owner)), "StartCallNotReady", tries=120)
        except Exception as e:
            if "FirstEmissionBlockNumber" in str(e):
                return "already started"
            raise
    step("start_call", start)
    if network == "local":
        # fast-runtime tempo (10) equals the default admin freeze window (10 blocks), so owner
        # hyperparameter calls are refused almost always; //Alice is sudo on a dev chain
        from bittensor._generated import calls as C
        step("shrink_admin_freeze_window_local", lambda: ok(sub.submit_call(
            C.Sudo.sudo(call=sub.compose(C.AdminUtils.sudo_set_admin_freeze_window(window=1))),
            keyed(alice, alice))))
    hp = sub.read("subnet_hyperparameters", netuid=netuid)
    if (hp.get("commit_reveal_weights_enabled") if isinstance(hp, dict) else hp.commit_reveal_weights_enabled):
        step("disable_timelocked_weights", lambda: retry(lambda: ok(sub.execute(
            bt.SetHyperparameter(netuid=netuid, name="commit_reveal_weights_enabled", value=False), owner)),
            "protected weights window"))
    chain = Chain(network, netuid, dry_run=False)
    uid_of = chain.hotkeys()
    for r in ("validator", "miner1", "miner2"):
        if hk[r].ss58_address not in uid_of:
            step(f"burned_register_{r}", lambda r=r: ok(sub.execute(
                bt.BurnedRegister(netuid=netuid, hotkey_ss58=hk[r].ss58_address), keyed(alice, hk[r]))))
    uid_of = step("metagraph", chain.hotkeys)
    return netuid, uid_of


def work_archive(data: str, work: str) -> str:
    """A rehearsal data dir that reads the live archive without writing to it."""
    d = os.path.join(work, "data")
    os.makedirs(d, exist_ok=True)
    for name in ("zip", "parsed", "parsed_txt", "tables"):
        t = os.path.join(d, name)
        if not os.path.exists(t):
            os.symlink(os.path.realpath(os.path.join(data, name)), t)
    shutil.copy(os.path.join(data, "manifest.json"), os.path.join(d, "manifest.json"))
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="live archive dir")
    ap.add_argument("--work", required=True, help="rehearsal state dir (created)")
    ap.add_argument("--genesis", type=int, default=2915)
    ap.add_argument("--last", type=int, default=2919, help="last decision issue to score")
    ap.add_argument("--network", default="local")
    ap.add_argument("--netuid", type=int, default=None, help="reuse a subnet from an earlier run")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--challenger", default="base", help="miner1's forecaster (base, r0, r1); miner2 runs base")
    a = ap.parse_args()

    sub = bt.Subtensor(a.network)
    alice = Keypair.create_from_uri("//Alice")
    hk = {r: Keypair.create_from_uri(f"//Clearance/{r}") for r in ("validator", "miner1", "miner2")}
    emit(block=sub.block, subnet_cost=sub.read("subnet_registration_cost"), owner_coldkey=alice.ss58_address,
         hotkeys={r: k.ss58_address for r, k in hk.items()})

    # ---------------------------------------------------------------- A. chain
    netuid, uid_of = setup_chain(sub, a.network, alice, hk, a.netuid)

    # ---------------------------------------------------------------- B. weekly cycle
    D = work_archive(a.data, a.work)
    mirror = os.path.join(a.work, "mirror")
    os.makedirs(mirror, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-I", "-m", "http.server", str(a.port), "--bind", "127.0.0.1",
                            "--directory", mirror], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        dates = archive.issue_dates(D)
        shift = math.ceil((time.time() - archive.deadline_ts(dates[a.genesis])) / DAY) + 2
        emit(deadline_shift_days=shift, genesis=a.genesis, last=a.last,
             note="every deadline moved later by this many days, so today's commitments count as on time")
        items = step("load_items", lambda: load_items(os.path.join(D, "tables")))

        miners = {}
        # the owner's validator hotkey runs the R0 baseline as the starting head (scored, gets no miner weight)
        for role, fc in (("validator", "r0"), ("miner1", a.challenger), ("miner2", "base")):
            ns = argparse.Namespace(data=D, netuid=netuid, network=a.network, wallet="dev", hotkey=role,
                                    genesis_week=a.genesis, forecaster=fc,
                                    mirror_url=f"http://127.0.0.1:{a.port}/{role}",
                                    mirror_dir=os.path.join(mirror, role), publish_cmd="", max_burn_tao=0.0,
                                    apply=False, once=True, poll_seconds=0, deadline_shift_days=shift)
            m = Miner(ns)                # apply=False: with it, the miner would look for a wallet on disk
            m.chain = Chain(a.network, netuid, dry_run=False)
            m.wallet, m.hotkey_ss58, m.dates = keyed(alice, hk[role]), hk[role].ss58_address, dates
            miners[role] = m

        for w in range(a.genesis, a.last):
            for role, m in miners.items():
                if str(w) in m.st["sealed"]:     # resumed run: sealed and committed earlier (read back below)
                    emit(step=f"seal_{role}_week{w}", ok=True, skipped="already sealed")
                    continue
                rec = step(f"seal_{role}_week{w}", lambda m=m, w=w: m.seal(w))
                if not rec["committed"]:
                    emit(step=f"seal_{role}_week{w}", ok=False, error="commitment not included")
                    raise SystemExit(1)
        chain = Chain(a.network, netuid, dry_run=False)
        for role, m in miners.items():
            for w in range(a.genesis, a.last):
                got = chain.read_table_commitment(hk[role].ss58_address, w)
                want = m.st["sealed"][str(w)]
                good = got is not None and got.root.hex() == want["root"] and got.n == want["n"]
                emit(step=f"readback_{role}_week{w}", ok=good, block=getattr(got, "block", None),
                     block_time=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(chain.block_timestamp(got.block)))
                     if good else None)
                if not good:
                    raise SystemExit(1)

        vns = argparse.Namespace(data=D, netuid=netuid, network=a.network, wallet="dev", hotkey="validator",
                                 owner_hotkeys=hk["validator"].ss58_address, burn_uid=uid_of[hk["validator"].ss58_address],
                                 genesis_week=a.genesis, start_issue=a.genesis + 1, apply=True, once=True,
                                 poll_seconds=0, deadline_shift_days=shift, resend_minutes=60.0)
        v = Validator(vns)
        v.wallet = keyed(alice, hk["validator"])
        for n in range(a.genesis + 1, a.last + 1):
            for role, m in miners.items():
                step(f"reveal_{role}_issue{n}", lambda m=m, n=n: m.reveal(n))
            summ = step(f"score_issue{n}", lambda n=n: v.score(n, dates))
            emit(issue=n, head=next(r for r, k in hk.items() if k.ss58_address == summ["head"]),
                 weights=dict(zip(summ["uids"], summ["weights"])),
                 miners={r: {k: summ["miners"][hk[r].ss58_address][k] for k in ("items", "mean_error", "gates")}
                         for r in miners},
                 looks={r: {k: summ["looks"][hk[r].ss58_address][k] for k in ("look", "items", "passed", "d", "below",
                                                                            "allowed")}
                        for r in miners if hk[r].ss58_address in summ["looks"]})
            v.next_issue = n + 1
            v.save()

        # the last scoring may have hit the weights rate limit: send the final weights until accepted
        for _ in range(40):
            if v.send():
                break
            time.sleep(3)
        onchain = step("read_weights", lambda: sub.read("weights", netuid=netuid))
        emit(rehearsal="complete", netuid=netuid, head=v.state.head,
             head_role=next((r for r, k in hk.items() if k.ss58_address == v.state.head), "owner"),
             crowns=[(c.hotkey, c.issue, str(c.d)) for c in v.state.crowns], weights_onchain=onchain)
    finally:
        srv.terminate()


if __name__ == "__main__":
    sys.exit(main())

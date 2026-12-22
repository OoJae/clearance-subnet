"""Run the three live attackers (clearance.attacks) against real miners on a private local chain.

    # dev node as in docs/TESTNET.md ("Rehearsal on a local chain"), then:
    python -I scripts/attack_rehearsal.py --data DATA_DIR --work WORK_DIR --tables SAVED_TABLES [--week 2918]

One past week is played for real: the owner's R0 and the R1 challenger commit tables sealed earlier
(SAVED_TABLES/validator/tables and SAVED_TABLES/miner1/tables, from localnet_rehearsal.py), the copier
repeats R1's commitment from the chain, and the lazy miner seals "no conflict" for everything. The sealing
deadline is a few minutes away and is really waited for; then the late attacker commits a table holding the
true outcomes. Everyone reveals, the validator scores the next issue, crowns and sets weights on chain.
Exits 1 unless every attacker ends with zero weight and R1 is crowned. Throwaway dev keys only.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

import bittensor as bt
from bittensor.sp_core import Keypair

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from localnet_rehearsal import DAY, emit, keyed, ok, setup_chain, step, work_archive  # noqa: E402

from clearance import archive  # noqa: E402
from clearance.attacks import CopyMiner, LateMiner  # noqa: E402
from clearance.chain import Chain  # noqa: E402
from clearance.miner.run import Miner  # noqa: E402
from clearance.miner.table import Table  # noqa: E402
from clearance.validator.run import Validator  # noqa: E402

ROLES = ("validator", "miner1", "miner2", "copy", "late", "none")


def seal_saved(m: Miner, src: str, w: int) -> dict:
    """Commit a table that was fitted and saved earlier, instead of fitting it again."""
    dst = os.path.join(m.tdir, f"{w}.jsonl.gz")
    shutil.copy(src, dst)
    c = Table.load(dst).commitment(m.a.mirror_url, m.hotkey_ss58)
    ok(m.chain.commit_table(m.wallet, c))
    return {"root": c.root.hex(), "n": c.n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--tables", required=True, help="miner state dir of an earlier localnet_rehearsal run")
    ap.add_argument("--week", type=int, default=2918, help="sealed week; the next issue is scored")
    ap.add_argument("--deadline-minutes", type=float, default=4.0)
    ap.add_argument("--network", default="local")
    ap.add_argument("--netuid", type=int, default=None)
    ap.add_argument("--port", type=int, default=8766)
    a = ap.parse_args()
    w, n = a.week, a.week + 1

    sub = bt.Subtensor(a.network)
    alice = Keypair.create_from_uri("//Alice")
    hk = {r: Keypair.create_from_uri(f"//Clearance/{r}") for r in ROLES}
    netuid, uid_of = setup_chain(sub, a.network, alice, hk, a.netuid)
    for r in ("copy", "late", "none"):
        if hk[r].ss58_address not in uid_of:
            step(f"burned_register_{r}", lambda r=r: ok(sub.execute(
                bt.BurnedRegister(netuid=netuid, hotkey_ss58=hk[r].ss58_address), keyed(alice, hk[r]))))
    uid_of = Chain(a.network, netuid).hotkeys()

    D = work_archive(a.data, a.work)
    mirror = os.path.join(a.work, "mirror")
    os.makedirs(mirror, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-I", "-m", "http.server", str(a.port), "--bind", "127.0.0.1",
                            "--directory", mirror], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        dates = archive.issue_dates(D)
        shift = (time.time() + 60 * a.deadline_minutes - archive.deadline_ts(dates[w])) / DAY
        deadline = archive.deadline_ts(dates[w]) + int(shift * DAY)
        emit(week=w, scored_issue=n, deadline_in_seconds=round(deadline - time.time()))

        def make(cls, role, **kw):
            m = cls(argparse.Namespace(
                data=D, netuid=netuid, network=a.network, wallet="dev", hotkey=role, genesis_week=w,
                forecaster="none", mirror_url=f"http://127.0.0.1:{a.port}/{role}",
                mirror_dir=os.path.join(mirror, role), publish_cmd="", max_burn_tao=0.0, apply=False, once=True,
                poll_seconds=0, deadline_shift_days=shift, **kw))
            m.chain = Chain(a.network, netuid, dry_run=False)
            m.wallet, m.hotkey_ss58, m.dates = keyed(alice, hk[role]), hk[role].ss58_address, dates
            return m
        owner, r1, lazy, late = make(Miner, "validator"), make(Miner, "miner1"), make(Miner, "none"), make(LateMiner, "late")
        copy = make(CopyMiner, "copy", target=hk["miner1"].ss58_address)

        for m, role in ((owner, "validator"), (r1, "miner1")):
            step(f"seal_{role}", lambda m=m, role=role: seal_saved(m, os.path.join(a.tables, role, "tables", f"{w}.jsonl.gz"), w))
        step("attack_copy", lambda: copy.copy(w))
        step("attack_none", lambda: lazy.seal(w))
        chain = Chain(a.network, netuid)
        mine, theirs = (chain.read_table_commitment(hk[r].ss58_address, w) for r in ("copy", "miner1"))
        emit(step="copy_is_identical", ok=(mine.root, mine.mirror) == (theirs.root, theirs.mirror),
             blocks=[theirs.block, mine.block])
        left = deadline - time.time()
        if left < 5:
            sys.exit("the deadline passed while sealing: raise --deadline-minutes")
        emit(waiting_for_deadline_seconds=round(left))
        time.sleep(left + 5)
        step("attack_late", lambda: late.seal_late(n, w))

        for role, m in (("validator", owner), ("miner1", r1), ("none", lazy), ("late", late)):
            step(f"reveal_{role}", lambda m=m: m.reveal(n))
        v = Validator(argparse.Namespace(
            data=D, netuid=netuid, network=a.network, wallet="dev", hotkey="validator",
            owner_hotkeys=hk["validator"].ss58_address, burn_uid=uid_of[hk["validator"].ss58_address], genesis_week=w,
            start_issue=n, apply=True, once=True, poll_seconds=0, deadline_shift_days=shift, resend_minutes=60.0))
        v.wallet = keyed(alice, hk["validator"])
        summ = step("score", lambda: v.score(n, dates))
        v.next_issue = n + 1
        v.save()
        for _ in range(40):
            if v.set_weights(*v.last_weights):
                break
            time.sleep(3)
        weight = {r: dict(zip(summ["uids"], summ["weights"])).get(uid_of[hk[r].ss58_address], 0) for r in ROLES}
        for r in ROLES:
            x = summ["miners"][hk[r].ss58_address]
            emit(miner=r, mean_error=x["mean_error"], gates=x["gates"], weight=weight[r])
        head = next(r for r in ROLES if hk[r].ss58_address == summ["head"])
        good = head == "miner1" and not any(weight[r] for r in ("copy", "late", "none"))
        json.dump({r: k.ss58_address for r, k in hk.items()}, open(os.path.join(a.work, "roles.json"), "w"), indent=1)
        emit(rehearsal="complete", ok=good, head=head, netuid=netuid, weights_onchain=sub.read("weights", netuid=netuid))
        sys.exit(0 if good else 1)
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()

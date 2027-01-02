# Running Clearance on testnet

This is the operator runbook for the hackathon testnet deployment: one subnet owner (who also runs the
validator), one reference miner and three attack miners, on one machine. To run your own miner, read
[MINER.md](MINER.md) instead. Commands assume the repo's venv (`.venv/bin/btcli`, `.venv/bin/python`).

## The weekly clock

INPI publishes one gazette issue every Tuesday, or a day or two later when Tuesday is a holiday. The draw and
the deadline then move with it. For issue N, published on day D, normally a Tuesday:

| When (UTC) | What happens |
|---|---|
| Tuesday D | INPI uploads `RM<N>.zip`; miners and validators add it to their archive |
| Wednesday D+1, 12:00 | the drand quicknet round for issue N is out; it draws the scored week for every item decided in N |
| by Saturday D+4, 03:00 | **deadline**: each miner's table for week N is sealed on chain, and its reveals for issue N are published |
| after the deadline | validators score issue N and set weights; they re-send the latest weights every hour |

The first live week is the **genesis week**. Weeks before it are never drawn, so a new subnet is only
scored on tables that could exist. For this deployment the genesis week is RPI 2920 (published
Tuesday 22 December 2026, sealed by Saturday 26 December 03:00 UTC). The first scored issue is 2921.

## 1. Wallet (once)

The coldkey owns the subnet and signs every table commitment. Its owner creates it in their own terminal,
so the recovery phrase never leaves them:

```bash
.venv/bin/btcli wallet new-coldkey --wallet clearance-test
```

Optional, for an unattended miner: keep the coldkey password in the macOS Keychain (a native dialog asks
for it; the miner then unlocks the coldkey without a prompt):

```bash
.venv/bin/btcli wallet keychain save --wallet clearance-test
```

Two hotkeys hold no funds: `validator` (also the subnet-owner hotkey, so it can set weights before any
validator permit exists) and `miner`:

```bash
.venv/bin/btcli wallet new-hotkey --wallet clearance-test --wallet-hotkey validator
.venv/bin/btcli wallet new-hotkey --wallet clearance-test --wallet-hotkey miner
```

## 2. Test TAO

Testnet TAO came from the [Taoswap testnet faucet](https://taoswap.org/testnet-faucet) ("For anyone":
τ1 per claim, with a verification challenge) on 22 December 2026; the Bittensor Discord and the hackathon
Telegram are the other routes. What it paid for:

| Step | Cost |
|---|---|
| Create the subnet | τ1 (`btcli subnet create-cost --network test` shows it now) |
| Register a miner | The price never falls below τ0.0005. It rises about 26% with each registration and halves every 360 blocks (72 minutes). The fee is about τ0.0012 more. `btcli subnet burn-cost 756 --network test` shows it now |
| Seal one week | A fee of about τ0.0004. The runtime sets no commitment deposit, and the per-channel commit burn stays off unless the owner sets it |

The first miner paid τ0.97, just after the subnet was created. The three registrations of 23 December cost
τ0.0005 to τ0.00066 each, plus the fee. Send the TAO to the coldkey address shown by:

```bash
.venv/bin/btcli wallet show --wallet clearance-test --network test
```

## 3. Subnet (once)

Clearance is **NetUID 756** on testnet: registered on 22 December 2026 (block 8,715,782) and started five blocks later.
The owner/validator hotkey holds UID 0, which is also the burn UID; the miner hotkey holds UID 1, and the
attack miners hold UIDs 2 to 4 (section 8). All five belong to the subnet's owner. Outside miners start at UID 5. Each
coldkey-signed step below asks for the coldkey password; `--macos-password` asks for it in a native
macOS dialog. `check-start` shows when the start call is allowed.

```bash
.venv/bin/btcli subnet create --wallet clearance-test --wallet-hotkey validator --network test
.venv/bin/btcli hparams check-start --netuid 756 --network test
.venv/bin/btcli hparams start --netuid 756 --wallet clearance-test --network test
.venv/bin/btcli subnet register --netuid 756 --wallet clearance-test --wallet-hotkey miner --network test
```

Commit-reveal weights stay on (the default): testnet has the drand feed, and `bt.SetWeights` picks the
timelocked path by itself.

## 4. Archive (once)

The miners and the validator read the same gazette archive. Build it once, as described in
[AUDIT.md](AUDIT.md), "Reproduce". Its last command makes the live data directory:

```bash
.venv/bin/python -I scripts/bootstrap_archive.py DATA/rpi DATA/live
```

## 5. Reveal mirror

Validators fetch `<mirror-url>/reveals/<N>.jsonl.gz`. The rules:

- The address must be public, begin with `http` or `https`, and contain no spaces or non-ASCII characters. It
  is part of every on-chain commitment, so it must not change once sealing starts.
- A file may be at most 32 MB (128 MB unpacked), with at most 500,000 lines. An honest file is 2 to 4 MB. Beyond
  a limit, or if the file is not complete, it counts as not revealed. A line over 16 KB is skipped.
- A file that is not there when the validator looks counts as not revealed, for good.
- One download may take 10 minutes, and all downloads from one miner 15 minutes in one poll.

The validator polls every 15 minutes. It first looks ten minutes after the deadline, because GitHub can take five
minutes to show a new file. Who is registered, and what they have sealed, is taken from the chain as it is at that
look. The validator then goes round all miners once, with at most two minutes for each, and is done with
everybody whose address answers. An address that does not answer is asked again at every poll until six hours
after the deadline, because many miners may share one host. The issue waits for it, so scoring can take until
Saturday 09:00 UTC or a little later. After that its rows count as not revealed. If the validator's own line
fails, the issue waits for a later poll and nobody loses anything.

The reference miners publish to the public repo
[OoJae/clearance-reveals](https://github.com/OoJae/clearance-reveals), cloned at
`../clearance-reveals`, one folder per hotkey. Each miner writes to `--mirror-dir` and runs
`--publish-cmd` after each reveal; `clearance.miner.publish` commits and pushes under a lock (the miners
share the clone) and exits non-zero until the push lands, so the miner retries at its next poll.

## 6. Run

Three processes: the owner's R0 baseline (the starting head; it is scored but never earns weight, and
it signs with the owner/validator hotkey), the challenger miner, and the validator. The owner's account does
earn the owner's and the validator's share of emissions, which on testnet has no money value. The attack
miners are in section 8.

What the commands below share. `VAL` is the hotkey of the validator and the owner (UID 0), `MIN` the miner's:

```bash
M=https://raw.githubusercontent.com/OoJae/clearance-reveals/main
R=../clearance-reveals
PUB=".venv/bin/python -I -m clearance.miner.publish $R"
VAL=5DnnzjstBnfBDfKXS1sgohsyqWyRM5KqHbCVY7cKx25FGEsc
MIN=5DDNVKYKCDHczfwMGi9b3ChXPcxe3ub3H6R5Nxr9VtQwBs6r
```

The owner's head, R0. It seals every week and reveals every issue:

```bash
.venv/bin/python -I -m clearance.miner.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey validator --genesis-week 2920 --forecaster r0 \
    --mirror-url $M/$VAL --mirror-dir $R/$VAL --publish-cmd "$PUB" --apply
```

The challenger:

```bash
.venv/bin/python -I -m clearance.miner.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey miner --genesis-week 2920 --forecaster r1 \
    --mirror-url $M/$MIN --mirror-dir $R/$MIN --publish-cmd "$PUB" --apply
```

The validator. It scores every issue after its deadline, sets the weights and sends them again every hour. The
burn UID is 0, the owner's hotkey:

```bash
.venv/bin/python -I -m clearance.validator.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey validator --owner-hotkeys $VAL --burn-uid 0 \
    --genesis-week 2920 --start-issue 2921 --apply
```

The miners and the validator poll every 15 minutes, keep their state under `DATA/live/miner/<hotkey>/` and
`DATA/live/validator/`, and can be stopped and restarted at any time. Without `--apply` they print what
they would sign, and a miner publishes and keeps nothing.

**The validator's own line.** It must reach drand, and at least one of `speed.cloudflare.com` and
`files.pythonhosted.org`. After a slow download that failed, it measures its own line with them. If it cannot,
the issue waits. Every miner's server sees the address that the validator comes from. If you run one at home,
use a firewall, or give the validator an exit address of its own.

**What it keeps.** The forecasts that the miners revealed and proved are in `DATA/live/validator/kept/`. Those of
the owner and of every leader stay for good. So do those of all miners who passed the test when more than two passed
it on the same issue. Everybody else's stay for 12 issues.

**Memory.** All three can share one 16 GB machine. Adding a gazette issue peaks near 5 GB, an R0 seal near
7 GB and an R1 seal near 10 GB. The archive lock is held through each of these, so they run one after the
other, and every fit runs in a child process that returns its memory when it ends. An update interrupted at
any point leaves `rebuild_pending.json` in the data directory: nothing is sealed or scored until a later poll
has finished the rebuild.

## 7. Check the validator

Anyone can recompute every score and weight from the published bundle (section 9) and the miners' own files. The
bundle holds every live issue scored so far. The first, 2921, was scored on 2 January 2027:

```bash
.venv/bin/python -m clearance.verify --url https://raw.githubusercontent.com/OoJae/clearance-reveals/main/verify
```

This needs only numpy, pandas and pyarrow. To check the last rehearsal instead, put `rehearsal-2919` in place of
`verify` at the end of the address. Each line printed is one check. The last one must say `"problems": 0` and not
`"stopped"`. The exit status is then 0. It is 1 if something contradicts the validator. It is 2 if there is no result:
your own connection, drand or the chain does not answer, or a new issue is being published at that moment. With
`--data`, it is also 2 when your own gazette archive lacks an issue.

- **The settings line** shows what the validator chose for itself. On this subnet it must say `genesis_week` 2920,
  `deadline_shift_days` 0, `burn_uid` 0 and `5DnnzjstBnfBDfKXS1sgohsyqWyRM5KqHbCVY7cKx25FGEsc` (`VAL` in section 6)
  as the only owner hotkey. The first issue listed must be 2921.
- **`"ok": null`** marks what can no longer be checked. It is counted as `unchecked`, not as a problem. A miner
  may take its reveals down, or change them, after they were scored. The published bundle holds the forecasts that
  the owner and every leader proved, and those of all who passed when more than two passed at once. Each of these
  must still open the miner's own seal. So the head and the weights can still be checked.
- **`--minutes`** is the longest wait for the chain and the miners' addresses, 30 unless you say otherwise. What
  does not fit in is `null`.

Add `--network test --netuid 756` (and bittensor) to check against the chain who was registered, every commitment
with its time, that no seal was left out, and that the validator has set the weights that the newest issue calls for.
New weights are committed first, and the chain opens them within two and a half hours: until then that line,
`on_chain`, says `null`. This is not for the rehearsal, which ran on a private chain. GitHub runs this check every
Sunday, on its own computers ([the runs](https://github.com/OoJae/clearance-subnet/actions)).

**What this does not prove.** The validator may say that a forecast was missing when it was there on the day, or
count one that came late. If a miner's address proves more now than was scored, its line says so. The validator also
says itself at which block it looked at the chain, and any block after the deadline will do. Only the newest weights
can be compared with the chain, which keeps no older ones. With `--url`, everything from the gazette comes from the
publisher too: the decisions, the list of waiting applications, and the dates on which the deadlines
rest. Each `drand_round` line shows the date as `gazette_date`: compare it with INPI's. With your own gazette archive
(section 4) and a clone of the reveals repository beside this one, nothing of this comes from the publisher:

```bash
.venv/bin/python -I -m clearance.verify --data DATA/live --archive ../clearance-reveals/verify/archive \
    --network test --netuid 756
```

The on-time check reads each commitment block's timestamp from chain state. The validator caches every
block time it reads (`validator/block_times.json`): its first read comes about a week after a seal, well
inside a public node's state window (the testnet endpoint served state 300,000 blocks back, about 41
days, when checked on 19 Dec 2026). A fresh validator or `clearance.verify` replaying older weeks needs
an archive endpoint. Without one, `clearance.verify` marks those lines `null`.

## 8. Attack miners

Three miners attack the subnet in public, so that the results page can show what the rules stop. They have run
on testnet since 23 December 2026, as UIDs 2 (`copy`), 3 (`late`) and 4 (`none`). Each needs its own registered
hotkey and its own mirror folder; none needs a model. They take the reference miner's options:

```bash
attack() {
    .venv/bin/python -I -m clearance.attacks "$@" --data DATA/live --netuid 756 --network test \
        --wallet clearance-test --genesis-week 2920 --apply
}
attack copy --target $MIN --hotkey copy --mirror-url $M/COPY_SS58 --mirror-dir $R/COPY_SS58
attack late --hotkey late --mirror-url $M/LATE_SS58 --mirror-dir $R/LATE_SS58 --publish-cmd "$PUB"
attack none --hotkey none --mirror-url $M/NONE_SS58 --mirror-dir $R/NONE_SS58 --publish-cmd "$PUB"
```

`copy` and `none` must seal before a week's deadline to be scored on it. `late` seals after it, on purpose.
`scripts/attack_rehearsal.py` runs all three against the reference miners on a local chain.

## 9. Publish the week

After the validator has scored an issue, publish what others need to check it, mine and read the results:

```bash
.venv/bin/python -I -m clearance.bundle --data DATA/live --from-week 2920 \
    --archive DATA/live/validator/archive --out $R/verify
.venv/bin/python -I -m clearance.report --bundle $R/verify --miners miners.json --data DATA/live \
    --out SITE_DIR --netuid 756 --verify-url $M/verify
```

The bundle holds what the owner and the leaders proved, 2 to 4 MB for each of them and each issue, so that others
can still check the weights if one of them takes its files down. The results page shows a leader's forecasts only
as they were scored.

The starter pack is needed earlier, as soon as Tuesday's issue is in the archive, so that other miners can seal
by Saturday. Its files are the assets of a GitHub release in the mirror repository:

```bash
.venv/bin/python -I -m clearance.starter build --data DATA/live --out PACK_DIR
```

## Rehearsal on a local chain

`scripts/localnet_rehearsal.py` runs the whole cycle above on a private chain built from the subtensor
testnet branch, with throwaway dev keys: subnet registration, two miners sealing real tables over past
weeks, on-chain commitments read back with their block times, reveals over a local HTTP mirror, scoring,
the crown test and weights read back from the chain.

Building the chain on macOS (subtensor `testnet` branch, runtime 600):

```bash
RUSTUP_TOOLCHAIN=1.89 RISC0_SKIP_BUILD_KERNELS=1 \
CARGO_PROFILE_RELEASE_STRIP=none CARGO_PROFILE_RELEASE_BUILD_OVERRIDE_STRIP=none \
CARGO_TARGET_DIR=target/fast-runtime \
cargo build --locked -p node-subtensor --profile=release --features "pow-faucet metadata-hash fast-runtime"
```

- `-p node-subtensor` builds only the node: the workspace also holds a Python SDK crate that links the risc0 prover.
- Rust 1.89 is the repo's pin; 1.97 refuses the runtime's undefined host-function imports.
- Stripping is off, because the default `strip = "debuginfo"` corrupts the sqlx macro dylib on recent macOS
  ("mis-aligned LINKEDIT string pool").
- `RISC0_SKIP_BUILD_KERNELS=1`, because there is no Metal compiler without full Xcode (the node only verifies).

Then one dev node that seals every 250 ms, with //Alice funded and sudo. Four blocks a second outrun the default
pruning, so nothing is pruned:

```bash
target/fast-runtime/release/node-subtensor --dev --tmp --sealing 250 --rpc-port 9944 \
    --state-pruning archive --blocks-pruning archive
```

And the rehearsal, from this repository, in a second terminal:

```bash
.venv/bin/python -I scripts/localnet_rehearsal.py --data DATA_DIR --work WORK_DIR
```

Use the single dev node, not `scripts/localnet.sh`: burned registration always goes through MEV Shield
in bittensor 11.3, and only manual-seal mode keeps a fixed shield key; the three-node script rotates keys
per author and the encrypted registration expires unincluded. On the dev chain the rehearsal also
shrinks the admin freeze window (fast-runtime tempo 10 equals the default 10-block window, which
otherwise blocks owner hyperparameter calls almost always). On testnet (tempo 360) neither applies; an
owner call refused with "protected weights window" just needs retrying a few blocks later.

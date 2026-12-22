# Running Clearance on testnet

This is the operator runbook for the hackathon testnet deployment: one subnet owner (who also runs the
validator) and one reference miner, on one machine. Commands assume the repo's venv
(`.venv/bin/btcli`, `.venv/bin/python`).

## The weekly clock

INPI publishes one gazette issue every Tuesday, including holidays. For issue N, published Tuesday D:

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
Telegram are the other routes. Subnet registration cost τ1 (`btcli subnet create-cost --network test`)
and registering the miner burned τ0.99, so about τ3 covers both plus fees. Commitments are free: the
runtime sets no commitment deposit, and the per-channel commit burn stays off unless the owner sets it.
Send it to the coldkey address shown by:

```bash
.venv/bin/btcli wallet show --wallet clearance-test --network test
```

## 3. Subnet (once)

Clearance is **NetUID 756** on testnet: registered and started on 22 December 2026 (block 8,715,782).
The owner/validator hotkey holds UID 0, which is also the burn UID; the miner hotkey holds UID 1. Each
coldkey-signed step below asks for the coldkey password; `--macos-password` asks for it in a native
macOS dialog.

```bash
.venv/bin/btcli subnet create --wallet clearance-test --wallet-hotkey validator --network test
.venv/bin/btcli hparams check-start --netuid 756 --network test     # when start_call is allowed
.venv/bin/btcli hparams start --netuid 756 --wallet clearance-test --network test
.venv/bin/btcli subnet register --netuid 756 --wallet clearance-test --wallet-hotkey miner --network test
```

Commit-reveal weights stay on (the default): testnet has the drand feed, and `bt.SetWeights` picks the
timelocked path by itself.

## 4. Archive (once)

Both neurons read the same gazette archive. Build it once with the audit scripts (see
[AUDIT.md](AUDIT.md), "Reproduce"), then link it into a live data directory:

```bash
.venv/bin/python -I scripts/bootstrap_archive.py DATA/rpi DATA/live
```

## 5. Reveal mirror

Validators fetch `<mirror-url>/reveals/<N>.jsonl.gz`. The reference miners publish to the public repo
[OoJae/clearance-reveals](https://github.com/OoJae/clearance-reveals), cloned at
`../clearance-reveals`, one folder per hotkey. Each miner writes to `--mirror-dir` and runs
`--publish-cmd` after each reveal; `clearance.miner.publish` commits and pushes under a lock (two miners
share the clone) and exits non-zero until the push lands, so the miner retries at its next poll.
The mirror URL is part of every on-chain commitment, so it must not change once sealing starts.

## 6. Run

Three processes: the owner's R0 baseline (the starting head, scored but never paid; it signs with the
owner/validator hotkey), the challenger miner, and the validator.

```bash
M=https://raw.githubusercontent.com/OoJae/clearance-reveals/main
R=../clearance-reveals
PUB=".venv/bin/python -I -m clearance.miner.publish $R"
VAL=5DnnzjstBnfBDfKXS1sgohsyqWyRM5KqHbCVY7cKx25FGEsc    # validator = owner hotkey (uid 0)
MIN=5DDNVKYKCDHczfwMGi9b3ChXPcxe3ub3H6R5Nxr9VtQwBs6r    # miner hotkey

# owner head: R0, seals every week, reveals every issue
.venv/bin/python -I -m clearance.miner.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey validator --genesis-week 2920 --forecaster r0 \
    --mirror-url $M/$VAL --mirror-dir $R/$VAL --publish-cmd "$PUB" --apply

# challenger
.venv/bin/python -I -m clearance.miner.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey miner --genesis-week 2920 --forecaster r1 \
    --mirror-url $M/$MIN --mirror-dir $R/$MIN --publish-cmd "$PUB" --apply

# validator: score every issue after its deadline, set weights, re-send hourly; uid 0 (the owner
# hotkey) is the burn uid
.venv/bin/python -I -m clearance.validator.run --data DATA/live --netuid 756 --network test \
    --wallet clearance-test --hotkey validator --owner-hotkeys $VAL --burn-uid 0 \
    --genesis-week 2920 --start-issue 2921 --apply
```

Both poll every 15 minutes, keep their state under `DATA/live/miner/<hotkey>/` and
`DATA/live/validator/`, and can be stopped and restarted at any time. Without `--apply` they print what
they would sign.

**Memory.** All three can share one 16 GB machine. Adding a gazette issue peaks near 5 GB, an R0 seal near
7 GB and an R1 seal near 10 GB. The archive lock is held through each of these, so they run one after the
other, and every fit runs in a child process that returns its memory when it ends. An update interrupted at
any point leaves `rebuild_pending.json` in the data directory: nothing is sealed or scored until a later poll
has finished the rebuild.

## 7. Check the validator

Anyone can recompute every score and weight. With nothing but numpy, pandas and pyarrow, from the published
bundle (section 9):

```bash
python -m clearance.verify --url $M/verify
```

Add `--network test --netuid 756` (and bittensor) to check the commitments and their times on chain as well. With
your own gazette archive, nothing has to be taken from the publisher:

```bash
.venv/bin/python -I -m clearance.verify --data DATA/live --archive DATA/live/validator/archive \
    --network test --netuid 756
```

The on-time check reads each commitment block's timestamp from chain state. The validator caches every
block time it reads (`validator/block_times.json`): its first read comes about a week after a seal, well
inside a public node's state window (the testnet endpoint served state 300,000 blocks back, about 41
days, when checked on 19 Dec 2026). A fresh validator or `clearance.verify` replaying older weeks needs
an archive endpoint.

## 8. Attack miners

Three miners attack the subnet in public, so that the results page can show what the rules stop. Each needs its
own registered hotkey and its own mirror folder; none needs a model. They take the reference miner's options:

```bash
A=".venv/bin/python -I -m clearance.attacks"
O="--data DATA/live --netuid 756 --network test --wallet clearance-test --genesis-week 2920 --apply"
$A copy --target $MIN $O --hotkey copy --mirror-url $M/COPY_SS58 --mirror-dir $R/COPY_SS58
$A late $O --hotkey late --mirror-url $M/LATE_SS58 --mirror-dir $R/LATE_SS58 --publish-cmd "$PUB"
$A none $O --hotkey none --mirror-url $M/NONE_SS58 --mirror-dir $R/NONE_SS58 --publish-cmd "$PUB"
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

Building and running the chain on macOS (subtensor `testnet` branch, runtime 600):

```bash
# only the node: the workspace also holds a Python SDK crate that links the risc0 prover
# - Rust 1.89 is the repo's pin; 1.97 refuses the runtime's undefined host-function imports
# - stripping off: the default `strip = "debuginfo"` corrupts the sqlx macro dylib on recent macOS
#   ("mis-aligned LINKEDIT string pool")
# - RISC0_SKIP_BUILD_KERNELS=1: no Metal compiler without full Xcode (the node only verifies)
RUSTUP_TOOLCHAIN=1.89 RISC0_SKIP_BUILD_KERNELS=1 \
CARGO_PROFILE_RELEASE_STRIP=none CARGO_PROFILE_RELEASE_BUILD_OVERRIDE_STRIP=none \
CARGO_TARGET_DIR=target/fast-runtime \
cargo build --locked -p node-subtensor --profile=release --features "pow-faucet metadata-hash fast-runtime"

# one dev node sealing every 250 ms; //Alice is funded and sudo
target/fast-runtime/release/node-subtensor --dev --tmp --sealing 250 --rpc-port 9944 \
    --state-pruning archive --blocks-pruning archive     # 4 blocks/s outruns default pruning

.venv/bin/python -I scripts/localnet_rehearsal.py --data DATA_DIR --work WORK_DIR
```

Use the single dev node, not `scripts/localnet.sh`: burned registration always goes through MEV Shield
in bittensor 11.3, and only manual-seal mode keeps a fixed shield key; the three-node script rotates keys
per author and the encrypted registration expires unincluded. On the dev chain the rehearsal also
shrinks the admin freeze window (fast-runtime tempo 10 equals the default 10-block window, which
otherwise blocks owner hyperparameter calls almost always). On testnet (tempo 360) neither applies; an
owner call refused with "protected weights window" just needs retrying a few blocks later.

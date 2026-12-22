# Clearance

**A Bittensor subnet where miners seal forecasts of what Brazil's trademark examiners will decide, and the examiners grade them weeks later.**

Every Tuesday, Brazil's trademark office (INPI) publishes all of its decisions as free XML: about 5,100 approvals, 1,340 refusals for conflict with an earlier mark, and 230 suspensions in a typical week (two-year average, leaving out applications that a third party opposed). Each conflict refusal names the earlier marks the examiner cited. Applications wait about 18 months for that decision.

Clearance turns this into an exam that nobody in the subnet can see in advance:

1. **Seal.** Each week, every miner builds a table with one row per pending application, about 650,000 rows. Each row holds the probability that the examiner will find a conflict, plus up to 10 earlier marks ranked by how likely the examiner is to cite them. Only a hash of the table's Merkle root and the miner's own hotkey goes on chain, so a copied seal is worthless to anyone else.
2. **Draw.** When INPI decides an application, a public random beacon (drand) picks which of the last 12 weekly tables is scored for it. A miner can't keep only its latest table good.
3. **Reveal.** The miner reveals that one row with its Merkle proof. Rows for undecided applications are never revealed, so there is nothing to copy.
4. **Score.** e = (p − y)² + y × (1 − AP@10), in exact integers. Both parts are proper scoring rules, so honest forecasting is the best strategy.
5. **Crown.** A challenger takes the crown only if its total error beats the current head's by at least 3%. That margin must still hold after removing any single trademark agent, any single applicant or any goods class. Credit decays with a 2-week half-life.

No miner code runs on the validator. No one in the subnet writes or holds the answer key: government examiners write it after the forecasts are sealed. Every weight can be recomputed from public files and the chain.

**Live on Bittensor testnet as NetUID 756** (registered 22 December 2026). The reveals are published at [OoJae/clearance-reveals](https://github.com/OoJae/clearance-reveals).

## Evidence

Everything below comes from INPI's public files. The full audit is in [docs/AUDIT.md](docs/AUDIT.md), with the scripts in [audit/](audit/) and result files in [docs/audit_results/](docs/audit_results/).

| Check | Result |
|---|---|
| Conflict refusals parsed with their cited marks (105 weeks) | 99.996% |
| Hand audit of parsed labels | 175 of 175 correct |
| Pending queue rebuilt from the gazette covers later decisions | 99.97% |
| INPI's case database shows a decision before the gazette | never: 0 of 148, with a positive control |
| Labels caused by a public opposition | 10.2%, flagged and excluded |
| Two-year replay: CPU model vs exact-name baseline | 21.2% vs 2.6% of error removed |
| False crowns in 960 simulated null trials | 0 |

### Full-protocol replay

[`clearance/sim.py`](clearance/sim.py) runs the real pipeline over 104 real gazette weeks (RPI 2815 to 2918, December 2024 to December 2026), with real drand beacons:

- real weekly queues;
- full sealed tables and Merkle roots;
- beacon-drawn weeks;
- reveals, proof checks and gates;
- the crown test and the u16 weights.

| Miner | What it does | Result |
|---|---|---|
| R0 (owner, starting head) | Exact name match in the same class | Dethroned at the first weekly look |
| **R1** | CPU retrieval plus a learned ranker | **Crowned at the first look (D = 0.102), 100% of weight for two years** |
| R1 variant | Equal skill, trained differently, enters a month later | Never crowned (0 of 99 looks) |
| Clone | Copies R1's tables on a second hotkey | Never crowned (0 of 99) |
| Firm insider | R1, plus every outcome of the largest trademark agent before it is published | Never crowned; that firm is only 2% of items, under the 3% margin |
| **Class insider** | R1, plus every outcome in Nice class 35 (24% of items) before it is published | **Error 0.232 against R1's 0.319. Without the leave-one-group rule it would have been crowned at 96 of 99 looks; with it, 0** |
| Withholder | R1, but hides the reveals it got wrong | 4,994 hidden reveals scored as worst case; never crowned |
| Late sealer | R1's tables, committed after the deadline | Every item fails the precedence gate |
| Wrong queue | R1's tables over a queue missing 1% | Every item fails the queue gate |
| Always "no conflict" / climatology | Trivial answers | Never crowned |

The replay takes 14 minutes on a laptop. Full results: [`docs/audit_results/protocol_replay_ledger.md`](docs/audit_results/protocol_replay_ledger.md).

## Mine or check

- **Mine:** [docs/MINER.md](docs/MINER.md) goes from a 112 MB download to a backtested forecaster in about half an hour.
- **Check the validator:** one command downloads a few megabytes and recomputes every score, the crown and the weights. It needs only numpy, pandas and pyarrow:

```bash
python -m clearance.verify --url https://raw.githubusercontent.com/OoJae/clearance-reveals/main/rehearsal-2919
```

## Quickstart

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev,miner]"
.venv/bin/python -m pytest -q          # protocol and validator tests
```

The replay needs the parsed gazette tables and the audit predictions (see [docs/AUDIT.md](docs/AUDIT.md), "Reproduce"):

```bash
.venv/bin/python -I -m clearance.sim --tables DATA/tables_full \
    --pred docs/audit_results/predictions_public.parquet --out sim_out --drand live
```

## Layout

| Path | What it does |
|---|---|
| [`clearance/protocol/leaf.py`](clearance/protocol/leaf.py) | 10–50 byte leaf: process, conflict probability (thousandths), up to 10 ranked earlier marks |
| [`clearance/protocol/merkle.py`](clearance/protocol/merkle.py) | RFC 6962 tree, RFC 9162 inclusion proofs |
| [`clearance/protocol/score.py`](clearance/protocol/score.py) | Two-part error in exact integers |
| [`clearance/protocol/crown.py`](clearance/protocol/crown.py) | Cluster bootstrap with leave-one-group-out, O'Brien–Fleming looks, deterministic on every platform |
| [`clearance/protocol/horizon.py`](clearance/protocol/horizon.py) | drand quicknet draw of the scored week |
| [`clearance/protocol/weights.py`](clearance/protocol/weights.py) | Crown credit to a u16 weight vector |
| [`clearance/rpi/`](clearance/rpi/) | Hash-pinned gazette parser (the audited one), labels, canonical queue Q_w |
| [`clearance/archive.py`](clearance/archive.py) | Live gazette archive: fetch each new weekly issue, pin its SHA-256, rebuild the tables |
| [`clearance/miner/table.py`](clearance/miner/table.py) | Seal, store and reveal a weekly table |
| [`clearance/miner/run.py`](clearance/miner/run.py) | Reference miner: seal every Tuesday, reveal after every decision issue, publish |
| [`clearance/miner/forecast.py`](clearance/miner/forecast.py), [`forecast_r1.py`](clearance/miner/forecast_r1.py) | Base rate, R0 (exact name match, the owner's starting head) and R1 (retrieval plus a learned ranker) |
| [`clearance/miner/publish.py`](clearance/miner/publish.py) | Commit and push reveals to a git mirror ([clearance-reveals](https://github.com/OoJae/clearance-reveals)) |
| [`clearance/validator/`](clearance/validator/) | Gates and scoring, the crown state machine, and the weekly live cycle (`run.py`) |
| [`clearance/verify.py`](clearance/verify.py) | Recompute every archived score, crown and weight from the gazette, drand, the mirrors and the chain |
| [`clearance/chain.py`](clearance/chain.py) | bittensor 11.3 adapter: channel commitments (16 rotating channels), weights, drand; dry-run by default |
| [`clearance/bundle.py`](clearance/bundle.py) | A 1.5 MB archive without names, enough to check a validator on any machine |
| [`clearance/starter.py`](clearance/starter.py), [`examples/`](examples/) | Starter pack and an example forecaster for new miners ([guide](docs/MINER.md)) |
| [`clearance/attacks.py`](clearance/attacks.py) | Live attack miners: copy the leader, seal late, always "no conflict" |
| [`clearance/report.py`](clearance/report.py) | Results page in Portuguese and English, and the attack ledger |
| [`clearance/sim.py`](clearance/sim.py) | Historical replay of the full protocol with reference and attack miners |
| [`scripts/localnet_rehearsal.py`](scripts/localnet_rehearsal.py) | Full weekly cycle on a private subtensor chain (runtime 600) with dev keys |
| [`scripts/attack_rehearsal.py`](scripts/attack_rehearsal.py) | The three attack miners against the reference miners on a private chain |
| [`docs/TESTNET.md`](docs/TESTNET.md) | Testnet runbook: wallet, subnet, archive, mirror, the three processes, verification |

## Design decisions

- **The rules for writing a table:**
  - The table must cover the canonical queue: every published, undecided, non-terminal national word or mixed mark application. A table built on any other list fails the queue gate.
  - Positions are fixed, so a miner cannot grind several answers for one application.
- **Sealing deadline:** Saturday 03:00 UTC, before INPI's weekly open-data dump. The audit found that dump leaks no outcomes, but it hints at timing for 0.3% of decisions.
- **Withholding:** a missing, late or unverifiable row scores the worst possible error for its outcome, so withholding never helps.
- **Determinism:**
  - All arithmetic is integer, or 40-digit decimal through libmpdec.
  - The bootstrap uses PCG64's raw stream, seeded from SHA-256 of the drand randomness.
  - The look thresholds are pinned integers.

  Any validator can reproduce any other's weights bit for bit.
- **Why not plain AP@10 with a "no conflict" token**, as first designed: in the replay, the best forecaster placed "no conflict" first on 100% of applications, so that rule never paid for predicting refusals.

## Status

The project proposal is in [docs/PROPOSAL.md](docs/PROPOSAL.md).

**Working end to end on a private chain** (a local subtensor built from the testnet branch, runtime 600, with past gazette issues 2915 to 2919): miners seal full tables and commit them on chain, publish reveals after the drand beacon, and the validator checks every proof, scores, runs the crown test and sets weights.

In the last rehearsal the owner's R0 baseline started as head and two miners challenged it:

| Issue | Scored items | R0 (owner) | R1 | Base rate | Result |
|---|---|---|---|---|---|
| 2918 | 8,323 | 0.390 | **0.316** | 0.399 | R1 crowned at its first look (D = 0.175); all weight moves to R1 |
| 2919 | 9,045 | 0.373 | **0.330** | 0.406 | R1 keeps the head |

Figures are mean error, lower is better. [`clearance.verify`](clearance/verify.py) then recomputed the commitments, timing, scores, crown and weights from the gazette, drand, the reveals and the chain, with no mismatch. The deadlines were shifted, because the commitments were made after those issues had been published; each table was still fitted only on data up to its own week.

**Live on testnet: NetUID 756**, registered and started on 22 December 2026 at block 8,715,782 ([runbook](docs/TESTNET.md)). Three processes run the weekly cycle:
- UID 0: the owner's R0 baseline, the starting head. It is scored but never paid, and UID 0 is the burn UID.
- UID 1: the R1 challenger.
- The validator, signing with the owner hotkey.

Sealing starts with gazette issue 2920 (22 December 2026). The first scored issue is 2921 (29 December). Its reveals are due on 2 January 2027, and the first live weights follow.

**Attack rehearsal.** On a private chain, three attack miners ran against the reference miners for gazette issue 2919, with real tables and a real deadline:

| Miner | Error | What happened | Weight |
|---|---|---|---|
| **R1** | **0.330** | Crowned | 100% |
| R0 (owner) | 0.373 | Baseline, never paid | 0% |
| Always "no conflict" | 0.458 | Valid, but never beats the leader | 0% |
| Copier (repeats R1's seal) | 1.229 | Proofs fail under its own hotkey | 0% |
| Late sealer (knows every answer) | 1.229 | Sealed after the deadline | 0% |

Building the copier exposed a real hole. In the first version a seal was the bare Merkle root, so a copier could repeat the leader's seal and let the leader's own reveals answer for it. Seals are now bound to the hotkey. Week 2920 was sealed before that change; for that one week, only the earliest commitment of a root counts.

**Next:** gazette issues 2921 (scored 2 January 2027) and 2922 (scored 9 January), each checked with `clearance.verify` against the testnet archive.

## Data and licence

INPI publishes the gazette (RPI) and its open-data files free of charge. The subnet publishes hashes, process numbers, scores and, in the starter pack, mark names and goods classes. It does not publish applicants, agents or goods descriptions. Code licence: MIT, see [LICENSE](LICENSE).

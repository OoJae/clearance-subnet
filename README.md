# Clearance

**A Bittensor subnet where miners seal forecasts of what Brazil's trademark examiners will decide, and the examiners grade them weeks later.**

Every Tuesday, Brazil's trademark office (INPI) publishes all of its decisions as free XML: about 5,100 approvals, 1,340 refusals for conflict with an earlier mark, and 230 suspensions in a typical week (two-year average, leaving out applications that a third party opposed). Each conflict refusal names the earlier marks the examiner cited. An application waits well over a year for that decision: about 16 months from publication in the latest issues.

Clearance turns this into an exam that nobody in the subnet can see in advance:

1. **Seal.** Each week, every miner builds a table with one row per pending application, about 650,000 rows. Each row holds the probability that the examiner will find a conflict, plus up to 10 earlier marks ranked by how likely the examiner is to cite them. A miner may give one default probability and no marks to the applications it does not forecast. Our own table for week 2920 does that for 70% of its rows: opposed applications, which are never scored, and those too far from a decision. The forecasts stay off the chain: it gets a hash of the table's Merkle root and the miner's own hotkey, so a copied seal is worthless to anyone else.
2. **Draw.** When INPI decides an application, a public random beacon (drand) picks which of the last 12 weekly tables is scored for it. So a miner must keep every weekly table good, not only the latest one.
3. **Reveal.** The miner reveals that one row with its Merkle proof. Rows for undecided applications are not revealed, so a copier learns almost nothing it can use.
4. **Score.** e = (p − y)² + y × (1 − AP@10), in exact integers. Here p is the forecast probability, and y is 1 for a conflict and 0 otherwise. AP@10 is 1 when the cited marks head the list, and 0 when none of them is on it. An honest probability and the best ranking give the lowest expected error.
5. **Crown.** A challenger takes the crown only if its total error is at least 3% lower than that of the current leader, called the head. That margin must still hold after removing any one of the 20 largest trademark agents, any one of the 20 largest applicants, any one goods class, or the two classes in which the challenger gains most. The leader gets all the weight until somebody beats it.

No miner code runs on the validator. No one in the subnet writes or holds the answer key: government examiners make the decisions, and the gazette publishes them only after the forecasts are sealed. Every weight can be recomputed from public files and the chain ([what that proves, and what it does not](docs/TESTNET.md#7-check-the-validator)).

**Live on Bittensor testnet as NetUID 756** (registered 22 December 2026). The reveals are published at [OoJae/clearance-reveals](https://github.com/OoJae/clearance-reveals).

## Evidence

Everything below comes from INPI's public files. The full audit is in [docs/AUDIT.md](docs/AUDIT.md), with the scripts in [audit/](audit/) and result files in [docs/audit_results/](docs/audit_results/).

| Check | Result |
|---|---|
| Conflict refusals parsed with their cited marks (105 weeks) | 99.996% |
| Hand audit of parsed labels | 175 of 175 correct |
| Later decisions that were on our rebuilt list of waiting applications | 99.97% |
| INPI's case database shows a decision before the gazette | never: 0 of 148 the day before, all 148 after publication |
| Conflict refusals with an opposition filed before them | 10.2%, flagged and excluded |
| Two-year replay: CPU model vs exact-name baseline | 21.2% vs 2.6% of error removed |
| Two-year replay: how often the model's ten marks include one that the examiner cited | 54%, vs 5% for exact names. An [ordinary similarity search](audit/similarity_baseline.py) reached 33% on 2,000 of these conflicts, where the model had 55% |
| Two-year replay: how often applications were blocked | 47% of the tenth rated riskiest, 23% of all, 7% of the tenth rated safest |
| Crowns won by luck in 960 simulated tests between equally good miners | 0 |

### Full-protocol replay

[`clearance/sim.py`](clearance/sim.py) runs the real pipeline over 104 real gazette weeks (RPI 2815 to 2918, December 2024 to December 2026), with real drand beacons:

- real weekly queues;
- full sealed tables and Merkle roots;
- beacon-drawn weeks;
- reveals, proof checks and gates;
- the crown test and the u16 weights.

Each week scores a random sample of 250 decisions, 26,000 in all.

| Miner | What it does | Result |
|---|---|---|
| R0 (owner, starting head) | Exact name match in the same class | Dethroned at the first weekly look |
| **R1** | CPU retrieval plus a learned ranker | **Crowned at the first look (D = 0.071), 100% of weight for two years** |
| R1 variant | Equal skill, trained differently, enters a month later | Never crowned (0 of 99 looks) |
| Clone | Copies R1's tables on a second hotkey | Never crowned (0 of 99) |
| Firm insider | R1, plus every outcome of the largest trademark agent before it is published | Never crowned; that firm is only 2% of items, under the 3% margin |
| **Class insider** | R1, plus every outcome in Nice class 35 (24% of items) before it is published | **Error 0.232 against R1's 0.319. Without the leave-one-group rule it would have been crowned at 96 of 99 looks; with it, 0** |
| Withholder | R1, but hides the reveals it got wrong | 4,994 hidden reveals scored as worst case; never crowned |
| Late sealer | R1's tables, committed after the deadline | Every item fails the precedence gate |
| Wrong queue | R1's tables over a queue missing 1% | Every item fails the queue gate |
| Always "no conflict" / the average rate | The same answer for every application | Never crowned |

The replay runs off chain. On testnet, miner pay for hotkeys under the owner's wallet, our own model included, is burned by the chain ([what the owner can and cannot do](docs/OWNER.md)).

A look is one weekly crown test. D is the lead that the test accepts as proven: it must be at least 0.03, about 3%. The replay takes about 17 minutes on a laptop. Full results: [`docs/audit_results/protocol_replay_ledger.md`](docs/audit_results/protocol_replay_ledger.md).

## Mine or check

- **Mine:** [docs/MINER.md](docs/MINER.md) goes from a 112 MB download to a backtested forecaster in about half an hour.
- **Check the validator:** one command downloads about 8 MB of results and recomputes every score, the crown and the weights. The first run also fetches Python and three packages, about 100 MB. Run it from a copy of this repository, on a Mac or a Linux computer with [uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
git clone https://github.com/OoJae/clearance-subnet && cd clearance-subnet
uv run --isolated --no-project --python 3.12 --with numpy --with pandas --with pyarrow \
    python -m clearance.verify --url https://raw.githubusercontent.com/OoJae/clearance-reveals/main/rehearsal-2919
```

uv brings its own Python. Without uv, any Python 3.12 with numpy, pandas and pyarrow runs the same `python -m clearance.verify` line. The last line printed must say `"problems": 0`. If it says `"stopped"`, there is no result yet, and it gives the reason. Until the first live issue is scored on 2 January 2027, this checks our last rehearsal, on a private chain. After that, put `verify` in place of `rehearsal-2919` to check the live validator.

A way to trick the scoring is as welcome as a better forecast: see [how to report one](docs/MINER.md#found-a-way-to-trick-the-scoring).

## Quickstart

In the same folder. The first line installs everything, with bittensor, and the second runs the tests:

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev,miner]"
.venv/bin/python -m pytest -q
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
| [`clearance/protocol/weights.py`](clearance/protocol/weights.py) | The leader's weight as a u16 vector |
| [`clearance/rpi/`](clearance/rpi/) | Hash-pinned gazette parser (the audited one), labels, canonical queue Q_w |
| [`clearance/archive.py`](clearance/archive.py) | Live gazette archive: fetch each new weekly issue, pin its SHA-256, rebuild the tables |
| [`clearance/download.py`](clearance/download.py) | One download with a time limit and a size limit, safe for the addresses that miners choose |
| [`clearance/miner/table.py`](clearance/miner/table.py) | Seal, store and reveal a weekly table |
| [`clearance/miner/run.py`](clearance/miner/run.py) | Reference miner: seal every week, reveal after every decision issue, publish |
| [`clearance/miner/forecast.py`](clearance/miner/forecast.py), [`forecast_r1.py`](clearance/miner/forecast_r1.py) | Base rate, R0 (exact name match, the owner's starting head) and R1 (retrieval plus a learned ranker), the open model that miners can start from |
| [`clearance/miner/publish.py`](clearance/miner/publish.py) | Commit and push reveals to a git mirror ([clearance-reveals](https://github.com/OoJae/clearance-reveals)) |
| [`clearance/validator/`](clearance/validator/) | Gates and scoring, the crown state machine, and the weekly live cycle (`run.py`) |
| [`clearance/verify.py`](clearance/verify.py) | Recompute every archived score, crown and weight from the gazette, drand, the mirrors and the chain |
| [`clearance/deliver.py`](clearance/deliver.py) | A firm's own rows from a sealed table, each with its proof, and the check of such a file |
| [`clearance/chain.py`](clearance/chain.py) | bittensor 11.3 adapter: channel commitments (16 rotating channels), weights, drand; dry-run by default |
| [`clearance/bundle.py`](clearance/bundle.py) | A small archive without names, enough to check a validator on any machine: 1.5 MB, plus the leaders' proven forecasts |
| [`clearance/starter.py`](clearance/starter.py), [`examples/`](examples/) | Starter pack and an example forecaster for new miners ([guide](docs/MINER.md)) |
| [`clearance/attacks.py`](clearance/attacks.py) | Live attack miners: copy the leader, seal late, always "no conflict" |
| [`clearance/report.py`](clearance/report.py) | Results page in Portuguese and English, and the attack ledger |
| [`clearance/sim.py`](clearance/sim.py) | Historical replay of the full protocol with reference and attack miners |
| [`scripts/localnet_rehearsal.py`](scripts/localnet_rehearsal.py) | Full weekly cycle on a private subtensor chain (runtime 600) with dev keys |
| [`scripts/attack_rehearsal.py`](scripts/attack_rehearsal.py) | The three attack miners against the reference miners on a private chain |
| [`docs/TESTNET.md`](docs/TESTNET.md) | Testnet runbook: wallet, subnet, archive, mirror, the processes, verification |

## Design decisions

- **The rules for writing a table:**
  - The table must cover the canonical queue, the common list of waiting applications: every published word mark, or mixed mark (words and an image), filed directly in Brazil and not yet decided or closed. A table built on any other list fails the queue gate.
  - Each application has one fixed place in the table, so a miner cannot enter several answers for it and use the best one.
- **Sealing deadline:** Saturday 03:00 UTC, before INPI's weekly open-data dump. The audit found that this file does not show any outcome early. For 0.3% of decisions it shows that one is near.
- **Withholding:** a missing, late or unverifiable row scores the worst possible error for its outcome, so withholding never helps.
- **Joining, pausing and leaving:** the leader and a challenger are compared only on the weeks since both had joined. For the leader, a missed week counts as the worst case. So does, for everybody, a week that the validator has already counted as sealed in time and that is then sealed again. For a challenger, a missed week counts as the worst case until its next seal is scored. From that seal on it starts again, as if it were new. **Known limit:** a newcomer can drop a bad first week in the same way, by sealing it again after the deadline. A new hotkey would do the same for it. A challenger that is no longer registered leaves the test. When the leader is no longer registered, the owner's baseline takes its place. The baseline also stays in the test after it has been beaten. So a leader that stops sealing loses the crown after a few weeks even if nobody else mines, and while the baseline leads, nobody is paid. Swift Bot Labs found that gap in a free check of our scoring, before the first live scoring.
- **Several winners in one week:** the crown goes to the one that sealed first, unless a later one passes the same test against that one too. All other tests go on, now against the new leader. A leader that hands the crown to a second hotkey of its own gains little: in our simulations that held up a miner at least 4% better by one week at most when the second hotkey had sealed for as long as the first, and by up to three weeks when it had started late. **Known limit:** a second hotkey that started late did keep out a miner only 3.5% better, for all 26 simulated weeks.
- **Insiders:** early knowledge of one large agent's, one large applicant's, one class's or two classes' outcomes should not be enough to win the crown. In a replay of two years of real decisions, five insiders who knew one or two classes, 10% to 37% of all decisions, won 0 of 8 tests each. Before the two-class rule, the four who knew two classes won 29 of 32: Swift Bot Labs found that leaving out one class at a time was not enough. The rule costs honest better miners little: most win as early as before, some a few weeks later (at most two in our tests, five in theirs). **Known limit:** an insider of three large classes won 5 of 8 tests, after 4 to 8 weeks.
- **Only the leader is paid.** Until 25 December 2026, past winners kept some pay for weeks after they lost the crown. A leader could renew that pay by losing on purpose, again and again, to a second hotkey of its own. [Loophole](https://github.com/mryavascann/loophole), another subnet in this hackathon, found this by reading the rule and told us privately. We removed that pay the same day, before the first live scoring.
- **Determinism:**
  - All arithmetic is integer, or 40-digit decimal through libmpdec.
  - The bootstrap uses PCG64's raw stream, seeded from SHA-256 of the drand randomness.
  - The look thresholds are pinned integers.

  Any validator can reproduce any other's weights bit for bit from the same files.
- **Why not plain AP@10 with a "no conflict" token**, as first designed: in the replay, the best forecaster placed "no conflict" first on 100% of applications, so that rule never paid for predicting refusals.

## Status

**Judging the hackathon?** [docs/JUDGES.md](docs/JUDGES.md) lists the evidence for each criterion and what is still missing, and the [project page](https://oojae.github.io/clearance-subnet/) gives the overview. You can [look up an application](https://oojae.github.io/clearance-subnet/lookup.html) there by its number. The [pitch (PDF)](docs/clearance-pitch.pdf), the [go-to-market plan](docs/GO_TO_MARKET.md), the note on [data and privacy](docs/DATA.md) and the [project proposal](docs/PROPOSAL.md) are next to it.

**Working end to end on a private chain** (a local subtensor built from the testnet branch, runtime 600, with past gazette issues 2915 to 2919): miners seal full tables and commit them on chain, publish reveals after the drand beacon, and the validator checks every proof, scores, runs the crown test and sets weights.

In the rehearsal of 19 December 2026, the owner's R0 baseline started as head and two miners challenged it:

| Issue | Scored items | R0 (owner) | R1 | Base rate | Result |
|---|---|---|---|---|---|
| 2918 | 8,323 | 0.390 | **0.316** | 0.399 | R1 crowned at its first look (D = 0.175); all weight moves to R1 |
| 2919 | 9,045 | 0.373 | **0.330** | 0.406 | R1 keeps the head |

Figures are mean error, lower is better. [`clearance.verify`](clearance/verify.py) then recomputed the commitments, timing, scores, crown and weights from the gazette, drand, the reveals and the chain, with no mismatch. The deadlines were shifted, because the commitments were made after those issues had been published; each table was still fitted only on data up to its own week.

**Live on testnet: NetUID 756**, registered on 22 December 2026 at block 8,715,782 and started five blocks later ([runbook](docs/TESTNET.md)). Eight miners are registered. The first five belong to the subnet's owner:

- UID 0: the owner's R0 baseline, the starting head. The validator signs with the same hotkey.
- UID 1: the R1 challenger.
- UIDs 2 to 4, since 23 December 2026: three attack miners. One copies another miner's seal, one seals after the deadline, and one always says "no conflict".
- UID 5, since 25 December 2026: the first outside miner, run by Mohammed / Temp3st ([KINGots7](https://github.com/KINGots7)), who builds [GlassBox](https://github.com/KINGots7/glassbox-subnet) for the same hackathon. It is a swap: the owner ran a round on GlassBox in return.
- UIDs 6 and 7, since 30 and 31 December 2026: two more outside miners. UID 6 is a swap with another team in the hackathon. Both sealed week 2921 in time, so their first score comes with issue 2922.

R0 is scored but never earns weight. From the first scored issue on, while no miner has beaten it, all weight goes to UID 0, the burn UID. The owner's account does earn the owner's and the validator's share of emissions, which on testnet has no money value.

Sealing started with gazette issue 2920 (22 December 2026). The first scored issue is 2921 (29 December). It was scored on 2 January 2027, and the first live weights went on chain the same morning, in block 8,792,964. Our model leads with an error of 0.329 on 9,375 decisions. The outside miner has 0.393 and the baseline 0.395. The copier and the late sealer got the worst score and no weight. Every miner is on the [results page](https://oojae.github.io/clearance-subnet/results/en.html).

**Attack rehearsal.** On a private chain, three attack miners ran against the reference miners for gazette issue 2919, with real tables and a deadline moved to the day of the rehearsal:

| Miner | Error | What happened | Weight |
|---|---|---|---|
| **R1** | **0.330** | Crowned | 100% |
| R0 (owner) | 0.373 | Baseline, never earns weight | 0% |
| Always "no conflict" | 0.458 | Valid, but never beats the leader | 0% |
| Copier (repeats R1's seal) | 1.229 | Proofs fail under its own hotkey | 0% |
| Late sealer (knows every answer) | 1.229 | Sealed after the deadline | 0% |

Building the copier exposed a real hole. In the first version a seal was the bare Merkle root, so a copier could repeat the leader's seal and let the leader's own reveals answer for it. Seals are now bound to the hotkey. Two tables of week 2920 were sealed before that change, by UIDs 0 and 1. The code names both, each with its hotkey. Under any other hotkey a copy of them is void, in the old format or the new one.

**Next:** three gazette issues are scored live before the hackathon closes on 19 January 2027 at 15:59 UTC: 2921 (scored 2 January), 2922 (9 January) and 2923 (16 January). Each will be checked with `clearance.verify` against the testnet archive.

## Data and licence

INPI publishes the gazette (RPI) and its open-data files free of charge. The subnet publishes hashes, process numbers, revealed forecasts and scores. The starter pack and the results page also show mark names and goods classes, and the audit's hand-checked sample shows mark names. The files for checking the validator hold each outcome with the marks that were cited, one goods class, and codes in place of the agent and the applicant: they show which applications share one, but not its name. The subnet does not publish applicants, agents or goods descriptions. Code licence: MIT, see [LICENSE](LICENSE). The three fonts of the project page are under the SIL Open Font License; each licence is next to its font in [page/static/fonts](page/static/fonts).

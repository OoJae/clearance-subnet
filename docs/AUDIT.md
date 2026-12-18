# Clearance data audit: INPI lane

18 December 2026. Every number below was produced from INPI's free public files by the scripts in [audit/](../audit/). Commands to reproduce them are at the end.

## Verdict: GO

Clearance passes every go or no-go check set before the audit. The audit changes the design in two ways:

- **The score becomes two parts.** Each forecast now carries a conflict probability, scored by Brier, and a ranked list of earlier marks, scored by AP@10 on conflicts only. Under the original rule, AP@10 with a "no conflict" token, the best forecaster put "no conflict" first on every single item, so the subnet would never have paid for predicting refusals.
- **Tables are sealed before INPI's Saturday open-data dump.**

Six smaller labelling fixes are listed under "Changes to the design".

## Go or no-go

| Check | Bar set in advance | Result | Verdict |
|---|---|---|---|
| Conflict refusals parse with a cited mark | at least 97% (no-go under 90%) | 169,946 of 169,953 (99.996%) in the 105 issues RM2815–2919. At least 99.2% in every year from 2013 to 2026 | PASS |
| Hand audit | 100 refusals checked by hand | 175 of 175 correct: 100 conflict refusals, 25 other refusals, 50 suspensions. Zero errors in 100 bounds the error rate at about 3% (95% confidence) | PASS |
| Rebuilt pending queue covers decided items | at least 95% | 99.97% pooled over 104 weeks; worst week 99.69% | PASS |
| INPI's online database (pePI) shows decisions before the gazette | must not | 0 of 148 cases decided in RM2919 differed from undecided cases the day before publication. After publication, 148 of 148 showed their outcome (positive control) | PASS |
| INPI's weekly open-data dump shows decisions before the gazette | must not | No outcome signal: approval share in the dominant status is 0.75 against a 0.746 base rate. A faint timing hint covers 0.3% of next-week decisions | PASS, with sealing before Saturday |
| Labels that come from an opposition | under about 30%, and separable | 10.2% of conflict refusals had an opposition filed before the decision. They are flagged and excluded | PASS |
| Simple baseline already too good | no-go if at least 0.85 AP@10 | R0 (exact name match) scores 0.721, below even always-"no conflict" at 0.772. On refusals it scores 0.027 | PASS |
| Better model beats the baseline | must win, with the confidence interval excluding 0 | R1 beats R0 by +0.141 AP@10 on conflicts, meaning refusals plus suspensions (95% CI 0.134 to 0.147). Under the two-part score it removes 21.2% of the error (CI 20.5% to 22.0%), against 2.6% for R0 | PASS |
| Room left above the better model | must leave headroom | 35% of cited marks never reach R1's candidate list, although 99.97% are in its register. Conflict AUC is 0.68. Ranking AP on conflicts is 0.32 | PASS |
| False-crown rate | measured and published | 0 crowns in 960 null trials under each scoring rule (95% CI 0 to 0.4%) | PASS |
| Power to crown a real improvement | measured | R1 is crowned over R0 in 24 of 24 windows at the first weekly look. An equal-skill copy is never crowned. Improvements of about 5% to 6% are crowned at least 90% of the time within 12 weeks, at 250 items a week | PASS |

## The data

- **Archive.** 1,049 weekly issues downloaded and hash-pinned in [rpi_manifest.csv](audit_results/rpi_manifest.csv):
  - 700 XML issues, RM2220–2919 (23 July 2013 to 15 December 2026), with no unknown XML tags;
  - 349 text-format issues, RM1700–2219.
- **Tables.** 18.8M events, 12.6M mark records and 3.87M published applications. 2.65M of those applications have a first merit decision.
- **Register.** INPI's open-data dump of 12 December 2026 lists 6.73M processes. 6.43M have a name, 5.65M a Nice class, and 2.37M are in force. It fills in older marks that the XML archive never published.
- **A typical week** (RM2815–2919, eligible items only):
  - 5,136 approvals, scored as "no conflict";
  - 1,342 conflict refusals, never fewer than 445 in a week;
  - 230 suspensions naming an earlier mark.

  "No conflict" is 76.6% of eligible items.
- **Citations.** A refusal cites a median of 1 earlier mark; p95 is 3.
- **Decision lag.** The median is 78 issues (about 18 months) after publication; p5 is 71 and p95 is 83. The queue is close to first-in, first-out, so a forecast made today covers decisions 71 to 83 weeks out.

## Replay: does a better model clearly win, and is there room left?

**Setup.**
- Training: 13,000 items decided in RM2763–2814 (one year).
- Test: 26,000 items decided in RM2815–2918 (two years).
- Both draw 250 items per week.
- Every forecast uses only what was public before its decision week:
  - register entries become visible when first published or granted;
  - candidates must have been filed before the item;
  - models and thresholds are fitted on the training year only;
  - the item-level model sees only out-of-fold pair scores.
- The full run takes 15 minutes on the M5 laptop, peaking at 10.6 GB.

**Models.**
- **Climatology:** always "no conflict", with the training conflict rate (23%) as its probability.
- **R0:** an exact normalised name match in a shared Nice class, as of the decision; otherwise "no conflict".
- **R1:**
  - retrieves candidates from a 5.82M-name register by character trigrams within Nice-class partitions, by tokens, and by a Portuguese phonetic key (BuscaBR);
  - ranks them with a gradient-boosted model over 12 pair features;
  - adds an item-level conflict probability.

  It runs on CPU only.

| | Climatology | R0 | R1 |
|---|---|---|---|
| AP@10 with "no conflict" token, all items | 0.772 | 0.721 | **0.814** |
| AP@10, conflict refusals (5,034) | 0 | 0.027 | **0.185** |
| AP@10, suspensions (906) | 0 | 0.134 | **0.176** |
| Two-part error (lower is better) | 0.405 | 0.394 | **0.319** |
| Skill vs climatology, two-part | 0 | 2.6% | **21.2%** |
| Conflict probability: Brier / AUC | 0.176 / 0.50 | 0.176 / 0.53 | **0.163 / 0.68** |
| Ranking AP@10 on conflicts | 0 | 0.043 | **0.320** |

**What it shows.**
- **Exact matching is nearly useless.** R0 fires on 14% of approvals and 20% of conflicts. One likely reason is that many exact matches are the applicant's own earlier marks, which examiners do not cite.
- **The cited mark is usually a near-variant.** That fits the earlier finding that only 3% to 6% of citations share the exact name.
- **R1 wins clearly.** Every confidence interval excludes zero by a wide margin.
- **There is a lot of room above R1.** That is what a subnet needs: a hard task with a cheap check. Things an outside miner can add:
  - **Candidate recall:** 35% of cited marks never reach R1's candidate list, although 99.97% are in its register.
  - **Owner matching:** dropping the applicant's own marks.
  - **Goods and services text:** spec similarity, not just Nice class.
  - **Figurative elements:** the Vienna codes.
  - **Translations and transliterations.**
  - **Examiner and class habits.**
  - **Pending marks:** the "not yet decided" earlier marks INPI lists.

**The scoring-rule finding.**
- Under AP@10 with a "no conflict" token, R1's tuned policy put "no conflict" first on 100% of items. Approvals are 77% of items, so moving a candidate above "no conflict" pays only when that single mark is more than 50% likely to be cited, which almost never happens.
- The old rule therefore scored only the ranking below rank 1. The most valuable signal for a buyer, "will my application be refused?", earned nothing.
- The two-part score fixes this:

  e = (p − y)² + y × (1 − AP@10 of the ranked earlier marks)

  Here y = 1 for a conflict refusal or suspension, and p is the forecast conflict probability.
- **Both parts are proper.** A truthful probability and the best ranking minimise the expected error, so there is nothing to game, and no token is needed.
- **It is cheap to check.** With p in thousandths, the validator can compute it in integer arithmetic.

A first replay had a stacking leak of my own making: the item model was trained on in-sample pair scores, which left its conflict probability miscalibrated (AUC 0.64, Brier skill −2.5%). Cross-fitting fixed it. The first run is kept in [replay_v1_summary.json](audit_results/replay_v1_summary.json) for the record.

## Crown simulation

The crown rule:
- **Statistic:** the bootstrap lower bound of ln(Σ head error / Σ challenger error).
- **Robustness:** that bound is minimised over removing nothing, each of the 20 largest trademark agents, each of the 20 largest applicants, and each Nice class.
- **Bootstrap:** resampling is clustered by trademark agent.
- **Decision:** a challenger is crowned at the first weekly look where the bound is at least 0.03, with O'Brien–Fleming-shaped looks over 12 weeks.
- **Windows:** 24 twelve-week windows across the two-year test.

| | AP@10 rule | Two-part rule |
|---|---|---|
| False crowns in the null: two equal-design models, roles swapped at random per item | 0 of 960 | 0 of 960 |
| R1 over R0 | 24 of 24, at week 1 | 24 of 24, at week 1 |
| R1 over always-"no conflict" | 24 of 24, at week 1 | 24 of 24, at week 1 |
| R1 over an equal-skill variant trained on other data | 0 of 24 | 0 of 24 |
| Error reduction crowned at least 90% of the time within 12 weeks | 5.1% (91%, median week 8) | 5.7% (98%, median week 7) |
| Reductions near the 3% margin | 3.4%: crowned 7% of the time | 3.9%: 21%. 2.9%: never |

The simulation uses 250 items a week. A live week has about 6,700 eligible items, so live confidence intervals will be roughly five times narrower and real improvements will be crowned sooner. The 3% margin then becomes the main guard against noise. Full results are in [crown_sim_two_part.json](audit_results/crown_sim_two_part.json) and [crown_sim_ap10.json](audit_results/crown_sim_ap10.json).

**Full-protocol replay.** The same two years were also replayed through this repository's code, with real weekly queues, full sealed tables, real drand beacons, Merkle proofs, gates, crown state and weights.

- R1 took the crown from R0 at the first look and held all the weight.
- No attack miner earned anything.
- One insider knew every outcome in Nice class 35, 24% of items, before publication. It would have been crowned at 96 of 99 looks without the leave-one-group rule. With the rule it won none.

The ledger is in [protocol_replay_ledger.md](audit_results/protocol_replay_ledger.md).

## Leak tests in detail

### pePI, INPI's online case database

500 cases, drawn to over-represent applications likely to be decided in RM2919 or RM2920, were fetched twice through pePI's anonymous search.

| Snapshot | Cases decided in RM2919 | What pePI showed for them |
|---|---|---|
| Monday 14 Dec, about 08:00 BRT, one day before RM2919 | 98 approvals, 44 refusals, 6 suspensions | 144 "Aguardando exame de mérito", 4 "Para liberar para exame de mérito". These statuses are also typical of undecided cases. Every detail page said "updated until 08/12/2026, RPI 2918" |
| Friday 18 Dec, after RM2919 | same 148 | 98 of 98 approvals "Aguardando processamento da concessão", 44 of 44 refusals "Aguardando apresentação e exame de recurso contra o indeferimento", 6 of 6 suspensions "Aguardando fim de sobrestamento". Detail pages said "updated until 15/12/2026, RPI 2919" |

pePI changes only after the gazette is published, and the Friday snapshot shows the scraper would have seen the change. The same two snapshots are 8-day and 4-day-ahead leak tests for RM2920 (22 December) and can be scored once it is out. The full result is in [pepi_leak_2919.json](audit_results/pepi_leak_2919.json).

### Open-data dump

INPI publishes a full dump every Saturday. The 12 December dump was compared with RM2919, published three days later. Full result in [leak_open_data.json](audit_results/leak_open_data.json).

- 8,881 of the 9,398 RM2919 decisions sat in status IPAS006, "Aguardando prazo de apresentação de oposição". That is INPI's resting status for any unopposed pending application. 75% of them were approvals, the same as the week's 74.6% base rate, so the status reveals nothing about outcome.
- 27 decisions (0.3%) showed "Em exame de mérito" three days early. That reveals timing, not outcome.
- Sealing before the Saturday dump closes even this.

### Oppositions

An opposing owner could be the source of the examiner's citation, which would make the label an echo of public information rather than an examiner's judgement. 10.2% of conflict refusals in the window had an opposition notice (IPAS423) in or before the decision issue. For other outcomes the rate is 2.2% to 6.2%. Those items are excluded from scoring.

## Changes to the design from the audit

1. **Two-part score** (above). Each leaf of a miner's sealed table carries the process number, a conflict probability in thousandths, and up to 10 ranked earlier process numbers.
2. **Seal before Saturday.** A week's tables must be committed before INPI's Saturday open-data dump.
3. **Withdrawals end an item.** A petition with service code 3831 (IPAS270) is a total withdrawal, and IPAS404 is archiving by INPI itself. Both are now terminal. A pePI spot check found 14 "pending" cases that were really withdrawn, all of them this code.
4. **Suspension labels include petitions.**
   - 30% of suspensions name their blocking mark only as "Petição … Referente ao processo N", a cancellation or nullity action against the earlier mark, and not in the structured list.
   - Adding them takes suspensions with a named blocker from 80.3% to 99.57%.
   - A free-text fallback for the last 0.43% is written and goes in at the next table rebuild.
5. **"Not yet decided" earlier marks are kept apart.** 15% of conflict refusals (25,809) also list earlier applications that are still undecided ("anterioridades, ainda não decididas"). They go in an extended label. The main score uses only marks the examiner cited as decided.
6. **Hashes are pinned on first fetch.** INPI sometimes re-uploads a zip after publication. The validator records the zip and content hashes the first time it sees an issue, and scores only against those.
7. **The queue has no age cap.** With a 104-issue look-back, two weeks dropped to 94% and 97% coverage when INPI cleared a batch of old cases in October 2026. Defining the queue as every published, undecided, non-terminal national application gives 99.97%.
8. **Rectifications and annulments.** Rectification notices (IPAS654, 658 and 775) can add earlier marks after the fact, and annulments (IPAS402 and 403) can reverse a decision. Scoring uses the first merit decision only, and later corrections are logged, not re-scored.
9. **Starter kit for miners.** The open-data register goes into the starter kit, so an outside miner starts with the same 5.8M-name register R1 uses.

## Risks found

- **ia-Marcas.** INPI's AI filing form with conflict alerts went live around 9 December 2026 (Portaria 106/2026). If applicants clear conflicts before filing, refusal rates may fall. The subnet's answer is to publish the only forward-sealed accuracy number, and to score ia-Marcas itself if it can be queried.
- **Outsourced search.** INPI's 2026 action plan adds an outside trademark-search contractor. A change in examiners' search tools could shift citation habits, so the model has to keep learning week by week, which suits a live subnet.
- **Licence.** Resolução INPI 22/2013 allows reproduction of the RPI only for non-profit purposes. Whether it is still in force has not been confirmed. Until it is, the subnet should publish hashes, scores and process numbers, not republish gazette text.
- **Internal workflow statuses in open data.** The dump exposes internal statuses. Today they carry no outcome signal, but INPI could add one. The leak test is cheap and should run every week.

## Reproduce

From a working directory holding `audit/` (these scripts) and a `data/` folder for downloads, with Python 3.12, numpy, scipy, scikit-learn, pandas, pyarrow and lxml:

```
audit/fetch_rpi.sh 2919 1700 1 0 data/rpi/zip
audit/.venv/bin/python -I audit/rpi_parse.py data/rpi/zip data/rpi/parsed
audit/.venv/bin/python -I audit/rpi_parse_txt.py data/rpi/zip data/rpi/parsed_txt
audit/.venv/bin/python -I audit/build_tables.py data/rpi/parsed data/rpi/parsed_txt data/rpi/tables_full
audit/.venv/bin/python -I audit/build_items.py data/rpi/tables_full
audit/.venv/bin/python -I audit/build_open_register.py data/inpi_open/marcas_2026-12-12.zip data/rpi/tables_full/open_register.parquet
audit/.venv/bin/python -I audit/audit_metrics.py data/rpi/tables_full research/audit/metrics.json --from-issue 2815
audit/.venv/bin/python -I audit/leak_open_data.py data/rpi/tables_full data/rpi/tables_full/open_register.parquet 2026-12-12 2919 research/audit/leak_open_data.json
audit/.venv/bin/python -I audit/pepi_score.py data/rpi/tables_full 2919 research/audit/pepi_leak_2919.json data/pepi/snap1_mon14 data/pepi/snap3_fri18
audit/.venv/bin/python -I audit/replay.py data/rpi/tables_full research/audit/replay --open-register data/rpi/tables_full/open_register.parquet
audit/.venv/bin/python -I audit/crown_sim.py research/audit/replay/predictions.parquet research/audit/crown_sim_two_part.json --score two_part
audit/.venv/bin/python -I audit/crown_sim.py research/audit/replay/predictions.parquet research/audit/crown_sim_ap10.json --score ap10
```

The pePI snapshots (`audit/pepi_sample.py`, `audit/pepi_snapshot.py`) query a live service, so they can be repeated only for future issues.

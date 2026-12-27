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
- **Decision lag.** The median is 78 issues (about 18 months) after publication; p5 is 71 and p95 is 83. The queue is close to first-in, first-out, so a forecast made at publication covers decisions 71 to 83 weeks out. This is the two-year figure. The wait has been getting shorter, to about 16 months in the latest issues, and since November 2026 INPI also decides some young applications early.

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
9. **Starter pack for miners.** An outside miner starts from a 112 MB pack: the waiting applications with their names and goods classes, the last 92 issues of decisions, every refusal and suspension since 2013 with the marks it cites, and 5.5M earlier marks from the gazette. The open-data register is not in the pack. R1 also reads that register, the agent and the filing date, so R1 needs the full archive. (Corrected on 24 December 2026: this point used to say that the pack held the register.)

## Risks found

- **ia-Marcas.** INPI's AI filing form with conflict alerts went live around 9 December 2026 (Portaria 106/2026). If applicants clear conflicts before filing, refusal rates may fall. The subnet's answer is to publish the only forward-sealed accuracy number, and to score ia-Marcas itself if it can be queried.
- **Outsourced search.** INPI's 2026 action plan adds an outside trademark-search contractor. A change in examiners' search tools could shift citation habits, so the model has to keep learning week by week, which suits a live subnet.
- **Licence.** Resolução INPI 22/2013 allows reproduction of the RPI only for non-profit purposes. Whether it is still in force has not been confirmed. Until it is, the subnet should publish hashes, scores and process numbers, not republish gazette text. (Note of 24 December 2026: the starter pack and the results page also show mark names, goods classes and dates, because miners need them. They show no applicants, agents or goods descriptions.)
- **Internal workflow statuses in open data.** The dump exposes internal statuses. Today they carry no outcome signal, but INPI could add one. The leak test is cheap and should run every week.

## Reproduce

Run everything from the repository folder, on a Mac or a Linux computer, in the environment that the README's Quickstart makes (`.venv`). Git ignores `data/`.

### Build the archive

Start here too if you mine or validate and do not want to trust the starter pack. The archive takes about 14 GB of disk. The open-data file takes 2.5 GB more, and only R1 reads what is built from it. Without R1, leave out step 2 and the line with `build_open_register` in step 3.

**1. Download the gazette:** 1,049 issues, 3.5 GB. Each file is checked against the hash in [rpi_manifest.csv](audit_results/rpi_manifest.csv). Run this again until it prints nothing. If one number never succeeds, open an [issue](https://github.com/OoJae/clearance-subnet/issues): the queue is only right with all of them.

```bash
.venv/bin/python - <<'EOF'
import csv, os, time
from clearance import archive
pins = {r["n"]: r["zip_sha256"] for r in csv.DictReader(open("docs/audit_results/rpi_manifest.csv"))}
for n in pins:
    if not os.path.exists(f"data/rpi/zip/RM{n}.zip"):
        if archive.fetch_issue(int(n), "data/rpi", pins) is None:
            print("not fetched:", n, flush=True)
        time.sleep(1)
EOF
```

**2. For R1 only: download the open-data file** (2.5 GB, from [INPI's open-data page](https://dadosabertos.inpi.gov.br/index/marcas)). If it stops, run it again and it continues:

```bash
curl -fL -C - --create-dirs -A "Mozilla/5.0 (research-client)" -o data/inpi_open/marcas.zip \
    https://dadosabertos.inpi.gov.br/download/marcas/marcas.zip
```

**3. Build the tables:**

```bash
.venv/bin/python -I audit/rpi_parse.py data/rpi/zip data/rpi/parsed
.venv/bin/python -I audit/rpi_parse_txt.py data/rpi/zip data/rpi/parsed_txt
.venv/bin/python -I -m clearance.rpi.tables data/rpi/parsed data/rpi/parsed_txt data/rpi/tables_full
.venv/bin/python -I -m clearance.rpi.items data/rpi/tables_full
.venv/bin/python -I audit/build_open_register.py data/inpi_open/marcas.zip data/rpi/tables_full/open_register.parquet
.venv/bin/python -I scripts/bootstrap_archive.py data/rpi data/live
```

The two `clearance.rpi` steps need about 5 GB of memory. The open register needs the most: about 14 GB, estimated from a smaller run. The last step makes `data/live`, which links to `data/rpi`, so keep both.

**4. Use it.** Run your miner with `--data data/live` and no `--pack-url`. It fetches every later issue itself. If you have mined with the starter pack, first run `cp -R mydata/miner data/live/`: it holds your sealed tables. In a dry run, the `queue_hash` it prints must equal the one in the current [pack.json](https://github.com/OoJae/clearance-reveals/releases/latest/download/pack.json).

### Repeat the audit

```bash
mkdir -p data/audit
.venv/bin/python -I audit/audit_metrics.py data/rpi/tables_full data/audit/metrics.json --from-issue 2815
.venv/bin/python -I audit/leak_open_data.py data/rpi/tables_full data/rpi/tables_full/open_register.parquet 2026-12-12 2919 data/audit/leak_open_data.json
.venv/bin/python -I audit/pepi_score.py data/rpi/tables_full 2919 data/audit/pepi_leak_2919.json data/pepi/snap1_mon14 data/pepi/snap3_fri18
.venv/bin/python -I audit/replay.py data/rpi/tables_full data/audit/replay --open-register data/rpi/tables_full/open_register.parquet
.venv/bin/python -I audit/crown_sim.py data/audit/replay/predictions.parquet data/audit/crown_sim_two_part.json --score two_part
.venv/bin/python -I audit/crown_sim.py data/audit/replay/predictions.parquet data/audit/crown_sim_ap10.json --score ap10
```

Two inputs cannot be downloaded again:

- **The open-data file of 12 December 2026.** INPI's page offers only the latest one. With a later file, R1's figures may differ a little, and the leak test needs that file's date and the first issue published after it.
- **The pePI snapshots.** `audit/pepi_sample.py` and `audit/pepi_snapshot.py` query a live service, so they can be repeated only for future issues.

The audit itself downloaded the issues with `audit/fetch_rpi.sh`, and built the tables with `audit/build_tables.py` and `audit/build_items.py`. The last of these needs over 25 GB of memory.

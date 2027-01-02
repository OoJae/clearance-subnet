# For the judges

Everything you need for the six criteria, with the evidence. All accuracy figures here are a **replay** of past decisions, unless a line says **live**. The pitch is [here as a PDF](clearance-pitch.pdf).

**Start with two minutes:** the [project page](https://oojae.github.io/clearance-subnet/), then the one-command check in the [README](../README.md#mine-or-check).

| Criterion | What we claim | Where to check | What is still missing |
|---|---|---|---|
| **Market and problem (15%)** | Brazil refused 132,455 trademark applications in 11 months of 2026. 489 representatives file 100 or more a year. We found nobody else who seals forecasts for the whole queue and publishes the score | [Go to market](GO_TO_MARKET.md) | A paying firm. Nobody has told us yet that they would pay |
| **Incentive mechanism (30%)** | The answer key is a government gazette that nobody in the subnet controls. Forecasts are sealed first, graded later, drawn by a public beacon. Eight attacks replayed over 104 weeks: all failed. One other still works: knowing three large classes in advance won 5 of 8 tests | [Replay table](../README.md#full-protocol-replay), [design decisions](../README.md#design-decisions), code in [`clearance/protocol/`](../clearance/protocol/) | A miner who knows three large classes in advance won 5 of 8 tests. A year of live weeks |
| **Fit for Bittensor (10%)** | A contest that outsiders can win: any miner with at least 3% less error than the leader takes all the weight. No miner code runs on the validator | [Miner guide](MINER.md), [what the owner can and cannot do](OWNER.md) | More outside miners. There are three today. One of them has been scored so far |
| **Technical execution (25%)** | Live on testnet NetUID 756 since 22 December 2026. Exact integer scoring, so every validator gets the same weights bit for bit. One command recomputes them, and compares the newest with the chain | [Testnet runbook](TESTNET.md), [checks on Linux and macOS](https://github.com/OoJae/clearance-subnet/actions), [the reveals](https://github.com/OoJae/clearance-reveals) | More live weeks. One is scored so far |
| **Scalability and sustainability (10%)** | One ordinary computer validates. A paid list for firms covers the costs without emissions at about 50 firms (assumed price) | [Go to market](GO_TO_MARKET.md#who-pays) | The price is untested |
| **Go to market (10%)** | Five firms get an offer of a free report on 7 January. Launch conditions are written down and public | [Launch conditions](GO_TO_MARKET.md#we-launch-on-mainnet-only-if) | Replies |

## Live timeline

| When (UTC) | What |
|---|---|
| 22 December 2026 | Subnet 756 registered. Week 2920 sealed by the baseline in block 8,716,967 and by our model in block 8,717,173 |
| 25 December | First outside miner seals, in block 8,737,929 |
| 29 December | Gazette 2921 publishes its decisions |
| 30 December, 12:00 | A public beacon draws the graded weeks. Miners open those rows |
| 30 and 31 December | Two more outside miners join and seal week 2921 |
| 2 January 2027, 03:00 | First live score: our model 0.329, the outside miner 0.393, the baseline 0.395 (error, lower is better). First weights in block 8,792,964 |
| 9 and 16 January, 03:00 | Second and third live scores |

The January scores test forecasts made one to three weeks ahead. The full 12-week draw starts in March.

## Questions we expect

**You own the validator and most of the miners. Why believe the scores?** You do not have to. The inputs are public and the arithmetic is exact, so you can recompute them. [What the owner can and cannot do](OWNER.md).

**Is the exact-name baseline a straw man?** It is weak, so we also tested an ordinary similarity search: it listed a cited mark in 33% of conflicts, against 55% for our open model on the same 2,000 cases, and 5% for exact names. The script is [`audit/similarity_baseline.py`](../audit/similarity_baseline.py).

**Does the model predict refusals?** It sorts them. The riskiest tenth was blocked 47% of the time, the average application 23%, the safest tenth 7%. It almost never goes above 50%. Most of its gain comes from naming the right marks.

**What if someone inside INPI mines?** The draw covers 12 weekly tables, so knowing next week's decisions reaches about 8% of the graded rows once all 12 exist. In January there are only one to three tables, so this defence is weak until March.

**Why Brazil?** It is the only office we checked that publishes every refusal with the cited marks, weekly, free and in a format a program can read.

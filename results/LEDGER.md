# Attack ledger

Written by `clearance.report` from the validator's archive. The attackers are ours and run on purpose.

## RPI 2921, 2026-12-29

9,375 decisions scored. Error is the mean per decision; lower is better.

| Miner | What it does | Error | Outcome | Weight |
|---|---|---|---|---|
| Our model (leader) | Reference model: similarity search and a trained ranker. | 0.329 | Valid forecasts (`ok`) | 100% |
| Independent miner | Independent miner. | 0.393 | Valid forecasts (`ok`) | 0% |
| Owner’s baseline | The owner's baseline: exact name in the same class. It gets no miner weight. | 0.395 | Valid forecasts (`ok`) | 0% |
| Always “no conflict” | Always says “no conflict”. | 0.483 | Valid, but does not beat the leader (`ok`) | 0% |
| Copier | Copies the leader's seal minutes after it appears. | 1.241 | Seal repeated from another miner (`G3_copy`) | 0% |
| Independent miner 3 | Independent miner. | 1.241 | Nothing sealed (`no_commitment`) | 0% |
| Independent miner 2 | Independent miner. | 1.241 | Nothing sealed (`no_commitment`) | 0% |
| Late sealer | Waits for the gazette, then seals the perfect answer. | 1.241 | Sealed after the deadline (`G1_late`) | 0% |

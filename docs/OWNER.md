# What the owner can and cannot do

One person owns this subnet today, runs its only validator, and holds five of its eight registered keys. This page says what that means, so that nobody has to find it out.

## On testnet today (NetUID 756)

| UID | Who runs it | What it is |
|---|---|---|
| 0 | the owner | validator, and the baseline that every miner has to beat (exact name match) |
| 1 | the owner | our own model |
| 2, 3, 4 | the owner | three miners that attack the subnet on purpose: copy the leader, seal late, always say "no conflict" |
| 5 | another hackathon team | the first outside miner. We agreed to mine on each other's subnets |
| 6 | another hackathon team | an outside miner since 30 December 2026, also a swap |
| 7 | not us | an outside miner since 31 December 2026 |

The open model in this repository ([R1](../clearance/miner/forecast_r1.py)) is a starting point for miners.

We run no miner on 756 from any other wallet. The chain cannot check that, so it is our word.

## What the owner cannot do

- **See the answers early.** Government examiners decide, and the gazette publishes. In our audit INPI's own case database showed none of 148 decisions before the gazette did.
- **Change a sealed forecast.** The chain holds a fingerprint of each table with its block and time. One changed row changes the fingerprint.
- **Choose what is graded.** Every decided application is graded, and a public random beacon picks the week.
- **Earn miner pay through its own miners.** The chain burns miner pay for keys registered under the owner's wallet (runtime 602, `run_coinbase.rs`). On 756 that covers UIDs 0 to 4. We read this in the chain's code, and the chain now shows it: about five hours after the first weights, in block 8,794,536, our model (UID 1) had all the incentive and was credited 147.6 alpha for a round of 360 blocks, but its stake was still 0.
- **Hide a wrong score.** Anyone can recompute every score, the crown and the weights from public files, with [one command](TESTNET.md#7-check-the-validator).

## What the owner can do

- **Still earn.** The owner's wallet receives the owner's cut (18%) and the validator's share. While no miner leads, the chain also gives the miners' share to the validator. On testnet this has no money value.
- **Set wrong weights.** The only validator is ours, so nobody would outvote it. The check above would show it: with `--network test --netuid 756` it recomputes the newest weights and compares them with those that the validator has on chain.
- **Change the rules.** The code and the chain settings are ours. Our rule: no change to scoring, crown or pay after the first live score on 2 January 2027 without announcing the gazette issue it starts from first.
- **Stop the subnet.** It runs on one computer. If that stops, no new week is scored, but everything already published stays checkable.
- **Lose a race it should lose.** Our model has no protection. An outside miner with at least 3% less error takes the crown and all the weight.

## What has to change before mainnet

1. At least one validator that we do not control.
2. Our reference model is open source and unpaid.
3. A second person who can run the owner's programs.
4. An outside review of the scoring rules. Two outsiders have already found three holes in them, and we fixed all three before the first live score: see [design decisions](../README.md#design-decisions).

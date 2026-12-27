# Clearance: project proposal

**2026 Bittensor Global Hackathon · Track 1, Build a Subnet**

Clearance is a subnet where miners seal weekly forecasts of what Brazil's trademark examiners will decide. The examiners grade those forecasts weeks later, in the government's own public gazette. Nobody in the subnet writes or holds the answer key.

## 1. Proposed solution

### The problem

- **Trademark clearance is a guess.** Before a business files a trademark, it pays an agent to search for earlier marks that might block it. The search returns hundreds of similar names, and the agent guesses which ones an examiner will actually cite.
- **The cost is high.** A wrong guess costs the filing fee and well over a year of waiting for a decision, and possibly a forced rebrand.
- **The tools do not publish a record.** At least one Brazilian product sells a refusal-risk score and says it was tested on past decisions. We found no product that publishes such a test with a method others can check, and none that seals its forecasts before the decision. The free form of Brazil's trademark office (INPI) shows similar marks, not a probability.

### The answer key already exists, for free

Every Tuesday, INPI publishes all of its trademark decisions as free XML in the *Revista da Propriedade Industrial* (RPI). A typical week, leaving out applications that a third party opposed, has:
- about 5,100 approvals;
- about 1,340 refusals for conflict with an earlier mark (Art. 124 XIX), each naming the earlier marks the examiner cited;
- about 230 suspensions waiting on an earlier mark.

The examiner writes each label after the application has waited well over a year. That makes it a dense, permanent, independent answer key that nobody inside the subnet controls.

### What the subnet produces

For every pending application, the best available forecast of two things:
1. the probability that the examiner finds a conflict;
2. which earlier marks the examiner will cite, ranked.

The forecasts are graded every week against real decisions. The output is a live, public, forward-sealed accuracy record. Agents, filing services and the office's own tools can be measured against it, and the winning model can be sold as a clearance API.

## 2. Technical architecture

### The weekly cycle

1. **Seal.**
   - Each miner builds a table covering the whole canonical queue: every published, undecided, non-terminal application, about 650,000 rows.
   - Each row is a 10 to 50 byte leaf: the conflict probability in thousandths, plus up to 10 ranked earlier marks.
   - The miner commits only a hash of the table's Merkle root (RFC 6962) and its own hotkey on chain, before Saturday 03:00 UTC.
2. **Draw.**
   - When INPI decides an application, a public drand beacon picks which of the last 12 weekly tables is scored for it.
   - So a miner has to keep every week's table honest, not just the latest.
3. **Reveal.**
   - The miner reveals only that one row, with an RFC 9162 inclusion proof bound to the committed tree size.
   - Rows for undecided applications are not revealed, so a copier learns almost nothing it can use.
4. **Score.**
   - Each decided application scores e = (p − y)² + y · (1 − AP@10), in exact integers.
   - y = 1 for a conflict refusal or suspension.
   - An honest probability and the best ranking give the lowest expected error.
5. **Crown.**
   - A challenger takes the crown only if its error beats the current leader's by at least 3%.
   - The margin must still hold after removing any one of the 20 largest trademark agents, any one of the 20 largest applicants, any one goods class, or the two classes in which the challenger gains most. The test is a cluster bootstrap with O'Brien–Fleming sequential looks.
   - The two are compared only on the weeks since both had joined. For the leader, a missed week counts as the worst case. A challenger that misses a week starts again at its next seal.
   - If several challengers pass in the same week, the crown goes to the one that sealed first, unless a later one passes the same test against that one too.
   - A challenger that is no longer registered leaves the test. When the leader is no longer registered, the owner's baseline takes its place.
   - The owner's baseline stays in the test after it has been beaten, so a leader that stops sealing loses the crown even if nobody else mines.
   - The leader gets all the weight until somebody beats it. Past winners get nothing.

### Gates that give an item the worst error

- A commitment after the deadline.
- A table built on the wrong queue.
- A bad Merkle proof.
- A malformed leaf.
- A missing reveal, which scores the worst possible error. Withholding never helps.

### Determinism

All arithmetic is integer or fixed-precision decimal. The bootstrap is seeded from SHA-256 of the drand randomness. Any validator reproduces any other validator's weights bit for bit from the same public files and the chain.

### Footprint

CPU only. No miner code runs on the validator. The weekly validator job fits on a laptop.

### Evidence already in hand

From a two-year audit of INPI's public files; the full report is in `docs/AUDIT.md` in the repository:

| Check | Result |
|---|---|
| Conflict refusals parsed with their cited marks | 99.996% (169,946 of 169,953) |
| Hand audit of parsed labels | 175 of 175 correct |
| Rebuilt pending queue covers later decisions | 99.97% |
| INPI's case database shows decisions before the gazette | 0 of 148, with a positive control |
| Conflict refusals with an opposition filed before them | 10.2%, excluded |
| CPU model vs exact-name baseline, two-year replay | 21.2% vs 2.6% of error removed |
| False crowns in 960 simulated null trials | 0 |

A replay of the full protocol over 104 real gazette weeks, with live drand beacons, ran a stronger model against eight attack miners. The stronger model was crowned at its first look and kept 100% of the weight. None of the attackers was ever crowned:
- a clone;
- an equal-skill latecomer;
- two kinds of insider with leaked outcomes;
- a withholder;
- a late sealer;
- a wrong-queue miner;
- an always-"no conflict" miner.

The class insider shows why the leave-one-group rule matters. It saw every outcome in one goods class before publication, and without the rule it would have been crowned at 96 of 99 looks.

## 3. Bittensor integration plan

| Role | What it does on chain |
|---|---|
| **Miner** | Registers a hotkey. Every week, writes `CLR2 | week | bound root | row count | queue hash | reveal mirror` as a channel commitment, using `SetChannelCommitment` across 16 rotating channels. The bound root is a hash of the Merkle root and the miner's hotkey, so a copied commitment fails under any other key. Publishes reveals at the mirror address. |
| **Validator** | Each Tuesday: downloads the hash-pinned RPI zip; rebuilds the queue and labels. After Saturday 03:00 UTC: reads commitments with block timestamps; draws the scored week from drand quicknet; fetches and verifies reveals; runs the crown test. Then calls `set_weights` with a u16 vector. |
| **Subnet owner** | Runs the reference validator and the starting "head" miner, a simple exact-name baseline that is designed to be beaten. The owner's hotkey is excluded from credit. Unearned emission goes to a burn UID. |

- **Consensus:** every honest validator that reads the same files computes identical weights, so Yuma consensus converges without a trusted coordinator.
- **SDK:** the build targets bittensor SDK 11.3, using channel commitments, chain reads and `set_weights`. It needs no axon or dendrite: everything a validator needs is public.

## 4. Initial roadmap

| When | Milestone |
|---|---|
| Done (14–18 Dec 2026) | Data audit, leak tests, two-year replay and full-protocol replay. Protocol core, validator gates, crown state machine and sealed-table miner, all with tests. |
| By 22 Dec | Public repository and first-draft demo (Checkpoint #2). |
| By 26 Dec | Testnet subnet registered. Reference miner and validator live. First sealed tables before the 03:00 UTC Saturday deadline. |
| 2, 9 and 16 Jan 2027 | Three live gazette issues (2921, 2922 and 2923) scored on chain, with a block-numbered timeline from seal to gazette to weights. |
| By 19 Jan 2027 | One-command `verify` that recomputes the validator's weights on Linux x86 and ARM in CI, and on macOS ARM. Live attack ledger. Miner starter kit. Portuguese results page. |
| After the hackathon | Mainnet launch through a Bitstarter crowdloan. Clearance reports and an API for Brazilian trademark agents. Then the same design for US trademarks (USPTO office actions) and international Madrid filings. |

## Limits we state up front

- **Weekly labels:** a small lead needs several gazette weeks of evidence to win a crown.
- **One office:** the first version covers Brazil only, because it is the only office we checked that publishes examiner citations openly and for free.
- **Early revenue is modest, and still unproven:** the programs run on one computer, so about 50 paying firms would cover the costs without emissions, at a price we have not tested. We launch on mainnet only if firms use the reports: see the [launch conditions](GO_TO_MARKET.md#we-launch-on-mainnet-only-if).

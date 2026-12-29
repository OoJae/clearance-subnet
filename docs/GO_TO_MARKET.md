# Go to market

*Written 27 December 2026. Figures marked "assumed" are ours and untested. Nobody has told us yet that they would pay.*

## In one paragraph

Trademark firms in Brazil look after hundreds of waiting applications each. Clearance tells them which ones to check first and which earlier mark is likely to block each one, and it publishes how often it was right. The first buyers are the 489 representatives that file 100 or more applications a year. We start with free reports for five of them, and we launch on mainnet only if firms use it.

## The problem

- In January to November 2026 Brazil's trademark office (INPI) refused 132,455 applications, 22% of its decisions.
- An application waits about 17 months from filing to its first decision. A refusal at the end costs the client the fee, the time and sometimes the name.
- A firm learns about it when the gazette comes out. Until then, it can only guess which of its waiting files are in danger.

## The product

For a firm's own waiting applications, every week:

1. a list sorted by risk, with the riskiest files first;
2. the earlier marks most likely to be cited for each;
3. last week's decisions beside what we had said before.

What a firm can do with it: warn the client early, prepare an appeal or a coexistence agreement, or file a new name before the old one is refused.

**What it is worth, in one line:** in our replay of 26,000 decisions, checking the riskiest fifth of the files finds 35% of all conflicts. The other 65% are outside it, and we say so.

**What it is not:** a search before filing. INPI offers that free, and our weekly exam does not test it.

## Who pays

| | |
|---|---|
| First buyers | 489 representatives with 100 or more applications in the last year. The largest 100 hold 34% of all represented applications |
| Price to test | R$ 500 a month per firm (assumed). Monitoring software in Brazil runs from about R$ 20 to R$ 1,190 a month |
| Cost to serve | One ordinary computer for all firms. The weekly table is made anyway |
| Later buyers | Firms that promise a refund or a free new filing when a mark is refused, so they carry the risk themselves; foreign firms that file in Brazil |

At that price, 50 paying firms bring about US$ 53,000 a year and 150 bring about US$ 159,000. That covers the running costs without any emissions. It does not by itself pay back a mainnet registration quickly, which is why the launch conditions below come first.

## Competition

| | What it does | What it does not show |
|---|---|---|
| INPI's own form (ia-Marcas, live since 9 December 2026) | Shows similar earlier marks at filing, free | A probability, or a record of being right |
| TrademarkIQ Signal | Sells a refusal-risk score for Brazil and says it was tested on past decisions | We found no published result |
| Monitoring tools (Velador, Nicio and others) | Watch the gazette and send alerts | A forecast |

We searched and found nobody else who seals forecasts for an office's whole queue before the decisions and then publishes the score. That record is what we sell. It lasts only if we also publish the bad weeks.

## How we reach the first firms

1. **7 January 2027:** five firms get an e-mail, in Portuguese, that offers one free report on their own waiting applications.
2. **January and February:** we write to 10 to 20 more, a few at a time. We ask one question: what would you look at first, the risk, the blocking mark or the date?
3. **Pilot:** five firms use the weekly list for eight weeks, free. We count how often they open it and what they do with it.
4. **First price:** the pilot firms are asked to pay for the ninth week.

We plan to publish how many we wrote to, how many answered and how many said no.

## From the winning miner to the customer

A firm's list comes from a table that was sealed that week and can be drawn for grading. So the customer can check that the forecast they received is the one in the sealed table: each row comes with its proof, and [`clearance.deliver`](../clearance/deliver.py) makes the file and checks it against the chain. Any miner can use it for its own table. On testnet we do this only for our own miner. On mainnet, handing over the lists for paying firms becomes a duty of the leader: no delivery, no crown. That rule is a plan, and it is not built yet.

## Why a subnet and not a company

- **Outsiders can beat us.** The best model wins the weight, whoever wrote it. Our own is only the first to beat.
- **Nobody has to trust us.** The seals, the draw and the score are public.
- **The answer key is free and never ends.** The gazette brings several thousand new graded cases every week.

## We launch on mainnet only if

1. three firms have signed a letter of interest and at least one pays for a pilot;
2. two miners we do not control have beaten the baseline;
3. eight weeks of live scores are public, and anyone can recompute them;
4. an outside reviewer has tried to break the scoring rules.

Registration cost 166 TAO on 27 December 2026, and it moved between about 120 and 381 TAO in the three weeks before. We would raise it through a crowdloan, and wait if it is above 300.

## After Brazil

A second country comes only if it passes the same audit: free, regular, machine-readable decisions that name the earlier marks. The United States is the first candidate, because its office actions name the marks they cite. We have not audited that data yet.

## What could go wrong

- **No one pays.** This is the largest risk, and the January e-mails are the cheapest test of it.
- **INPI improves its free tools.** It plans a public search service and a user area in 2027. Our answer is the published record.
- **The queue shrinks.** INPI aims for 10 months. Fewer files would be waiting at any time.
- **The data rules change.** See [data and privacy](DATA.md).
- **One founder.** A second operator is needed before mainnet.

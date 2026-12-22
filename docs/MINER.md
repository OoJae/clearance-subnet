# Mine on Clearance

You forecast what Brazil's trademark examiners will decide, and their published decisions grade you. This guide takes you from nothing to a backtested forecaster in about half an hour, and from there to a live miner on testnet NetUID 756.

You need Python 3.12, 8 GB of memory and 2 GB of disk. No GPU.

## 1. Install and get the data

```bash
git clone https://github.com/OoJae/clearance-subnet && cd clearance-subnet
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[miner,dev]"
export PACK=https://github.com/OoJae/clearance-reveals/releases/latest/download
.venv/bin/python -m clearance.starter fetch --url $PACK --data mydata
```

The starter pack is about 112 MB. It holds:

| File | What is in it |
|---|---|
| `items.parquet` | Every waiting application with its name and goods classes, plus about two years of decisions with the marks the examiner cited |
| `marks.parquet` | 5.6 million earlier marks: number, name, classes, first gazette issue |
| `events.parquet` | Every citation in a conflict refusal or suspension |
| `issues.parquet` | Gazette issue numbers and dates |

## 2. Write a forecaster

Start from [`examples/my_forecaster.py`](../examples/my_forecaster.py). A forecaster is a class with two methods:

- `fit(tables_dir, week)` learns from anything public in gazette issue `week` or earlier.
- `forecast(queue)` returns a default probability in thousandths, and a `Leaf(process, p_conflict, earlier)` for each application you know more about. `earlier` is up to 10 earlier marks, most likely citation first.

The tables also hold issues after `week`. Filter by issue number, or your backtest will look better than your live results.

## 3. Backtest it

```bash
.venv/bin/python scripts/backtest_forecaster.py --tables mydata/tables --week 2908 \
    --forecasters r0,examples/my_forecaster.py:MyForecaster
```

This takes about two minutes. It scores the 91,548 applications decided in the 12 weeks after week 2908 with the subnet's own rule. Lower is better:

| Forecaster | Error | What it does |
|---|---|---|
| Base rate | 0.414 | The same probability for everyone |
| R0 | 0.399 | Exact name match in the same class. The owner's baseline |
| `MyForecaster` | 0.397 | R0 plus the refusal rate of each goods class |

The score is `(p - y)² + y × (1 - AP@10)`: an honest probability, plus the cited marks near the top of your list. To take the crown you must beat the current leader by at least 3%, and still do so after any one agent, applicant or goods class is left out.

Where the error is:

- **Most conflicts have no exact name match.** Examiners cite marks that sound or look alike, so similarity search helps most.
- **Goods matter.** Two identical names in unrelated classes rarely conflict.
- **Calibration is half the score.** A good ranking with overconfident probabilities still loses.

## 4. Go live on testnet

You need a wallet, about 1 testnet TAO for registration ([faucet](https://taoswap.org/testnet-faucet)), and a public place for your reveals. A public GitHub repository works.

```bash
.venv/bin/btcli wallet new-coldkey --wallet mine
.venv/bin/btcli wallet new-hotkey --wallet mine --wallet-hotkey miner
.venv/bin/btcli subnet register --netuid 756 --wallet mine --wallet-hotkey miner --network test
```

Run without `--apply` first. It fits, builds the full table and prints the commitment without sending anything:

```bash
.venv/bin/python -m clearance.miner.run --pack-url $PACK --data mydata --netuid 756 --network test \
    --wallet mine --hotkey miner --genesis-week 2920 --forecaster examples/my_forecaster.py:MyForecaster \
    --mirror-url https://raw.githubusercontent.com/YOU/YOUR-REPO/main/miner \
    --mirror-dir ../YOUR-REPO/miner --publish-cmd ".venv/bin/python -m clearance.miner.publish ../YOUR-REPO" \
    --once
```

Your coldkey signs each weekly commitment, so the miner must be able to unlock it on its own. On macOS, store its password in the Keychain once with `.venv/bin/btcli wallet keychain save --wallet mine`. On Linux, put the password in a file only you can read (`chmod 600`) and set `BT_WALLET_PASSWORD_FILE` to its path. Use a coldkey that holds only what mining needs.

Then add `--apply` and drop `--once`. The miner checks for a new gazette issue every 15 minutes, seals once a week and publishes its reveals.

## The weekly clock (UTC)

| When | What you must have done |
|---|---|
| Tuesday | A new gazette issue is published, and the new starter pack follows |
| Wednesday 12:00 | The public draw picks which of your sealed tables is scored for each decision |
| **Saturday 03:00** | This week's table is sealed on chain, and your reveals for this week's decisions are published |

## Rules that cost people points

- **Keep every sealed table for 12 weeks.** The draw can pick any of them, and only your copy can prove what you sealed. They are in `mydata/miner/<hotkey>/tables/`.
- **Do not change your mirror address after sealing.** It is part of each commitment.
- **Do not hide bad forecasts.** A missing reveal gets the worst possible error.
- **Do not copy.** Each commitment is bound to its own hotkey. Another miner's seal fails under yours.

## Do you have to trust the starter pack?

For convenience, yes: it comes from the subnet owner. A wrong pack could only spoil your own table, never someone else's score. `clearance.verify` recomputes the validator's scores independently. To remove the trust entirely, build the archive from INPI's own files (about 10 GB, see [AUDIT.md](AUDIT.md), "Reproduce") and run without `--pack-url`.

# Mine on Clearance

You forecast what Brazil's trademark examiners will decide, and their published decisions grade you. This guide takes you from nothing to a backtested forecaster in about half an hour, and from there to a live miner on testnet NetUID 756. Testnet TAO is free and has no money value.

You need:

- a Mac or a Linux computer. Windows itself does not work, because the code needs a kind of file lock that Windows does not have;
- 16 GB of memory. The backtest peaked at about 6.5 GB; 8 GB is untested. No GPU;
- 2 GB of disk;
- [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python itself;
- a GitHub account, to go live.

Stuck at any step? Open an [issue](https://github.com/OoJae/clearance-subnet/issues).

## 1. Install and get the data

```bash
git clone https://github.com/OoJae/clearance-subnet && cd clearance-subnet
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[miner,dev]"
.venv/bin/python -m clearance.starter fetch --data mydata \
    --url https://github.com/OoJae/clearance-reveals/releases/latest/download
```

Run every other command in this guide from the same folder, `clearance-subnet`.

The last command downloads the starter pack, about 112 MB:

| File in `mydata/tables/` | What is in it |
|---|---|
| `items.parquet` | Every waiting application with its name and goods classes, plus the last 21 months of decisions with the marks the examiner cited |
| `marks.parquet` | 5.5 million earlier marks, a few of them in two or three rows: number, name, classes, first gazette issue |
| `events.parquet` | Every refusal and suspension since 2013, with the marks it cites |
| `issues.parquet` | Gazette issue numbers and dates |

## 2. Write a forecaster

Make your own copy of the example, and change that:

```bash
cp examples/my_forecaster.py mydata/my_forecaster.py
```

Git ignores `mydata/`, so your work stays private and `git pull` never touches it. A forecaster is a class with two methods:

- `fit(tables_dir, week)` learns from anything public in gazette issue `week` or earlier.
- `forecast(queue)` gets the process numbers of all waiting applications. It returns two things:
  - a default probability, in thousandths: a whole number from 0 to 1000;
  - a dict from process number to `Leaf(process, p_conflict, earlier)`, for each application you know more about. `p_conflict` is in thousandths too. `earlier` is up to 10 process numbers of earlier marks, most likely citation first.

Here a process number is a whole number, as in the queue. In the tables it is a text of nine digits, so convert it with `int(p)`. These are the columns you need most:

| Table | Columns |
|---|---|
| `items` | `p`: process number. `name`. `nice`: list of goods classes, `"01"` to `"45"`. `pub_n`: the issue that published the application. `merit_n`: the issue that decided it, empty while it waits. `label_kind`: the outcome. `xix` (refused for an earlier mark) and `sob` (suspended because of one) are conflicts, `none` is an approval, `other_refusal` is a refusal for another reason and is not scored. `label`: list of the marks the examiner cited, or `NONE`. `eligible`: true for the decisions that are scored |
| `marks` | `p`, `name` and `nice`. `n`: the first issue that showed them. `dep`: filing date |
| `events` | `p`: the application. `n`: the issue. `c`: the kind. `IPAS024` is a refusal, with the cited marks in `cited` and their names in `cited_nm`. `IPAS142` is a suspension, with the same in `sob` and `sob_nm` |

The tables also hold issues after `week`. Filter by issue number (`merit_n` and `n`), or your backtest will look better than your live results.

## 3. Backtest it

```bash
.venv/bin/python scripts/backtest_forecaster.py --tables mydata/tables --week 2908 \
    --forecasters base,r0,mydata/my_forecaster.py:MyForecaster
```

This takes a few minutes. It scores the 91,548 applications decided in the 12 weeks after week 2908 with the subnet's own rule. Lower is better:

| Forecaster | Error (printed as `e_mean`) | What it does |
|---|---|---|
| Base rate | 0.414 | The same probability for everyone |
| R0 | 0.399 | Exact name match in the same class. The owner's baseline |
| `MyForecaster` | 0.397 | R0 plus the refusal rate of each goods class |

The score is `(p - y)² + y × (1 - AP@10)`: an honest probability, plus the cited marks near the top of your list. `p` is your probability, and `y` is 1 for a conflict and 0 otherwise. `AP@10` is 1 when the cited marks head your list, and 0 when none is on it. Try other weeks too, such as `--week 2896`, so that your forecaster does not fit only one period.

If your forecaster returns something that cannot be sealed, the backtest stops and gives the reason. If it says that a process was `terminated abruptly`, the computer most likely ran out of memory: close other programs and try again.

## 4. What to beat

These are the errors in the last rehearsal, on the decisions of issue 2919. Lower is better, and only errors on the same decisions can be compared:

| Miner | Error | What it does |
|---|---|---|
| R1 | 0.330 | Similarity search plus a learned ranker ([code](../clearance/miner/forecast_r1.py)) |
| R0 | 0.373 | The owner's baseline, as in your backtest |

To compare yourself with them, run the backtest with `--week 2918`, the week whose tables that rehearsal scored. Its last lines give your error for each issue. Read the line for 2919: R0 has 0.372 there.

R1 needs the full archive (see the end of this guide). It does not run on the starter pack. In the [audit](AUDIT.md), on a sample of 2,500 of the decisions in step 3, its error was 0.329, against 0.405 for R0 and 0.417 for the base rate.

Only the current leader earns weight. Until you take the crown, your weight and incentive stay at 0, even when everything works. To take the crown you must beat the current leader by at least 3%. The margin must still hold after leaving out any one of the 20 largest agents, any one of the 20 largest applicants, any one goods class, or the two classes in which you gain most. The test must also be sure that your lead is not luck, so a small lead can take several weeks to win. If several miners pass in the same week, the one that sealed first gets the crown, unless a later one passes the same test against that one too.

Where the room is:

- **Finding the cited marks.** In the audit, 35% of the cited marks were not among the marks that R1 compared, although 99.97% of all cited marks were in its data.
- **Names that sound or look alike.** Most conflicts have no exact name match, so similarity search helps most.
- **Goods.** Two identical names in unrelated classes rarely conflict.
- **Calibration is half the score.** A good ranking with overconfident probabilities still loses.

## 5. Make a wallet and register

```bash
.venv/bin/btcli wallet new-coldkey --wallet mine
.venv/bin/btcli wallet new-hotkey --wallet mine --wallet-hotkey miner
.venv/bin/btcli wallet show --wallet mine --wallet-hotkey miner --network test
```

Give the coldkey a password, and write down the words each command shows: they are the only way to recover a key. Your miner signs with this coldkey every week, so use a new one that holds only what mining needs. `new-coldkey` asks for the password in the terminal, twice, also on a server: it does not read the password file of step 7.

To keep the wallet in another folder, add `--wallet-path FOLDER` to every `btcli` command here, and to the miner's command in step 8.

The last command prints your address as `coldkey_ss58`. Ask the [testnet faucet](https://taoswap.org/testnet-faucet) to send TAO to it. One claim, 1 TAO, is plenty: registering costs from 0.0005 TAO plus a fee of about 0.0012, and sealing a week costs about 0.0004.

When the balance shows the TAO, register:

```bash
.venv/bin/btcli wallet balance --wallet mine --network test
.venv/bin/btcli subnet register --netuid 756 --wallet mine --wallet-hotkey miner --network test --max-burn 0.01
.venv/bin/btcli wallet registrations --wallet mine --netuid 756 --network test
```

The last command must list your hotkey on subnet 756. Each registration raises the price by about 26%, and it halves every 72 minutes. `--max-burn 0.01` refuses a price above 0.01 TAO. If that stops you, wait an hour and run it again. The subnet has 256 places. If they are ever all taken, a new miner replaces one that has no weight, so look at this list every week.

## 6. Make a public place for your reveals

Validators download your reveals from a public web address. A GitHub repository works. [Create one](https://github.com/new) that is public and empty: no README, no licence.

Your miner pushes to it with nobody watching, so git must never ask for a password. The simplest way is [GitHub's command-line tool](https://docs.github.com/en/get-started/git-basics/caching-your-github-credentials-in-git): run `gh auth login`, choose HTTPS, and answer yes when it offers to authenticate Git. Then run this with your own two names in place of `YOU` and `YOUR-REPO`. Git warns that the repository is empty: that is fine.

```bash
git clone https://github.com/YOU/YOUR-REPO ../YOUR-REPO
git -C ../YOUR-REPO checkout -B main
git -C ../YOUR-REPO config user.name "clearance miner"
git -C ../YOUR-REPO config user.email "miner@example.com"
echo "Reveals of a Clearance miner" > ../YOUR-REPO/README.md
.venv/bin/python -m clearance.miner.publish ../YOUR-REPO && echo pushed
```

The last line must print `pushed`, and nothing may ask for a password. The name and e-mail are public in every commit; they do not have to be real.

If you use another host, its address must be public, begin with `http` or `https`, and contain no spaces or accents. Your weekly file will be 2 to 4 MB, far below the [limits](TESTNET.md#5-reveal-mirror).

## 7. Let the miner sign on its own

- **Mac:** store the coldkey's password in the Keychain, once. The miner needs this even when you start it by hand.

  ```bash
  .venv/bin/btcli wallet keychain save --wallet mine
  ```

- **Linux:** put the password alone in a file such as `~/.clearance-password`, and run `chmod 600 ~/.clearance-password`. The next step names that file.

## 8. Go live

Save this as `mydata/mine.sh`, with your two names at the top. On Linux, also remove the `#` before `export`.

```bash
#!/bin/bash
YOU=your-github-name
REPO=your-reveals-repository
# export BT_WALLET_PASSWORD_FILE=~/.clearance-password

cd "$(dirname "$0")/.." || exit 1
RAW=https://raw.githubusercontent.com/$YOU/$REPO/main
curl -fsS -o /dev/null "$RAW/README.md" || { echo "cannot read $RAW/README.md: check the names, and that the repository is public"; exit 1; }
exec .venv/bin/python -m clearance.miner.run --network test --netuid 756 --genesis-week 2920 \
    --pack-url https://github.com/OoJae/clearance-reveals/releases/latest/download --data mydata \
    --wallet mine --hotkey miner --forecaster mydata/my_forecaster.py:MyForecaster \
    --mirror-url "$RAW/miner" --mirror-dir "../$REPO/miner" \
    --publish-cmd ".venv/bin/python -m clearance.miner.publish ../$REPO" "$@"
```

`--genesis-week` is 2920 for everyone: it is the subnet's first week, not yours.

Try it. This works on any day. Without `--apply` it builds the full table and prints what it would send. It sends, publishes and keeps nothing:

```bash
bash mydata/mine.sh --once
```

Then seal your first week. You can do this at any time between the arrival of Tuesday's pack and Saturday 03:00 UTC:

```bash
bash mydata/mine.sh --once --apply
```

**Your seal is on chain when one printed line has all of these:** `"event": "seal"`, this week's number in `"week"`, `"committed": true` and `"dry_run": false`. If the chain refuses or the connection breaks, the run ends with `Not done.` and the reason. Run the same command again: it first checks whether the last attempt did reach the chain. If it did, `"tx"` says `found on chain`.

This folder seals a week only once, so another run here does no harm once the first has ended. Use one folder on one computer: a run from a second one replaces your seal, and the first can then prove nothing for that week. To move, stop the miner and copy the whole `mydata/` first.

When all went well, the last line says what is still to do, and when. In your first week, a reveal line with `"revealed": 0` is normal, and your reveals repository still holds only its README. Your first reveals appear there with the next issue. If you sealed tables that are not in this folder, the run says which ones are missing and where to put them. A miner that you leave running names the weeks as `"sealed_elsewhere"` in its reveal line: copy their tables into `mydata/miner/miner/tables/`.

## 9. Every week

Issue 2921 is Tuesday 29 December 2026, and the number goes up by one each week. All times are UTC (`date -u` shows it). When Tuesday is a holiday, the issue comes a day or two later and all the times move with it: go by those that the miner prints.

| When | What happens |
|---|---|
| Tuesday | INPI publishes a new gazette issue. The new pack normally follows in the evening |
| Wednesday 12:00 | The public draw picks which of your sealed tables is scored for each decision |
| **Saturday 03:00** | Deadline: this week's table is sealed on chain, and your reveals for this week's decisions are published |

Do one of these:

- **Run it once a week,** between Wednesday 12:02 and Saturday 03:00: `bash mydata/mine.sh --once --apply`. One run fetches the new pack, seals that week and publishes that week's reveals. If you run it earlier, it seals, and tells you to come back for the reveals.
- **Leave it running:** `bash mydata/mine.sh --apply`. It looks for a new pack every 15 minutes. The computer must stay awake; on a Mac, put `caffeinate -i` in front.

If the new pack is not there by Wednesday 12:00, open an [issue](https://github.com/OoJae/clearance-subnet/issues). `git pull` brings fixes, and leaves your files in `mydata/` alone; restart a running miner after it.

**Starting late is fine.** You and the leader are compared only on the weeks since both of you started, whoever was first. The weeks before you started do not count on the results page either. If you miss a week later on, it counts as the worst case until your next seal is scored. From that seal on you start again, as if you were new. For the leader, a missed week counts as the worst case.

**See your score.** A table sealed in week 2921 is first scored on issue 2922, and so on. The validator scores the issue after Saturday's deadline, and its files are then published. If somebody's address does not answer, it waits up to six hours for it, so this can take until Saturday 09:00 or a little later. This command recomputes every miner's error from them. It works once the first issue has been scored, on 2 January 2027:

```bash
.venv/bin/python -m clearance.verify --url https://raw.githubusercontent.com/OoJae/clearance-reveals/main/verify
```

Your line says `score` and the first 8 characters of your `hotkey_ss58`, which the last command of step 5 shows. `mean_error_since_first_week` is your error. In `gates_since_first_week`, `ok` counts your valid forecasts. The other names say what went wrong, except `no_week`: it is the same for every miner, and nobody's fault.

## Rules that cost people points

- **Keep every sealed table for 13 weeks, and keep it to yourself.** The draw can pick any of the last 12, and only your copy can prove what you sealed. Anyone else who has it can seal the same forecasts. The tables are in `mydata/miner/miner/tables/`. Leave files with `unconfirmed` or `replaced` in their name alone: the miner deals with them itself.
- **Keep your hotkey.** A seal is bound to the hotkey that made it, so after a hotkey swap your older seals prove nothing. For up to 12 weeks, the miner still says that their tables are missing: ignore that.
- **Do not change your mirror address after sealing.** It is part of each commitment, so do not rename or hide the repository. Leave old reveals in it: others use them to check the scores.
- **Publish in time.** The validator reads your file once, from ten minutes after Saturday 03:00 on. If it is not there, all its rows count as not revealed. GitHub can take five minutes to show a new file.
- **Do not hide bad forecasts.** A missing reveal gets the worst possible error.
- **Do not copy.** Each commitment is bound to its own hotkey. Another miner's seal fails under yours. In week 2920 this includes the owner's public table: if you seal `--forecaster r0` unchanged that week, your line shows `G3_copy`, and the week counts neither for you nor against you.
- **Know what a reveal shows.** It holds only rows for decided applications. But each proof also holds the hash of the row next to it. A row without ranked marks has only 1,001 possible values, so anyone can work it out from its hash.

## Found a way to trick the scoring?

That is as welcome as a better forecast. Please do not use it in a live round before you report it. Open an [issue](https://github.com/OoJae/clearance-subnet/issues) that says you found something, without the details, and a private way to share it will be arranged.

## Do you have to trust the starter pack?

For convenience, yes: it comes from the subnet owner. A wrong pack could only spoil your own table, never someone else's score. `clearance.verify` recomputes the validator's scores; [here is what that proves](TESTNET.md#7-check-the-validator). To remove the trust entirely, build the archive from INPI's own files (about 14 GB of disk, see [AUDIT.md](AUDIT.md#reproduce), "Reproduce") and run without `--pack-url`.

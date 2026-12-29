# For coding agents, and for people in a hurry

Clearance is a Bittensor subnet (testnet NetUID 756). Miners seal weekly forecasts of Brazilian trademark decisions, and the public gazette grades them. Start with [README.md](README.md).

**Set up and test:** `uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev,miner]"`, then `.venv/bin/python -m pytest -q` (about a minute; no network or wallet needed).

| Task | Read | Run |
|---|---|---|
| Mine | [docs/MINER.md](docs/MINER.md) | start from [examples/](examples/) and the weekly starter pack; backtest before you seal |
| Check the validator | [docs/TESTNET.md](docs/TESTNET.md#7-check-the-validator) | `python -m clearance.verify --url …` |
| Hand a customer its forecasts | [clearance/deliver.py](clearance/deliver.py) | `python -m clearance.deliver make …`, then `check` |
| Break the scoring | [design decisions](README.md#design-decisions) | [clearance/sim.py](clearance/sim.py), then [report it](docs/MINER.md#found-a-way-to-trick-the-scoring) |

**Rules that a change must keep**

- Scoring, crown and weights are exact: integers, or decimals through libmpdec. No floats, no clock, no unseeded randomness in `clearance/protocol/`.
- What comes from a miner, a mirror or the chain is untrusted: it may cost that miner its score, and must never raise an error or cost anybody else. See [tests/test_hostile.py](tests/test_hostile.py).
- Never publish a forecast for an application that is still waiting, and never name an applicant or an agent.
- Commands that write to the chain are a dry run unless you pass `--apply`. Never ask for, print or store a coldkey password or a recovery phrase.
- After the first live score on 2 January 2027, no change to scoring, crown or pay without announcing the gazette issue it starts from.

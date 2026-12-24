# array-night-planner

Decides which nights a radio telescope array should observe, and when it should wait.

The array has a few nights to spend inside a longer window. Every evening the operator knows which
sites work and what the sky looks like, and must choose: observe now, or keep the night for later.
Sites break and get repaired, and the weather changes.

Only an excellent night scores. Holding out for one can also end the window with nothing, so that
risk is part of the score.

## Use

Python 3.12 or newer, no dependencies.

```
python -m nightplan decide scenarios/best-site-short-repair.json
python -m nightplan run scenarios/best-site-short-repair.json --seed 7 --log out/campaign.jsonl
python -m nightplan report scenarios/*.json --out out/report.html
```

`run` writes each decision to disk before its outcome is known. If it is killed, the same command
continues from the last recorded state. What the log says happened always wins over the simulator,
and an edited or missing line stops the run.

## How a decision is made

Each scenario is a small table: three sites, five nights, two of them to use. The solver works
backwards from the last night and compares both choices exactly, using fractions instead of
rounded numbers.

| Setting | Meaning |
| --- | --- |
| `pair_points` | What each pair of sites adds to a night, out of 100 |
| `excellent_at` | Points a night needs to count as excellent |
| `usable_at` | Points a night needs to count as usable |
| `empty_penalty` | Points lost when the window ends without a usable night |
| `gain` | Share of the full value reached after 0, 1, 2 excellent nights |
| `breaks`, `repaired` | Nightly chances of failure (`short`, `long`, `lost`) and repair |
| `stays_clear`, `clears_up` | Chance of a clear night after a clear or a bad one |

Chances are written as text (`"0.8"` or `"4/5"`) so they stay exact.

## What the first version shows

In `smallest-site-slow-repair`, one site needs a slow repair and tonight can only be usable:

| Penalty for ending empty | Tonight | Any excellent night | Ends empty |
| --- | --- | --- | --- |
| 0 | wait | 15.6% | 58.1% |
| 10 | observe | 15.2% | 12.5% |

With no penalty, "observe only when the night looks excellent" matches the solver's excellence score
in all scenarios. The decision becomes hard once ending empty has a cost.

## Limits

- The scenarios and all their numbers are invented.
- Weather is independent between sites, and tonight's sky is the only forecast.
- Observing does not wear a site out: it breaks as often on a night of waiting.
- A site that breaks during a night contributes nothing to it. There is no replanning within a night.
- Exact solving will not scale to a real array. It takes a few seconds with three sites.

## Development

```
pip install pytest ruff mypy
ruff check . && mypy && pytest
```

`nightplan/engine.py` solves any small decision problem and knows nothing about telescopes.
`nightplan/campaign.py` holds everything about sites, nights and scores.

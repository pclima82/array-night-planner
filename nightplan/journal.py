"""Runs a campaign one night at a time and keeps a decision log that survives a crash.

Each decision reaches the disk before its outcome is known, and every line is
flushed before the run moves on. A restarted run replays the log, drops a last
line that was cut in half, and carries on to the same result.
"""

import hashlib
import json
import os
import random
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from typing import Any

from nightplan.campaign import NATURE, Campaign, State
from nightplan.engine import Solver


class JournalError(RuntimeError):
    pass


def fingerprint(campaign: Campaign) -> str:
    return hashlib.sha256(repr(campaign).encode()).hexdigest()[:16]


def _draw(outcomes: Iterable[tuple[Fraction, State]], key: str) -> State:
    """Pick an outcome from a key, so a resumed run meets the same world."""
    target = Fraction(random.Random(key).random())
    state: State | None = None
    for chance, state in outcomes:
        target -= chance
        if target < 0:
            break
    assert state is not None
    return state


def _facts(campaign: Campaign, state: State) -> dict[str, Any]:
    return {
        "sites": {
            site.name: {"status": status, "clear": clear}
            for site, status, clear in zip(campaign.sites, state.status, state.clear, strict=True)
        },
        "used": state.used,
        "excellent": state.excellent,
        "usable": state.usable,
    }


def records(campaign: Campaign, solver: Solver[State], seed: int) -> Iterable[dict[str, Any]]:
    """Every log line of a run, in order."""
    yield {"kind": "start", "campaign": campaign.name, "config": fingerprint(campaign),
           "seed": seed}
    state = campaign.start()
    while campaign.actions(state):
        night = state.night
        options = solver.options(state)
        action = solver.best(state)
        yield {
            "kind": "decision",
            "night": night,
            "known": _facts(campaign, state),
            "options": {name: str(value[0]) for name, value in options.items()},
            "decision": action,
        }
        state = _draw(campaign.outcomes(state, action), f"{seed}/{night}/changes")
        if campaign.actions(state) == (NATURE,):
            state = _draw(campaign.outcomes(state, NATURE), f"{seed}/{night}/weather")
        yield {"kind": "outcome", "night": night, "result": _facts(campaign, state)}
    yield {
        "kind": "end",
        "excellence": str(campaign.excellence(state)),
        "coverage": str(campaign.coverage(state)),
        "usable": state.usable,
    }


def _saved_lines(path: Path) -> list[bytes]:
    """Complete lines already on disk. A torn last line is cut from the file."""
    if not path.exists():
        return []
    data = path.read_bytes()
    whole = data.rfind(b"\n") + 1
    if whole < len(data):
        with path.open("r+b") as file:
            file.truncate(whole)
            os.fsync(file.fileno())
    return data[:whole].splitlines()


def run(campaign: Campaign, solver: Solver[State], seed: int, path: Path) -> list[dict[str, Any]]:
    """Run or resume a campaign, and return the full log."""
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = _saved_lines(path)
    log: list[dict[str, Any]] = []
    with path.open("ab") as file:
        for number, record in enumerate(records(campaign, solver, seed)):
            line = json.dumps(record, sort_keys=True).encode()
            if number < len(saved):
                if saved[number] != line:
                    raise JournalError(
                        f"{path} line {number + 1} does not belong to this run. "
                        "The scenario or seed changed, or the file was edited."
                    )
            else:
                file.write(line + b"\n")
                file.flush()
                os.fsync(file.fileno())
            log.append(record)
    if len(saved) > len(log):
        raise JournalError(f"{path} has lines after the end of the campaign")
    return log

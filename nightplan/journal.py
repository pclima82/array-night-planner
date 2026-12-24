"""Runs a campaign one night at a time and keeps a decision log that survives a crash.

Each decision reaches the disk before its outcome is known, and every line is
flushed before the run moves on. A restarted run drops a last line that was cut
in half and continues from the recorded state. It trusts the log over the
simulator: past decisions and outcomes are never worked out again. Each line
carries a hash of the one before it, so an edited or missing line is noticed.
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


def _record_state(campaign: Campaign, state: State) -> dict[str, Any]:
    names = [site.name for site in campaign.sites]
    return {
        "night": state.night,
        "used": state.used,
        "excellent": state.excellent,
        "usable": state.usable,
        "status": dict(zip(names, state.status, strict=True)),
        "clear": dict(zip(names, state.clear, strict=True)),
        "pairs_seen": {
            f"{names[a]}+{names[b]}": count
            for (a, b), count in zip(campaign.pairs, state.pairs_seen, strict=True)
        },
    }


def _read_state(campaign: Campaign, raw: dict[str, Any]) -> State:
    names = [site.name for site in campaign.sites]
    return State(
        night=raw["night"],
        used=raw["used"],
        excellent=raw["excellent"],
        usable=raw["usable"],
        pairs_seen=tuple(raw["pairs_seen"][f"{names[a]}+{names[b]}"] for a, b in campaign.pairs),
        status=tuple(raw["status"][name] for name in names),
        clear=tuple(raw["clear"][name] for name in names),
    )


def _can_follow(campaign: Campaign, state: State, action: str, after: State) -> bool:
    if action not in campaign.actions(state):
        return False
    for _, middle in campaign.outcomes(state, action):
        if middle == after:
            return True
        if middle.weather_pending and middle._replace(
            clear=after.clear, weather_pending=False
        ) == after:
            return any(s == after for _, s in campaign.outcomes(middle, NATURE))
    return False


def _hash(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()[:16]


class _Log:
    """Append-only file of JSON lines, each tied to the one before."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: list[dict[str, Any]] = []
        self._previous = ""
        path.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes() if path.exists() else b""
        whole = data.rfind(b"\n") + 1
        for number, line in enumerate(data[:whole].splitlines(), 1):
            try:
                record = json.loads(line)
                intact = record["previous"] == self._previous
            except (ValueError, KeyError, TypeError):
                intact = False
            if not intact:
                raise JournalError(f"{path} line {number}: the log was edited or damaged")
            self.records.append(record)
            self._previous = _hash(line)
        self._file = path.open("ab")
        self._file.truncate(whole)
        folder = os.open(path.parent, os.O_RDONLY)
        os.fsync(folder)
        os.close(folder)

    def append(self, record: dict[str, Any]) -> None:
        record = {**record, "previous": self._previous}
        line = json.dumps(record, sort_keys=True).encode()
        self._file.write(line + b"\n")
        self._file.flush()
        os.fsync(self._file.fileno())
        self.records.append(record)
        self._previous = _hash(line)

    def close(self) -> None:
        self._file.close()


def _restore(
    campaign: Campaign, records: list[dict[str, Any]], path: Path
) -> tuple[State, str | None, bool]:
    """The recorded state, a decision still waiting for its outcome, and whether it ended."""
    state, pending = campaign.start(), None
    for number, record in enumerate(records[1:], 2):
        kind = record.get("kind")
        try:
            if kind == "decision" and pending is None:
                pending = record["decision"]
                valid = pending in campaign.actions(state)
            elif kind == "outcome" and pending is not None:
                after = _read_state(campaign, record["result"])
                valid = _can_follow(campaign, state, pending, after)
                state, pending = after, None
            else:
                valid = kind == "end" and number == len(records) and not campaign.actions(state)
        except (KeyError, TypeError):
            valid = False
        if not valid:
            raise JournalError(f"{path} line {number}: this cannot follow the line before it")
    return state, pending, records[-1].get("kind") == "end"


def run(campaign: Campaign, solver: Solver[State], seed: int, path: Path) -> list[dict[str, Any]]:
    """Run or resume a campaign, and return the full log."""
    log = _Log(path)
    try:
        start = {"kind": "start", "campaign": campaign.name, "config": fingerprint(campaign),
                 "seed": seed}
        if not log.records:
            log.append(start)
        elif {**log.records[0], "previous": ""} != {**start, "previous": ""}:
            raise JournalError(f"{path} belongs to another scenario or seed")
        state, pending, ended = _restore(campaign, log.records, path)
        while campaign.actions(state):
            if pending is None:
                options = solver.options(state)
                pending = solver.best(state)
                log.append({
                    "kind": "decision",
                    "options": {name: str(value[0]) for name, value in options.items()},
                    "decision": pending,
                    "night": state.night,
                })
            night = state.night
            state = _draw(campaign.outcomes(state, pending), f"{seed}/{night}/changes")
            if campaign.actions(state) == (NATURE,):
                state = _draw(campaign.outcomes(state, NATURE), f"{seed}/{night}/weather")
            log.append({
                "kind": "outcome", "night": night, "result": _record_state(campaign, state)
            })
            pending = None
        if not ended:
            log.append({
                "kind": "end",
                "excellence": str(campaign.excellence(state)),
                "coverage": str(campaign.coverage(state)),
                "usable": state.usable,
            })
    finally:
        log.close()
    return log.records

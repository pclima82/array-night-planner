"""The observing campaign, expressed as a problem the engine can solve.

A night goes like this. The operator sees which sites work and tonight's
weather, then observes or waits. Sites may break or be repaired overnight. A
site that breaks during an observation contributes nothing to that night. Then
the next night's weather arrives.
"""

import itertools
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple

from nightplan.engine import Value

OBSERVE, WAIT, NATURE = "observe", "wait", "nature"

UP, SHORT, LONG, LOST = "up", "short", "long", "lost"
"""Working, quick repair, slow repair, and destroyed for the whole campaign."""
STATUSES = (UP, SHORT, LONG, LOST)

ZERO, ONE = Fraction(0), Fraction(1)


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class Site:
    name: str
    status: str
    clear: bool
    stays_clear: Fraction
    """Chance of a clear night after a clear one."""
    clears_up: Fraction
    """Chance of a clear night after a bad one."""
    breaks: dict[str, Fraction]
    """Nightly chance of each kind of failure while working."""
    repaired: dict[str, Fraction]
    """Nightly chance of coming back from a short or a long failure."""

    def next_status(self, status: str) -> list[tuple[Fraction, str]]:
        if status == UP:
            pairs = [(ONE - sum(self.breaks.values()), UP)]
            pairs += [(p, kind) for kind, p in self.breaks.items()]
        elif status == LOST:
            pairs = [(ONE, LOST)]
        else:
            back = self.repaired[status]
            pairs = [(back, UP), (ONE - back, status)]
        return [(p, s) for p, s in pairs if p]

    def next_clear(self, clear: bool) -> list[tuple[Fraction, bool]]:
        p = self.stays_clear if clear else self.clears_up
        return [(q, c) for q, c in ((p, True), (ONE - p, False)) if q]


class State(NamedTuple):
    night: int
    used: int
    excellent: int
    usable: bool
    pairs_seen: tuple[int, ...]
    """How many nights each pair of sites has been observed together."""
    status: tuple[str, ...]
    clear: tuple[bool, ...]
    weather_pending: bool = False
    """True between the overnight changes and the arrival of the next weather."""


@dataclass(frozen=True)
class Campaign:
    name: str
    description: str
    nights: int
    budget: int
    sites: tuple[Site, ...]
    pair_points: tuple[Fraction, ...]
    """What each pair adds to a night, summing to 100. Same order as `pairs`."""
    gain: tuple[Fraction, ...]
    """Share of the full value reached after 0, 1, 2... nights."""
    excellent_at: Fraction
    usable_at: Fraction
    empty_penalty: Fraction
    """Points lost when the campaign ends without one usable night."""

    @property
    def pairs(self) -> tuple[tuple[int, int], ...]:
        return tuple(itertools.combinations(range(len(self.sites)), 2))

    def start(self) -> State:
        return State(
            night=1,
            used=0,
            excellent=0,
            usable=False,
            pairs_seen=(0,) * len(self.pairs),
            status=tuple(s.status for s in self.sites),
            clear=tuple(s.clear for s in self.sites),
        )

    def ready(self, state: State) -> tuple[bool, ...]:
        return tuple(s == UP and c for s, c in zip(state.status, state.clear, strict=True))

    def quality(self, ready: tuple[bool, ...]) -> Fraction:
        """Points of a night in which exactly these sites delivered data."""
        joined = zip(self.pairs, self.pair_points, strict=True)
        return sum((w for (a, b), w in joined if ready[a] and ready[b]), ZERO)

    # What the engine needs.

    def actions(self, state: State) -> tuple[str, ...]:
        if state.weather_pending:
            return (NATURE,)
        if state.night > self.nights or state.used == self.budget:
            return ()
        return (OBSERVE, WAIT)

    def outcomes(self, state: State, action: str) -> Iterable[tuple[Fraction, State]]:
        if action == NATURE:
            rolls = [s.next_clear(c) for s, c in zip(self.sites, state.clear, strict=True)]
            for combo in itertools.product(*rolls):
                clear = tuple(c for _, c in combo)
                yield (
                    math.prod((p for p, _ in combo), start=ONE),
                    state._replace(clear=clear, weather_pending=False),
                )
            return
        ready = self.ready(state)
        changes = [s.next_status(x) for s, x in zip(self.sites, state.status, strict=True)]
        for change in itertools.product(*changes):
            status = tuple(s for _, s in change)
            after = state._replace(
                night=state.night + 1,
                status=status,
                weather_pending=state.night < self.nights,
            )
            if action == OBSERVE:
                delivered = tuple(r and s == UP for r, s in zip(ready, status, strict=True))
                after = self._record(after, delivered)
            yield math.prod((p for p, _ in change), start=ONE), after

    def _record(self, state: State, delivered: tuple[bool, ...]) -> State:
        quality = self.quality(delivered)
        seen = tuple(
            n + (delivered[a] and delivered[b])
            for n, (a, b) in zip(state.pairs_seen, self.pairs, strict=True)
        )
        used = state.used + 1
        return state._replace(
            used=used,
            excellent=state.excellent + (quality >= self.excellent_at),
            usable=state.usable or quality >= self.usable_at,
            pairs_seen=seen,
            weather_pending=state.weather_pending and used < self.budget,
        )

    def final_value(self, state: State) -> Value:
        """Excellence first. Coverage of any quality only breaks ties."""
        return (self.excellence(state) - self.penalty(state), self.coverage(state))

    # Parts of the score, also used by the report.

    def excellence(self, state: State) -> Fraction:
        return 100 * self.gain[state.excellent]

    def penalty(self, state: State) -> Fraction:
        return ZERO if state.usable else self.empty_penalty

    def coverage(self, state: State) -> Fraction:
        joined = zip(self.pair_points, state.pairs_seen, strict=True)
        return sum((w * self.gain[n] for w, n in joined), ZERO)


def _number(raw: Any, where: str) -> Fraction:
    if isinstance(raw, float):
        raise ScenarioError(f"{where}: write {raw} as text, like \"{raw}\", to keep it exact")
    try:
        return Fraction(raw)
    except (TypeError, ValueError, ZeroDivisionError) as error:
        raise ScenarioError(f"{where}: {raw!r} is not a number") from error


def _chance(raw: Any, where: str) -> Fraction:
    value = _number(raw, where)
    if not 0 <= value <= 1:
        raise ScenarioError(f"{where}: {raw} is not between 0 and 1")
    return value


def _site(raw: dict[str, Any]) -> Site:
    name = raw["name"]
    if raw["status"] not in STATUSES:
        raise ScenarioError(f"{name}: status must be one of {', '.join(STATUSES)}")
    if not isinstance(raw["clear"], bool):
        raise ScenarioError(f"{name}: clear must be true or false")
    breaks = {k: _chance(raw["breaks"][k], f"{name}.breaks.{k}") for k in (SHORT, LONG, LOST)}
    if sum(breaks.values()) > 1:
        raise ScenarioError(f"{name}: the failure chances add up to more than 1")
    return Site(
        name=name,
        status=raw["status"],
        clear=raw["clear"],
        stays_clear=_chance(raw["stays_clear"], f"{name}.stays_clear"),
        clears_up=_chance(raw["clears_up"], f"{name}.clears_up"),
        breaks=breaks,
        repaired={k: _chance(raw["repaired"][k], f"{name}.repaired.{k}") for k in (SHORT, LONG)},
    )


def parse(raw: dict[str, Any]) -> Campaign:
    try:
        sites = tuple(_site(s) for s in raw["sites"])
        names = [s.name for s in sites]
        points = {frozenset(k.split("+")): _number(v, k) for k, v in raw["pair_points"].items()}
        wanted = [frozenset(p) for p in itertools.combinations(names, 2)]
        if len(set(names)) != len(names) or set(points) != set(wanted):
            raise ScenarioError("pair_points must list every pair of distinct sites once")
        campaign = Campaign(
            name=raw["name"],
            description=raw["description"],
            nights=raw["nights"],
            budget=raw["budget"],
            sites=sites,
            pair_points=tuple(points[p] for p in wanted),
            gain=tuple(_chance(g, "gain") for g in raw["gain"]),
            excellent_at=_number(raw["excellent_at"], "excellent_at"),
            usable_at=_number(raw["usable_at"], "usable_at"),
            empty_penalty=_number(raw["empty_penalty"], "empty_penalty"),
        )
    except KeyError as error:
        raise ScenarioError(f"missing field {error}") from error
    if not 1 <= campaign.budget <= campaign.nights:
        raise ScenarioError("budget must be between 1 and the number of nights")
    if sum(campaign.pair_points) != 100 or min(campaign.pair_points) < 0:
        raise ScenarioError("pair_points cannot be negative and must add up to 100")
    gain = campaign.gain
    if len(gain) != campaign.budget + 1 or gain[0] != 0 or list(gain) != sorted(gain):
        raise ScenarioError("gain needs budget + 1 entries, starting at 0 and never falling")
    if not 0 < campaign.usable_at <= campaign.excellent_at <= 100:
        raise ScenarioError("usable_at must be above 0 and no higher than excellent_at, up to 100")
    if campaign.empty_penalty < 0:
        raise ScenarioError("empty_penalty cannot be negative")
    return campaign


def load(path: Path) -> Campaign:
    try:
        return parse(json.loads(path.read_text()))
    except (OSError, json.JSONDecodeError) as error:
        raise ScenarioError(f"cannot read {path}: {error}") from error

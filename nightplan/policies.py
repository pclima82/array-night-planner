"""Simple rules a person might follow, to measure the solver against."""

from collections.abc import Callable
from fractions import Fraction
from typing import NamedTuple

from nightplan.campaign import OBSERVE, WAIT, Campaign, State
from nightplan.engine import Solver, evaluate

Policy = Callable[[State], str]


def first_nights(campaign: Campaign) -> Policy:
    """Spend the budget at once, whatever the conditions."""
    return lambda state: OBSERVE


def take_usable(campaign: Campaign) -> Policy:
    """Observe on every night that looks at least usable."""

    def policy(state: State) -> str:
        good = campaign.quality(campaign.ready(state)) >= campaign.usable_at
        return OBSERVE if good else WAIT

    return policy


def only_excellent(campaign: Campaign) -> Policy:
    """Observe only on nights that look excellent, and accept ending with nothing."""

    def policy(state: State) -> str:
        good = campaign.quality(campaign.ready(state)) >= campaign.excellent_at
        return OBSERVE if good else WAIT

    return policy


SIMPLE_RULES: dict[str, Callable[[Campaign], Policy]] = {
    "first nights": first_nights,
    "any usable night": take_usable,
    "only excellent nights": only_excellent,
}


class Outcome(NamedTuple):
    score: Fraction
    excellence: Fraction
    coverage: Fraction
    any_excellent: Fraction
    """Chance of at least one excellent night."""
    empty: Fraction
    """Chance of ending without one usable night."""


def outcome(campaign: Campaign, policy: Policy) -> Outcome:
    def measure(state: State) -> tuple[Fraction, ...]:
        return (
            campaign.excellence(state) - campaign.penalty(state),
            campaign.excellence(state),
            campaign.coverage(state),
            Fraction(state.excellent > 0),
            Fraction(not state.usable),
        )

    return Outcome(*evaluate(campaign, campaign.start(), policy, measure))


def compare(campaign: Campaign, solver: Solver[State]) -> dict[str, Outcome]:
    results = {"solver": outcome(campaign, solver.best)}
    for name, rule in SIMPLE_RULES.items():
        results[name] = outcome(campaign, rule(campaign))
    return results

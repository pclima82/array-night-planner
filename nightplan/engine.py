"""Exact solver for finite decision problems under uncertainty.

This module knows nothing about telescopes. A problem describes states, the
actions open in each one, and the chance of every outcome. All arithmetic uses
fractions, so a result can be checked by hand and ties are real ties.
"""

from collections.abc import Callable, Hashable, Iterable
from fractions import Fraction
from typing import Protocol

Value = tuple[Fraction, ...]
"""Compared left to right: later entries only break ties in earlier ones."""


class Problem[S: Hashable](Protocol):
    def actions(self, state: S) -> tuple[str, ...]:
        """Open actions, in order of preference on a tie. Empty means the end."""

    def outcomes(self, state: S, action: str) -> Iterable[tuple[Fraction, S]]: ...

    def final_value(self, state: S) -> Value: ...


def _mean(parts: list[tuple[Fraction, Value]]) -> Value:
    size = len(parts[0][1])
    return tuple(sum((p * v[i] for p, v in parts), Fraction(0)) for i in range(size))


class Solver[S: Hashable]:
    """Backward induction over the reachable states only."""

    def __init__(self, problem: Problem[S]) -> None:
        self.problem = problem
        self._values: dict[S, Value] = {}

    def value(self, state: S) -> Value:
        known = self._values.get(state)
        if known is None:
            options = self.options(state)
            known = max(options.values()) if options else self.problem.final_value(state)
            self._values[state] = known
        return known

    def options(self, state: S) -> dict[str, Value]:
        """Value of each open action when everything after it is decided optimally."""
        return {
            action: _mean([(p, self.value(s)) for p, s in self.problem.outcomes(state, action)])
            for action in self.problem.actions(state)
        }

    def best(self, state: S) -> str:
        options = self.options(state)
        return max(options, key=lambda action: options[action])

    @property
    def states_solved(self) -> int:
        return len(self._values)


def evaluate[S: Hashable](
    problem: Problem[S],
    start: S,
    policy: Callable[[S], str],
    measure: Callable[[S], Value],
) -> Value:
    """Exact expectation of `measure` over final states when following `policy`."""
    seen: dict[S, Value] = {}

    def walk(state: S) -> Value:
        if state not in seen:
            actions = problem.actions(state)
            if not actions:
                seen[state] = measure(state)
            else:
                action = actions[0] if len(actions) == 1 else policy(state)
                if action not in actions:
                    raise ValueError(f"policy chose {action!r}, which is not open here")
                seen[state] = _mean([(p, walk(s)) for p, s in problem.outcomes(state, action)])
        return seen[state]

    return walk(start)

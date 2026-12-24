"""Decisions checked against hand arithmetic, independent code and every possible policy."""

import itertools
import random
from dataclasses import replace
from fractions import Fraction as F

import pytest
from helpers import SCENARIOS, calm, raw

from nightplan.campaign import OBSERVE, WAIT, load, parse
from nightplan.engine import Solver, evaluate
from nightplan.policies import compare

ALL = sorted(SCENARIOS.glob("*.json"))


def one_repair(chance, penalty, nights=2):
    """One observation left, Ilha down, everything else certain."""
    data = calm(nights=nights, budget=1, gain=[0, 1], empty_penalty=penalty)
    data["sites"][2].update(status="short", repaired={"short": chance, "long": 0})
    return parse(data)


def test_by_hand_waiting_for_a_repair():
    # Tonight gives a usable 45, never an excellent night: 0 points.
    # Tomorrow: half the time 100, half the time still usable. 1/2 * 100 = 50.
    campaign = one_repair("1/2", 10)
    options = Solver(campaign).options(campaign.start())
    assert options[OBSERVE] == (0, 45)
    assert options[WAIT] == (50, F(1, 2) * 100 + F(1, 2) * 45)


def test_by_hand_two_chances_to_be_repaired():
    # Back within two nights: 1 - 3/4 * 3/4 = 7/16.
    campaign = one_repair("1/4", 10, nights=3)
    assert Solver(campaign).value(campaign.start())[0] == F(700, 16)


def test_by_hand_the_penalty_flips_the_decision():
    # Tomorrow is clear at all three sites with chance 1/2 (Alto decides), else nothing usable.
    # Ilha returns with chance 1/5. Waiting = 1/2 * 1/5 * 100 - 1/2 * penalty = 10 - penalty/2.
    def options(penalty):
        data = calm(nights=2, budget=1, gain=[0, 1], empty_penalty=penalty)
        data["sites"][0]["stays_clear"] = "1/2"
        data["sites"][2].update(status="short", repaired={"short": "1/5", "long": 0})
        campaign = parse(data)
        solver = Solver(campaign)
        return solver.best(campaign.start()), solver.options(campaign.start())[WAIT][0]

    assert options(18) == (WAIT, 1)
    assert options(22) == (OBSERVE, -1)


def reference(c, night, used, excellent, usable, status, clear):
    """Plain recursion over joint outcomes, sharing no code with the solver."""
    if night > c.nights or used == c.budget:
        return float(100 * c.gain[excellent]) - (0 if usable else float(c.empty_penalty))
    results = []
    for observe in (True, False):
        total = 0.0
        per_site = []
        for site, s, sky in zip(c.sites, status, clear, strict=True):
            if s == "up":
                b = site.breaks
                moves = {"up": 1 - sum(b.values()), **b}
            elif s == "lost":
                moves = {"lost": 1}
            else:
                moves = {"up": site.repaired[s], s: 1 - site.repaired[s]}
            good = site.stays_clear if sky else site.clears_up
            per_site.append(
                [(float(p * q), m, k) for m, p in moves.items()
                 for k, q in ((True, good), (False, 1 - good)) if p * q]
            )
        for combo in itertools.product(*per_site):
            p = combo[0][0] * combo[1][0] * combo[2][0]
            new_status = [x[1] for x in combo]
            e, u = excellent, usable
            if observe:
                works = [status[i] == "up" and clear[i] and new_status[i] == "up" for i in range(3)]
                alto_mesa, alto_ilha, mesa_ilha = c.pair_points
                points = (alto_mesa * (works[0] and works[1]) + alto_ilha * (works[0] and works[2])
                          + mesa_ilha * (works[1] and works[2]))
                e += points >= c.excellent_at
                u = u or points >= c.usable_at
            total += p * reference(c, night + 1, used + observe, e, u, new_status,
                                   [x[2] for x in combo])
        results.append(total)
    return max(results)


@pytest.mark.parametrize("seed", range(12))
def test_matches_independent_recursion(seed):
    rng = random.Random(seed)
    data = raw(nights=2, budget=rng.choice([1, 2]), empty_penalty=rng.choice([0, 10, 60]))
    data["gain"] = [0, 1] if data["budget"] == 1 else [0, "0.6", 1]
    for site in data["sites"]:
        site.update(
            status=rng.choice(["up", "up", "short", "long"]),
            clear=rng.random() < 0.7,
            stays_clear=f"{rng.randint(0, 10)}/10",
            clears_up=f"{rng.randint(0, 10)}/10",
            breaks={k: f"{rng.randint(0, 3)}/10" for k in ("short", "long", "lost")},
        )
    first = rng.randint(0, 100)
    second = rng.randint(0, 100 - first)
    data["pair_points"] = {
        "Alto+Mesa": first, "Alto+Ilha": second, "Mesa+Ilha": 100 - first - second}
    data["usable_at"], data["excellent_at"] = sorted(rng.sample(range(1, 101), 2))
    c = parse(data)
    s = c.start()
    expected = reference(c, 1, 0, 0, False, list(s.status), list(s.clear))
    assert float(Solver(c).value(s)[0]) == pytest.approx(expected, abs=1e-9)


def test_no_policy_beats_the_solver():
    """Enumerate every policy of a small campaign instead of trusting the recursion."""
    campaign = one_repair("1/4", 30, nights=3)
    campaign = replace(campaign, sites=(
        replace(campaign.sites[0], stays_clear=F(1, 2), clears_up=F(1, 2)), *campaign.sites[1:]))
    choices, stack, seen = [], [campaign.start()], set()
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        actions = campaign.actions(state)
        if len(actions) > 1:
            choices.append(state)
        stack += [s for a in actions for _, s in campaign.outcomes(state, a)]
    assert 5 <= len(choices) <= 12
    best = max(
        evaluate(campaign, campaign.start(), dict(zip(choices, plan, strict=True)).__getitem__,
                 campaign.final_value)
        for plan in itertools.product((OBSERVE, WAIT), repeat=len(choices))
    )
    assert best == Solver(campaign).value(campaign.start())


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.stem)
def test_solver_is_never_worse_than_a_simple_rule(path):
    campaign = load(path)
    solver = Solver(campaign)
    results = compare(campaign, solver)
    assert results["solver"].score == solver.value(campaign.start())[0]
    assert all(results["solver"].score >= r.score for r in results.values())


def test_a_penalty_buys_a_lower_risk_of_ending_empty():
    base = load(SCENARIOS / "smallest-site-slow-repair.json")
    risks = []
    for penalty in (0, 10, 100):
        c = replace(base, empty_penalty=F(penalty))
        risks.append(compare(c, Solver(c))["solver"].empty)
    assert risks[0] > risks[1] >= risks[2]


def test_settles_for_a_usable_night_when_excellence_is_impossible():
    campaign = load(SCENARIOS / "site-destroyed.json")
    for penalty in (0, 10):
        c = replace(campaign, empty_penalty=F(penalty))
        assert Solver(c).best(c.start()) == OBSERVE


def test_a_site_that_breaks_during_the_night_gives_no_data():
    data = calm(nights=1, budget=1, gain=[0, 1], empty_penalty=0)
    data["sites"][0]["breaks"]["short"] = "1/4"
    campaign = parse(data)
    assert Solver(campaign).options(campaign.start())[OBSERVE] == (75, 80)


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.stem)
def test_probabilities_always_add_up_to_one(path):
    """Every reachable state of a two-night version of each scenario."""
    campaign = replace(load(path), nights=2)
    stack, seen = [campaign.start()], set()
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        assert state.used <= campaign.budget
        for action in campaign.actions(state):
            outcomes = list(campaign.outcomes(state, action))
            assert sum(p for p, _ in outcomes) == 1
            stack += [s for _, s in outcomes]

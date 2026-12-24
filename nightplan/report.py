"""One static page that explains the decisions. No scripts, no network."""

from dataclasses import replace
from fractions import Fraction
from html import escape

from nightplan.campaign import LONG, LOST, OBSERVE, SHORT, UP, Campaign, State
from nightplan.engine import Solver
from nightplan.policies import compare, outcome

PENALTIES = (0, 5, 10, 25, 50, 100)

STATUS_LABELS = {UP: "working", SHORT: "short repair", LONG: "long repair", LOST: "lost"}

INTRO = (
    "Only excellent nights score. Ending without one usable night costs a penalty. "
    "All chances below are computed exactly from the scenario tables, not sampled."
)

STYLE = """
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;
color:#1c2430;background:#fff}
section{border-top:1px solid #ccd3dc;margin-top:2.5rem;padding-top:1rem}
table{border-collapse:collapse;margin:.75rem 0 1.5rem;width:100%}
th,td{text-align:right;padding:.35rem .6rem;border-bottom:1px solid #e3e7ec}
th:first-child,td:first-child{text-align:left}
th{font-weight:600;color:#4a5666}
.call{font-size:1.2rem;font-weight:600}
.on{background:#eef4fb}
"""


def _points(value: Fraction) -> str:
    return f"{float(value):.1f}"


def _percent(value: Fraction) -> str:
    return f"{float(100 * value):.1f}%"


def _table(head: list[str], rows: list[list[str]], marked: int | None = None) -> str:
    out = ["<table><tr>", *(f"<th>{escape(h)}</th>" for h in head), "</tr>"]
    for number, row in enumerate(rows):
        out.append('<tr class="on">' if number == marked else "<tr>")
        out += [f"<td>{escape(cell)}</td>" for cell in row]
        out.append("</tr>")
    return "".join([*out, "</table>"])


def explain(campaign: Campaign, solver: Solver[State]) -> str:
    """Tonight's decision in one sentence."""
    options = solver.options(campaign.start())
    best = solver.best(campaign.start())
    other = next(a for a in options if a != best)
    verb = "Observe tonight" if best == OBSERVE else "Wait"
    if options[best][0] == options[other][0]:
        return f"{verb}. Both choices score {_points(options[best][0])}; coverage breaks the tie."
    return (f"{verb}. Expected score {_points(options[best][0])}, "
            f"against {_points(options[other][0])} for the alternative.")


def _section(campaign: Campaign) -> str:
    solver: Solver[State] = Solver(campaign)
    sites = [
        [s.name, STATUS_LABELS[s.status], "clear" if s.clear else "bad"]
        for s in campaign.sites
    ]
    rules = [
        [name, _points(r.score), _percent(r.any_excellent), _percent(r.empty), _points(r.coverage)]
        for name, r in compare(campaign, solver).items()
    ]
    sweep: list[list[str]] = []
    marked = None
    for penalty in sorted({*map(Fraction, PENALTIES), campaign.empty_penalty}):
        variant = replace(campaign, empty_penalty=penalty)
        variant_solver: Solver[State] = Solver(variant)
        result = outcome(variant, variant_solver.best)
        if penalty == campaign.empty_penalty:
            marked = len(sweep)
        sweep.append([str(penalty), variant_solver.best(variant.start()),
                      _percent(result.any_excellent), _percent(result.empty)])
    return "".join([
        f"<section><h2>{escape(campaign.name)}</h2><p>{escape(campaign.description)}</p>",
        f'<p class="call">{escape(explain(campaign, solver))}</p>',
        _table(["Site", "Status", "Sky tonight"], sites),
        "<h3>Against simple rules</h3>",
        _table(["Rule", "Score", "Any excellent night", "Ends empty", "Coverage"], rules, 0),
        "<h3>What it costs to avoid ending empty</h3>",
        _table(["Penalty", "Tonight", "Any excellent night", "Ends empty"], sweep, marked),
        "</section>",
    ])


def render(campaigns: list[Campaign]) -> str:
    return "".join([
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width">',
        f"<title>Night decisions</title><style>{STYLE}</style></head><body>",
        "<h1>Observe tonight, or wait?</h1>",
        f"<p>{INTRO}</p>",
        *map(_section, campaigns),
        "</body></html>\n",
    ])

import argparse
import sys
from pathlib import Path

from nightplan import journal, report
from nightplan.campaign import ScenarioError, State, load
from nightplan.engine import Solver


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nightplan", description="Observe tonight, or wait?")
    commands = parser.add_subparsers(dest="command", required=True)

    decide = commands.add_parser("decide", help="tonight's decision for a scenario")
    decide.add_argument("scenario", type=Path)

    simulate = commands.add_parser("run", help="run or resume a campaign with a decision log")
    simulate.add_argument("scenario", type=Path)
    simulate.add_argument("--seed", type=int, default=1)
    simulate.add_argument("--log", type=Path, required=True)

    page = commands.add_parser("report", help="write a static HTML report")
    page.add_argument("scenarios", type=Path, nargs="+")
    page.add_argument("--out", type=Path, default=Path("out/report.html"))

    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            html = report.render([load(path) for path in args.scenarios])
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(html)
            print(f"Wrote {args.out}")
            return 0
        campaign = load(args.scenario)
        solver: Solver[State] = Solver(campaign)
        if args.command == "decide":
            print(report.explain(campaign, solver))
            return 0
        for record in journal.run(campaign, solver, args.seed, args.log):
            if record["kind"] == "decision":
                print(f"Night {record['night']}: {record['decision']}")
            elif record["kind"] == "end":
                print(f"Finished with excellence {record['excellence']} of 100")
    except (ScenarioError, journal.JournalError) as error:
        print(f"nightplan: {error}", file=sys.stderr)
        return 2
    return 0

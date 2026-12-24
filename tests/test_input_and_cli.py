import pytest
from helpers import SCENARIOS, raw

from nightplan.campaign import ScenarioError, parse
from nightplan.cli import main


def broken_site(**changes):
    data = raw()
    data["sites"][0].update(changes)
    return data


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (raw(budget=6), "budget"),
        (raw(gain=[0, 1]), "gain"),
        (raw(gain=[0, 1, "0.5"]), "gain"),
        (raw(pair_points={"Alto+Mesa": 100}), "every pair"),
        (raw(pair_points={"Alto+Mesa": 50, "Alto+Ilha": 35, "Mesa+Ilha": 20}), "add up to 100"),
        (raw(empty_penalty=-1), "negative"),
        (broken_site(stays_clear=0.8), "as text"),
        (broken_site(clears_up="1.2"), "between 0 and 1"),
        (raw(usable_at=95), "usable_at"),
        (raw(usable_at=0), "usable_at"),
        (broken_site(clear="yes"), "clear"),
        (broken_site(status="asleep"), "status"),
        (broken_site(breaks={"short": "0.5", "long": "0.5", "lost": "0.1"}), "more than 1"),
    ],
)
def test_rejects_bad_scenarios(data, message):
    with pytest.raises(ScenarioError, match=message):
        parse(data)


def test_decide_prints_the_decision(capsys):
    assert main(["decide", str(SCENARIOS / "best-site-short-repair.json")]) == 0
    assert capsys.readouterr().out.startswith("Wait. Expected score")


def test_run_writes_a_log_and_can_be_repeated(tmp_path, capsys):
    log = tmp_path / "deep" / "log.jsonl"
    command = ["run", str(SCENARIOS / "site-destroyed.json"), "--seed", "2", "--log", str(log)]
    assert main(command) == 0
    first, saved = capsys.readouterr().out, log.read_bytes()
    assert first.startswith("Night 1: observe") and "Finished with excellence" in first
    assert main(command) == 0
    assert capsys.readouterr().out == first
    assert log.read_bytes() == saved


def test_missing_file_is_a_clean_error(capsys):
    assert main(["decide", "nowhere.json"]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_report_is_one_file_without_network(tmp_path):
    out = tmp_path / "r.html"
    assert main(["report", str(SCENARIOS / "site-destroyed.json"), "--out", str(out)]) == 0
    html = out.read_text()
    assert "site-destroyed" in html
    assert "<script" not in html and "http" not in html

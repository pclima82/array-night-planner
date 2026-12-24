import os
import signal
import subprocess
import sys
import time

import pytest
from helpers import SCENARIOS

from nightplan.campaign import load
from nightplan.engine import Solver
from nightplan.journal import JournalError, run

SCENARIO = SCENARIOS / "best-site-short-repair.json"


@pytest.fixture(scope="module")
def solved():
    campaign = load(SCENARIO)
    solver = Solver(campaign)
    solver.value(campaign.start())
    return campaign, solver


def test_resumes_from_a_cut_at_any_byte(solved, tmp_path):
    path = tmp_path / "log.jsonl"
    run(*solved, 7, path)
    full = path.read_bytes()
    assert full.count(b"\n") >= 4
    for cut in range(0, len(full), 13):
        path.write_bytes(full[:cut])
        run(*solved, 7, path)
        assert path.read_bytes() == full, cut


def test_running_again_changes_nothing(solved, tmp_path):
    path = tmp_path / "log.jsonl"
    first = run(*solved, 3, path)
    before = path.read_bytes()
    assert run(*solved, 3, path) == first
    assert path.read_bytes() == before


def test_refuses_a_log_from_another_run(solved, tmp_path):
    path = tmp_path / "log.jsonl"
    run(*solved, 3, path)
    before = path.read_bytes()
    with pytest.raises(JournalError, match="line 1"):
        run(*solved, 4, path)
    path.write_bytes(before.replace(b'"wait"', b'"wAit"', 1))
    with pytest.raises(JournalError):
        run(*solved, 3, path)


def test_the_decision_is_on_disk_before_the_outcome(solved, tmp_path, monkeypatch):
    path = tmp_path / "log.jsonl"
    synced = []
    monkeypatch.setattr(os, "fsync", lambda fd: synced.append(path.read_bytes().count(b"\n")))
    log = run(*solved, 7, path)
    assert synced == list(range(1, len(log) + 1))
    kinds = [r["kind"] for r in log]
    assert kinds[:3] == ["start", "decision", "outcome"]


def test_survives_kill_dash_nine(solved, tmp_path):
    whole, broken = tmp_path / "whole.jsonl", tmp_path / "broken.jsonl"
    run(*solved, 7, whole)
    script = (
        "import sys, time, os\n"
        "from pathlib import Path\n"
        "from nightplan import journal\n"
        "from nightplan.campaign import load\n"
        "from nightplan.engine import Solver\n"
        "real = os.fsync\n"
        "journal.os.fsync = lambda fd: (real(fd), time.sleep(0.5))\n"
        "journal.run(c := load(Path(sys.argv[1])), Solver(c), 7, Path(sys.argv[2]))\n"
    )
    process = subprocess.Popen([sys.executable, "-c", script, str(SCENARIO), str(broken)],
                               cwd=SCENARIOS.parent)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if broken.exists() and broken.read_bytes().count(b"\n") >= 2:
            break
        time.sleep(0.02)
    process.send_signal(signal.SIGKILL)
    assert process.wait() == -signal.SIGKILL
    assert 2 <= broken.read_bytes().count(b"\n") < whole.read_bytes().count(b"\n")
    run(*solved, 7, broken)
    assert broken.read_bytes() == whole.read_bytes()

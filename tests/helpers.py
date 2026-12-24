import copy
import json
from pathlib import Path
from typing import Any

SCENARIOS = Path(__file__).parent.parent / "scenarios"


def raw(name: str = "all-ready", **changes: Any) -> dict[str, Any]:
    return json.loads((SCENARIOS / f"{name}.json").read_text()) | changes


def calm(**changes: Any) -> dict[str, Any]:
    """A world where nothing changes overnight: always clear, nothing breaks."""
    data = copy.deepcopy(raw(**changes))
    for site in data["sites"]:
        site.update(stays_clear=1, clears_up=0)
        site["breaks"] = {"short": 0, "long": 0, "lost": 0}
    return data

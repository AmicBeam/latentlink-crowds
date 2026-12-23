"""Offline reference for A04. Inputs are synthetic decisions, never live permissions."""

import json
import re
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def delivery(state: dict[str, bool]) -> str:
    if not state["allowed"] or not state["current"] or state["stopped"] or state["expired"]:
        return "discard"
    if not state["checkable"]:
        return "unknown"
    if state["delivered"]:
        return "duplicate"
    if not state["material"]:
        return "silent"
    if not state["requested"]:
        return "inbox"
    if state["instant"] and state["trigger"] and not state["quiet"] and state["quota"]:
        return "notify"
    return "digest" if state["digest"] else "inbox"


def check_documents() -> int:
    count = 0
    for folder in ("", "docs", "specs", "checks/integration"):
        for path in (ROOT / folder).glob("*.md"):
            for target in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if target.startswith(("https://", "http://", "#")):
                    continue
                local = (path.parent / target.split("#")[0]).resolve()
                if ROOT not in local.parents or not local.is_file():
                    raise ValueError(f"{path.name}: unresolved local link {target}")
                count += 1
    return count


def main() -> None:
    data = json.loads((ROOT / "examples/autonomy.json").read_text(encoding="utf-8"))
    defaults = data["defaults"]
    for label, override, expected in data["cases"]:
        state = defaults | override
        if state.keys() != defaults.keys() or any(type(v) is not bool for v in state.values()):
            raise ValueError(f"Invalid fixture: {label}")
        result = delivery(state)
        if result != expected:
            raise ValueError(f"{label}: expected {expected}, got {result}")

    # Enumerate every boolean input to check non-delivery boundaries.
    for values in product((False, True), repeat=len(defaults)):
        state = dict(zip(defaults, values))
        outcome = delivery(state)
        if outcome in ("notify", "digest"):
            for key in ("allowed", "current", "requested", "checkable", "material"):
                if not state[key]:
                    raise ValueError(f"Delivery without {key}: {state}")
            if any(state[key] for key in ("stopped", "expired", "delivered")):
                raise ValueError(f"Stale or repeated delivery: {state}")
            if outcome == "digest" and not state["digest"]:
                raise ValueError(f"Unauthorized briefing: {state}")
            if outcome == "notify" and (
                state["quiet"] or not all(state[k] for k in ("instant", "trigger", "quota"))
            ):
                raise ValueError(f"Unauthorized notification: {state}")
    print(f"OK: {len(data['cases'])} cases, {2 ** len(defaults)} combinations, "
          f"{check_documents()} local references")


if __name__ == "__main__":
    main()

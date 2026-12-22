"""Compare observed commands with the immutable pre-handoff baseline."""
import json
import sys


def validate(rows):
    if not isinstance(rows, dict) or not rows:
        raise ValueError("expected a nonempty object keyed by command")
    for command, row in rows.items():
        if not command.strip() or not isinstance(row, dict):
            raise ValueError("missing command or observation")
        if set(row) == {"na"} and isinstance(row["na"], str) and row["na"].strip():
            continue
        if set(row) != {"exit", "count", "failures"}:
            raise ValueError(f"{command}: expected exit, count and failures")
        code, count, failures = row["exit"], row["count"], row["failures"]
        if code is not None and type(code) is not int:
            raise ValueError(f"{command}: invalid exit code")
        if count != "n/a" and count is not None and (type(count) is not int or count < 0):
            raise ValueError(f"{command}: invalid count")
        if not isinstance(failures, list) or not all(
            isinstance(x, str) and x.strip() for x in failures
        ) or len(set(failures)) != len(failures):
            raise ValueError(f"{command}: expected unique failure signatures")
        if code == 0 and failures:
            raise ValueError(f"{command}: successful command lists failures")
    return rows


def classify(before, after):
    if before is None or after is None:
        return "UNAVAILABLE"
    if "na" in before or "na" in after:
        return "NOT_APPLICABLE" if before == after else "UNAVAILABLE"
    if after["exit"] is None or before["exit"] is None:
        return "UNAVAILABLE"
    old, new = before["count"], after["count"]
    if new == 0 or (type(old) is int and type(new) is int and new < old):
        return "REGRESSION"
    if after["exit"] != 0:
        if before["exit"] == 0 or set(after["failures"]) - set(before["failures"]):
            return "REGRESSION"
        if after["exit"] != before["exit"] or not after["failures"]:
            return "UNAVAILABLE"
    if old is None or new is None or (old == "n/a") != (new == "n/a"):
        return "UNAVAILABLE"
    return "PASS" if after["exit"] == 0 else "PRE_EXISTING"


def compare(before, after):
    validate(before)
    validate(after)
    return {cmd: classify(before.get(cmd), after.get(cmd))
            for cmd in sorted(before.keys() | after.keys())}


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8") as source:
            results = compare(json.load(source), json.load(sys.stdin))
        print(json.dumps(results, indent=2))
        if "REGRESSION" in results.values():
            sys.exit(1)
        if "UNAVAILABLE" in results.values() or "PRE_EXISTING" in results.values():
            sys.exit(2)
    except (OSError, ValueError, IndexError) as error:
        sys.exit(f"Invalid gate data: {error}")

"""Local-only accounting from client JSON lines. No model or simulator imports."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path


def summarize(lines):
    result = {"runs": [], "finished": False, "stopped": False}
    run = stage = None
    for line in lines:
        if not line.endswith("\n"):
            # The writer may be appending the final record.
            result["partial_line"] = True
            break
        # In detached runs SSH diagnostics share the log. Never include their content.
        if not line.lstrip().startswith("{"):
            result["diagnostic_lines"] = result.get("diagnostic_lines", 0) + 1
            continue
        event = json.loads(line)
        kind = event["event"]
        if kind == "begin":
            run = dict(
                name=event["name"],
                parallel=event["parallel"],
                phases=[],
                completed=False,
                tokens=0,
                replies=0,
                errors=0,
                invalid=0,
                service_s=0.0,
                fetch_s=0.0,
                peak=0,
            )
            result["runs"].append(run)
            stage = None
        elif kind == "phase":
            if event["name"] != run["name"] or stage is not None:
                raise ValueError("inconsistent phase boundary")
            stage = dict(
                phase=event["phase"],
                fetch_s=event["fetch"],
                planned=event["count"],
                usage=Counter(),
                echo=Counter(),
                received=0,
                errors=0,
                invalid=0,
            )
            run["phases"].append(stage)
            run["fetch_s"] += stage["fetch_s"]
            latency = []
        elif kind == "reply":
            use = event["usage"]
            for name in (
                "input_tokens",
                "output_tokens",
                "cached_input_tokens",
                "reasoning_output_tokens",
            ):
                if use.get(name) is not None:
                    stage["usage"][name] += use[name]
            run["tokens"] += use["input_tokens"] + use["output_tokens"]
            run["replies"] += 1
            latency.append(event["seconds"])
            stage["echo"][event.get("echo") or "missing"] += 1
            if event["status"] == "ack":
                stage["received"] += 1
            else:
                run["invalid"] += 1
                stage["invalid"] += 1
        elif kind == "error":
            stage["errors"] += 1
            run["errors"] += 1
        elif kind == "calls":
            if (
                stage["received"] != event["ok"]
                or len(latency) + stage["errors"] != event["attempts"]
            ):
                raise ValueError("inconsistent attempt count")
            for key in ("peak", "throttled", "attempts", "seconds"):
                stage[key] = event[key]
            run["peak"] = max(run["peak"], stage["peak"])
            run["service_s"] += stage["seconds"]
            if latency:
                stage["p95_s"] = sorted(latency)[math.ceil(0.95 * len(latency)) - 1]
            stage = None
        elif kind == "completed":
            if run["name"] != event["name"] or stage is not None:
                raise ValueError("inconsistent completion")
            run["completed"] = True
            passed = event["summary"].get("passed", {})
            if passed and all(isinstance(v, dict) for v in passed.values()):
                run["episodes"] = len(passed)
                run["passed"] = {
                    mode: sum(bool(row[mode]) for row in passed.values())
                    for mode in ("compact", "detailed")
                }
                run["passed"]["both"] = sum(
                    row["compact"] and row["detailed"] for row in passed.values()
                )
        elif kind == "memory":
            if run["name"] != event["name"]:
                raise ValueError("inconsistent memory record")
            run["elapsed_s"] = event["elapsed"]
            run["rss_mib"] = round(event["peak_with_ssh"] / 1048576, 2)
            run["client_rss_mib"] = round(event["peak"] / 1048576, 2)
        elif kind in ("finished", "stopped"):
            result[kind] = True
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path)
    args = ap.parse_args()
    with args.log.open(encoding="utf-8") as lines:
        report = summarize(lines)
    print(json.dumps(report, indent=2, allow_nan=False))

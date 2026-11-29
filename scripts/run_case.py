"""Run one seeded or JSON-defined scenario and emit a replayable trace."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from scripts.build import DEFAULT_BUILD
from sim.board import Board
from sim.isa import MCU
from sim.model import POLICIES, Scenario
from sim.scenarios import named_cases


def run_case(mcu, case, policy, trace):
    execution = Board(case, policy, trace=trace).run(mcu)
    return {
        "policy": policy,
        "metrics": execution.metrics(),
        "frame": execution.frame,
        "boots": [asdict(boot) for boot in execution.boots],
        "violations": execution.violations,
        "events": execution.events,
    }


def main():
    cases = named_cases()
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--case", choices=tuple(cases), default="cascade")
    source.add_argument("--scenario", type=Path, help="One scenario object as JSON")
    parser.add_argument("--policy", choices=(*POLICIES, "all"), default="exact_static")
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-events", action="store_true")
    args = parser.parse_args()

    case = (Scenario.from_json(json.loads(args.scenario.read_text(encoding="utf-8")))
            if args.scenario else cases[args.case])
    mcu = MCU(args.build)
    policies = POLICIES if args.policy == "all" else (args.policy,)
    result = {"scenario": asdict(case), "runs": [
        run_case(mcu, case, policy, not args.no_events) for policy in policies
    ]}
    payload = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()

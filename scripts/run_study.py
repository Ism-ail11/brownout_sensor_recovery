"""Execute the paired simulator campaign and save raw data and summary tables."""
import argparse
import csv
from dataclasses import asdict
import gzip
import io
import json
from pathlib import Path
import platform

from scripts.analyze import analyze, plot
from scripts.build import DEFAULT_BUILD, ROOT
from scripts.run_case import run_case
from sim.isa import MCU
from sim.model import POLICIES
from sim.scenarios import CHANNEL_COUNTS, I2C_RATES, OUTAGES, PROFILES, TIMED_RATES, trials

DEFAULT_REPLICATES = 120
DEFAULT_TRIM_REPLICATES = 120
DEFAULT_SEED = 7310729
STUDY_POLICIES = {
    "trim_cost": ("exact_static", "exact_pruned"),
    "trim_boundary": ("exact_static", "exact_pruned"),
    "fallback_cost": ("exact_static", "nominal_timing", "nominal_fallback",
                      "search_fallback", "search_with_early_checks"),
    "timed": ("exact_static", "resort_per_last", "ordered_greedy", "exact_single_attempt",
              "exact_full_search", "boot_expiry", "refresh_all"),
    "sensor_timing": ("exact_static", "resort_per_last", "ordered_greedy",
                      "boot_expiry", "refresh_all", "nominal_fallback"),
    "history": ("exact_static", "ordered_greedy", "exact_latest_only"),
    "scaling": ("exact_static", "resort_per_last", "exact_full_search"),
}


def run_study(build, output, replicates, trim_replicates, seed, bootstrap):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    mcu = MCU(build)
    manifest = json.loads((Path(build) / "manifest.json").read_text(encoding="utf-8"))

    field_order = ("study", "profile", "outage_ticks", "replicate", "case", "seed",
                   "channels", "policy", "trim_delay", "fallback_delay", "window_count",
                   "spread_limit", "deadline", "planner_rate")
    count = cases = invalid = 0
    targeted = {}
    with (output / "raw_runs.csv").open("w", newline="", encoding="utf-8") as raw, \
         (output / "scenarios.jsonl.gz").open("wb") as scenario_file, \
         gzip.GzipFile(fileobj=scenario_file, filename="", mode="wb", mtime=0) as compressed, \
         io.TextIOWrapper(compressed, encoding="utf-8", newline="\n") as scenarios:
        writer = None
        for trial in trials(replicates, seed, trim_replicates):
            case = trial.scenario
            cases += 1
            scenarios.write(json.dumps(asdict(case), sort_keys=True) + "\n")
            policies = STUDY_POLICIES.get(trial.study, POLICIES)
            for policy in policies:
                result = run_case(mcu, case, policy, trial.study == "targeted")
                metrics = result["metrics"]
                if trial.study == "targeted":
                    targeted.setdefault(case.name, []).append(result)
                if writer is None:
                    writer = csv.DictWriter(raw, fieldnames=(*field_order, *metrics))
                    writer.writeheader()
                writer.writerow(dict(
                    study=trial.study, profile=trial.profile, outage_ticks=trial.outage,
                    replicate=trial.replicate, case=case.name, seed=case.seed,
                    channels=len(case.channels), policy=policy, trim_delay=case.trim_delay,
                    fallback_delay=case.fallback_delay,
                    window_count=len(case.windows), spread_limit=case.spread,
                    deadline=case.deadline, planner_rate=case.planner_rate, **metrics,
                ))
                count += 1
                invalid += bool(result["violations"])

    (output / "targeted_traces.json").write_text(
        json.dumps(targeted, indent=2) + "\n", encoding="utf-8"
    )
    metadata = {
        "schema_version": 2, "root_seed": seed, "main_replicates_per_cell": replicates,
        "trim_replicates_per_delay": trim_replicates, "bootstrap_draws": bootstrap,
        "outage_ticks": OUTAGES, "profiles": PROFILES, "policies": POLICIES,
        "timed_planner_rates": TIMED_RATES, "i2c_planner_rates": I2C_RATES,
        "scaling_channel_counts": CHANNEL_COUNTS,
        "scenario_count": cases, "run_count": count, "runs_with_invalid_publications": invalid,
        "python_version": platform.python_version(), "build": manifest,
    }
    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if invalid:
        raise AssertionError(f"{invalid} simulated runs published an invalid frame")
    analyze(output, bootstrap)
    return count, cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replicates", type=int, default=DEFAULT_REPLICATES)
    parser.add_argument("--trim-replicates", type=int, default=DEFAULT_TRIM_REPLICATES)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    parser.add_argument("--plots", action="store_true")
    args = parser.parse_args()
    if min(args.replicates, args.trim_replicates, args.bootstrap) < 1 or args.seed < 0:
        parser.error("replicates and bootstrap draws must be positive and seed nonnegative")
    count, cases = run_study(args.build, args.output, args.replicates,
                             args.trim_replicates, args.seed, args.bootstrap)
    if args.plots:
        plot(args.output)
    print(f"Completed {count:,} MCU runs across {cases:,} scenarios in {args.output}")


if __name__ == "__main__":
    main()

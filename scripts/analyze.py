"""Recompute descriptive summaries, matched comparisons, and paper figures."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import random
import statistics

from scripts.build import ROOT
from sim.model import POLICIES
from sim.scenarios import PROFILES

LABELS = {
    "exact_static": "Capture-aware",
    "exact_pruned": "Capture-aware + pruning",
    "refresh_all": "Reread all",
    "boot_expiry": "Boot expiry",
    "no_cascade": "One expiry pass",
    "index_order": "Index order",
    "completion_stamp": "Completion timestamps",
    "nominal_timing": "Nominal timing",
    "no_persistence": "No new persistence",
    "enumerate_all_last": "No common-readout fast path",
    "nominal_fallback": "Guarded midpoint",
    "search_fallback": "Guarded bound search",
    "search_with_early_checks": "Bound search with early checks",
    "resort_per_last": "Exact, per-candidate sorting",
    "ordered_greedy": "Order-aware greedy",
    "exact_latest_only": "Newest retained samples",
    "exact_single_attempt": "Exact, single attempt",
    "exact_full_search": "Exact, full search",
}
COLORS = {
    "exact_static": "#17646a", "exact_pruned": "#527536",
    "refresh_all": "#9c5330", "boot_expiry": "#61687b",
    "completion_stamp": "#805196",
    "nominal_timing": "#61687b", "nominal_fallback": "#9c5330",
    "search_fallback": "#805196", "search_with_early_checks": "#527536",
    "resort_per_last": "#9c5330", "ordered_greedy": "#805196",
    "exact_latest_only": "#61687b", "exact_full_search": "#805196",
}
PROFILE_LABELS = {
    "equal_readout": "Equal readout times",
    "capture_offsets": "Heterogeneous capture and readout",
    "short_windows": "Repeated short powered windows",
    "wide_jitter": "Wide timing variation",
}


def quantile(values, level):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * level
    left = int(position)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (position - left)


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source))


def write_csv(path, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as destination:
        writer = csv.DictWriter(destination, fieldnames=tuple(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(grouped):
    summaries = []
    for key, rows in sorted(grouped.items()):
        study, profile, outage, trim_delay, fallback_delay, rate, channels, policy = key
        count = len(rows)
        successful = [row for row in rows if row["valid"] == "1"]
        latency = [int(row["latency_ticks"]) for row in successful]
        summaries.append({
            "study": study, "profile": profile, "outage_ticks": outage,
            "trim_delay": trim_delay, "fallback_delay": fallback_delay, "policy": policy,
            "planner_rate": rate, "channels": channels,
            "runs": count, "valid_frames": len(successful),
            "valid_rate": len(successful) / count,
            "rejected_runs": sum(row["outcome"] == "rejected" for row in rows),
            "infeasible_runs": sum(row["outcome"] == "infeasible" for row in rows),
            "runs_with_violations": sum(int(row["violations"]) > 0 for row in rows),
            "mean_acquisition_ticks": statistics.mean(int(row["acquisition_ticks"]) for row in rows),
            "mean_sensor_attempts": statistics.mean(int(row["sample_attempts"]) for row in rows),
            "mean_nvm_writes": statistics.mean(int(row["nvm_writes"]) for row in rows),
            "mean_pruned_reads": statistics.mean(int(row["pruned_reads"]) for row in rows),
            "fallback_starts": sum(int(row["fallback_plans"]) > 0 for row in rows),
            "early_finishes": sum(int(row["early_finishes"]) for row in rows),
            "early_rejections": sum(int(row["early_rejections"]) for row in rows),
            "history_frames": sum(int(row.get("history_reused", 0)) for row in rows),
            "launch_retries": sum(int(row.get("launch_retries", 0)) for row in rows),
            "mean_power_losses": statistics.mean(int(row["power_losses"]) for row in rows),
            "median_latency_valid": quantile(latency, .50),
            "p95_latency_valid": quantile(latency, .95),
            "median_planner_instructions": quantile(
                [int(row["planner_instructions"]) for row in rows], .50),
            "mean_planner_ticks": statistics.mean(int(row.get("planner_ticks", 0)) for row in rows),
            "median_total_instructions": quantile(
                [int(row["instructions"]) for row in rows], .50),
            "max_ram_bytes": max(int(row["ram_bytes"]) for row in rows),
        })
    return summaries


def grouped_bootstrap(units, draws, seed):
    """Resample whole (profile, replicate) pairs across shared outage lengths."""
    rng = random.Random(seed)
    deltas = []
    acquisitions = []
    latencies = []
    for _ in range(draws):
        sample = rng.choices(units, k=len(units))
        valid_diff = sum(unit[0] for unit in sample)
        pair_count = sum(unit[1] for unit in sample)
        deltas.append(100 * valid_diff / pair_count)
        both = sum(unit[4] for unit in sample)
        if both:
            acquisitions.append(sum(unit[2] for unit in sample) / both)
            latencies.append(sum(unit[3] for unit in sample) / both)
    return tuple(quantile(series, level) for series in (deltas, acquisitions, latencies)
                 for level in (.025, .975))


def pair_summary(study, profile, delay, treatment, baseline, by_case, draws, seed,
                 *, planner_rate=0, channels=0):
    cluster = defaultdict(lambda: [0, 0, 0, 0, 0])
    baseline_successes = treatment_successes = 0
    shared_base_cost = shared_treat_cost = shared_latency_base = shared_latency_treat = 0
    prune_count = faster = slower = 0
    cost_treatment = cost_baseline = instr_treatment = instr_baseline = 0
    for values in by_case.values():
        candidate = values[treatment]
        original = values[baseline]
        key = candidate["profile"], candidate["replicate"]
        unit = cluster[key]
        valid_a = int(candidate["valid"])
        valid_b = int(original["valid"])
        baseline_successes += valid_b
        treatment_successes += valid_a
        unit[0] += valid_a - valid_b
        unit[1] += 1
        prune_count += int(candidate["pruned_reads"]) > 0
        cost_treatment += int(candidate["acquisition_ticks"])
        cost_baseline += int(original["acquisition_ticks"])
        instr_treatment += int(candidate.get("planner_instructions", 0))
        instr_baseline += int(original.get("planner_instructions", 0))
        if valid_a and valid_b:
            cost_a, cost_b = (int(row["acquisition_ticks"]) for row in (candidate, original))
            time_a, time_b = (int(row["latency_ticks"]) for row in (candidate, original))
            unit[2] += cost_a - cost_b
            unit[3] += time_a - time_b
            unit[4] += 1
            shared_base_cost += cost_b
            shared_treat_cost += cost_a
            shared_latency_base += time_b
            shared_latency_treat += time_a
            faster += time_a < time_b
            slower += time_a > time_b

    units = list(cluster.values())
    pairs = sum(unit[1] for unit in units)
    both = sum(unit[4] for unit in units)
    intervals = grouped_bootstrap(units, draws, seed)
    return {
        "study": study, "profile": profile,
        "trim_delay": delay if study.startswith("trim") else 0,
        "fallback_delay": delay if study == "fallback_cost" else 0,
        "planner_rate": planner_rate, "channels": channels,
        "treatment": treatment, "baseline": baseline, "paired_runs": pairs,
        "bootstrap_clusters": len(units), "shared_valid_frames": both,
        "valid_treatment": treatment_successes, "valid_baseline": baseline_successes,
        "delta_valid_pp": 100 * (treatment_successes - baseline_successes) / pairs,
        "valid_ci_low_pp": intervals[0], "valid_ci_high_pp": intervals[1],
        "mean_acquisition_treatment_all": cost_treatment / pairs,
        "mean_acquisition_baseline_all": cost_baseline / pairs,
        "mean_planner_instructions_treatment": instr_treatment / pairs,
        "mean_planner_instructions_baseline": instr_baseline / pairs,
        "mean_acquisition_treatment_shared": shared_treat_cost / both if both else None,
        "mean_acquisition_baseline_shared": shared_base_cost / both if both else None,
        "delta_acquisition_shared": (shared_treat_cost - shared_base_cost) / both if both else None,
        "acquisition_ci_low": intervals[2], "acquisition_ci_high": intervals[3],
        "delta_acquisition_percent_shared": (
            100 * (shared_treat_cost - shared_base_cost) / shared_base_cost
            if shared_base_cost else None
        ),
        "mean_latency_treatment_shared": shared_latency_treat / both if both else None,
        "mean_latency_baseline_shared": shared_latency_base / both if both else None,
        "delta_latency_shared": (shared_latency_treat - shared_latency_base) / both if both else None,
        "latency_ci_low": intervals[4], "latency_ci_high": intervals[5],
        "treatment_pruned_at_least_one": prune_count,
        "treatment_faster_shared": faster, "treatment_slower_shared": slower,
    }


def analyze(directory, draws=1000):
    directory = Path(directory)
    rows = read_csv(directory / "raw_runs.csv")
    if not rows:
        raise ValueError("No simulator runs to analyze")
    grouped = defaultdict(list)
    main_by_profile = defaultdict(lambda: defaultdict(dict))
    sensitivity = defaultdict(lambda: defaultdict(dict))
    new_studies = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        study, profile = row["study"], row["profile"]
        trim_delay, fallback_delay = int(row["trim_delay"]), int(row["fallback_delay"])
        rate = int(row.get("planner_rate", 0))
        channels = int(row["channels"]) if study == "scaling" else 0
        grouped[study, profile, int(row["outage_ticks"]), trim_delay,
                fallback_delay, rate, channels, row["policy"]].append(row)
        if study == "main":
            main_by_profile[profile][row["case"]][row["policy"]] = row
            main_by_profile["all"][row["case"]][row["policy"]] = row
        elif study.startswith("trim"):
            sensitivity[study, trim_delay][row["case"]][row["policy"]] = row
        elif study == "fallback_cost":
            sensitivity[study, fallback_delay][row["case"]][row["policy"]] = row
        elif study != "targeted":
            new_studies[study, profile, rate, channels][row["case"]][row["policy"]] = row

    summaries = summarize(grouped)
    write_csv(directory / "summary.csv", summaries)
    paired = []
    for profile in ("all", *PROFILES):
        by_case = main_by_profile[profile]
        available = next(iter(by_case.values()))
        comparisons = [("exact_static", baseline) for baseline in POLICIES
                       if baseline not in {"exact_static", "exact_pruned",
                                           "nominal_fallback", "search_fallback",
                                           "search_with_early_checks"}]
        comparisons.extend((("exact_pruned", "exact_static"),
                            ("nominal_fallback", "exact_static"),
                            ("search_fallback", "exact_static"),
                            ("search_fallback", "nominal_fallback"),
                            ("search_fallback", "nominal_timing"),
                            ("search_with_early_checks", "search_fallback"),
                            ("search_with_early_checks", "exact_static"),
                            ("search_with_early_checks", "nominal_fallback")))
        for treatment, baseline in comparisons:
            if treatment in available and baseline in available:
                paired.append(pair_summary("main", profile, 0, treatment, baseline,
                                           by_case, draws, 7081 + len(paired)))
    for (study, delay), by_case in sorted(sensitivity.items()):
        comparisons = (("exact_pruned", "exact_static"),) if study.startswith("trim") else (
            ("search_fallback", "nominal_fallback"), ("search_fallback", "exact_static"),
            ("search_with_early_checks", "search_fallback"),
        )
        for treatment, baseline in comparisons:
            paired.append(pair_summary(study, "wide_jitter", delay, treatment, baseline,
                                       by_case, draws, 7081 + len(paired)))
    new_baselines = {
        "timed": ("ordered_greedy", "resort_per_last", "exact_single_attempt",
                  "exact_full_search", "boot_expiry", "refresh_all"),
        "sensor_timing": ("ordered_greedy", "resort_per_last", "boot_expiry",
                          "refresh_all", "nominal_fallback"),
        "history": ("exact_latest_only",),
        "scaling": ("resort_per_last", "exact_full_search"),
    }
    for (study, profile, rate, channels), by_case in sorted(new_studies.items()):
        for baseline in new_baselines[study]:
            paired.append(pair_summary(study, profile, 0, "exact_static", baseline,
                                       by_case, draws, 7081 + len(paired),
                                       planner_rate=rate, channels=channels))
    write_csv(directory / "paired.csv", paired)
    return summaries, paired


def plot(directory):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as error:
        raise SystemExit("Plotting requires matplotlib. The CSV studies are already saved.") from error

    matplotlib.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False,
        "axes.spines.right": False, "axes.labelcolor": "#283841",
        "xtick.color": "#354651", "ytick.color": "#354651", "pdf.fonttype": 42,
    })
    directory = Path(directory)
    summaries = read_csv(directory / "summary.csv")
    paired = read_csv(directory / "paired.csv")

    fig, axes = plt.subplots(2, 2, figsize=(8, 5.1), sharex=True, sharey=True)
    show = ("exact_static", "refresh_all", "boot_expiry", "completion_stamp")
    styles = ("-", "--", "-.", ":")
    markers = ("o", "s", "^", "D")
    handles = []
    for ax, profile in zip(axes.flat, PROFILES):
        for policy, style, marker in zip(show, styles, markers):
            rows = sorted(
                (r for r in summaries if r["study"] == "main" and
                 r["profile"] == profile and r["policy"] == policy),
                key=lambda row: int(row["outage_ticks"]),
            )
            line, = ax.plot([int(r["outage_ticks"]) for r in rows],
                            [100 * float(r["valid_rate"]) for r in rows],
                            color=COLORS[policy], marker=marker, linestyle=style,
                            markersize=3.5, linewidth=1.5, label=LABELS[policy])
            if profile == PROFILES[0]:
                handles.append(line)
        ax.set_title(PROFILE_LABELS[profile], loc="left", fontweight="bold", fontsize=9)
        ax.set_ylim(0, 103)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.grid(axis="y", color="#dbe3e7", linewidth=.65)
    for ax in axes[:, 0]:
        ax.set_ylabel("Valid frames (%)")
    for ax in axes[-1, :]:
        ax.set_xlabel("Initial outage (virtual ticks)")
    fig.legend(handles=handles, loc="upper center", ncol=4, frameon=False,
               bbox_to_anchor=(.5, .995), fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, .93), pad=1.35)
    fig.savefig(directory / "valid_frames.pdf", metadata={"CreationDate": None})
    fig.savefig(directory / "valid_frames.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(8.3, 3.2))
    selected = [
        ("capture_offsets", "completion_stamp", "Capture timestamps"),
        ("all", "no_cascade", "Cascading expiry"),
        ("all", "index_order", "Deadline order"),
        ("short_windows", "no_persistence", "Persistent samples"),
    ]
    bars, labels, lower, upper = [], [], [], []
    for profile, policy, label in selected:
        row = next(row for row in paired if row["study"] == "main" and
                   row["profile"] == profile and row["baseline"] == policy and
                   row["treatment"] == "exact_static")
        delta = float(row["delta_valid_pp"])
        labels.append(label)
        bars.append(delta)
        lower.append(max(0, delta - float(row["valid_ci_low_pp"])))
        upper.append(max(0, float(row["valid_ci_high_pp"]) - delta))
    x = range(len(labels))
    axes[0].barh(list(x), bars, color=COLORS["exact_static"], height=.56,
                 xerr=[lower, upper], error_kw={"capsize": 3, "linewidth": .9})
    axes[0].set_yticks(list(x), labels)
    axes[0].invert_yaxis()
    axes[0].axvline(0, color="#354651", linewidth=.8)
    axes[0].set_xlabel("Valid-frame gain (percentage points)")
    axes[0].set_title("Against the corresponding ablation", loc="left", fontsize=9,
                      fontweight="bold")

    trim = sorted((row for row in paired if row["study"] == "trim_boundary"),
                  key=lambda row: int(row["trim_delay"]))
    costs = [int(row["trim_delay"]) for row in trim]
    for key, name, style in (("delta_acquisition_shared", "Acquisition", "--"),
                             ("delta_latency_shared", "Reboot to publication", "-")):
        values = [float(row[key]) if row[key] else float("nan") for row in trim]
        axes[1].plot(costs, values, marker="o", linestyle=style, label=name, markersize=4)
    axes[1].axhline(0, color="#354651", linewidth=.8)
    axes[1].set_xticks(costs)
    axes[1].set_xlabel("Cost per pruning pass (virtual ticks)")
    axes[1].set_ylabel("Mean change vs. static (ticks)")
    axes[1].set_title("Pruning near the expiry boundary", loc="left", fontsize=9,
                      fontweight="bold")
    axes[1].legend(frameon=False, fontsize=7, loc="best")
    fig.tight_layout(w_pad=2.3)
    fig.savefig(directory / "ablations.pdf", metadata={"CreationDate": None})
    fig.savefig(directory / "ablations.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(8.3, 3.25))
    choices = ("exact_static", "nominal_timing", "nominal_fallback", "search_with_early_checks")
    for axis, study, field, xlabel in (
        (axes[0], "main", "outage_ticks", "Initial outage (virtual ticks)"),
        (axes[1], "fallback_cost", "fallback_delay", "Fallback overhead (virtual ticks)"),
    ):
        for policy, style, marker in zip(choices, styles, markers):
            rows = sorted(
                (row for row in summaries if row["study"] == study and
                 row["profile"] == "wide_jitter" and row["policy"] == policy),
                key=lambda row: int(row[field]),
            )
            axis.plot([int(row[field]) for row in rows],
                      [100 * float(row["valid_rate"]) for row in rows],
                      color=COLORS[policy], marker=marker, linestyle=style,
                      markersize=3.5, linewidth=1.5, label=LABELS[policy])
        axis.set_xlabel(xlabel)
        axis.grid(axis="y", color="#dbe3e7", linewidth=.65)
    axes[0].set_ylabel("Valid frames (%)")
    axes[0].set_title("Wide jitter campaign", loc="left", fontsize=9, fontweight="bold")
    axes[1].set_title("Independent jitter cohort", loc="left", fontsize=9, fontweight="bold")
    axes[1].set_xticks([0, 1, 4, 8])
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center",
               ncol=4, frameon=False, fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, .90), w_pad=2.0)
    fig.savefig(directory / "fallback.pdf", metadata={"CreationDate": None})
    fig.savefig(directory / "fallback.png", dpi=170)
    plt.close(fig)

    if not any(row["study"] == "timed" for row in summaries):
        return
    fig, axes = plt.subplots(2, 2, figsize=(8.5, 6.0))
    for ax in axes.flat:
        ax.grid(axis="y", color="#dbe3e7", linewidth=.65)

    def draw(ax, xs, ys, policy, pos, label=None):
        ax.plot(xs, ys, color=COLORS.get(policy, "#61687b"),
                linestyle=styles[pos % len(styles)], marker=markers[pos % len(markers)],
                markersize=3.5, linewidth=1.5, label=label or LABELS[policy])

    for pos, policy in enumerate(("exact_static", "ordered_greedy", "resort_per_last")):
        valid, total = defaultdict(int), defaultdict(int)
        for row in summaries:
            if row["study"] == "timed" and row["profile"] == "short_windows" and row["policy"] == policy:
                rate = int(row["planner_rate"])
                valid[rate] += int(row["valid_frames"])
                total[rate] += int(row["runs"])
        rates = sorted(total)
        draw(axes[0, 0], range(len(rates)), [100 * valid[rate] / total[rate] for rate in rates],
             policy, pos, "Exact" if pos == 0 else None)
    axes[0, 0].set_xticks(range(len(rates)), ["Uncharged" if rate == 0 else str(rate) for rate in rates])
    axes[0, 0].set_xlabel("Planner instructions per tick")
    axes[0, 0].set_ylabel("Valid frames (%)")
    axes[0, 0].set_title("Short powered windows", loc="left", fontweight="bold", fontsize=9)
    axes[0, 0].legend(frameon=False, fontsize=7)

    for pos, policy in enumerate(("exact_static", "exact_full_search", "resort_per_last")):
        rows = sorted((row for row in summaries if row["study"] == "scaling" and
                       row["policy"] == policy), key=lambda row: int(row["channels"]))
        draw(axes[0, 1], [int(row["channels"]) for row in rows],
             [float(row["median_planner_instructions"]) for row in rows], policy, pos,
             "Exact" if pos == 0 else None)
    axes[0, 1].set_xlabel("Sensor channels")
    axes[0, 1].set_ylabel("Median planner instructions")
    axes[0, 1].set_xticks([3, 6, 9, 12])
    axes[0, 1].set_title("Scheduler cost by channel count", loc="left", fontweight="bold", fontsize=9)
    axes[0, 1].legend(frameon=False, fontsize=7)

    for pos, policy in enumerate(("exact_static", "exact_latest_only")):
        rows = sorted((row for row in summaries if row["study"] == "history" and
                       row["policy"] == policy and row["planner_rate"] == "600"),
                      key=lambda row: int(row["outage_ticks"]))
        draw(axes[1, 0], [int(row["outage_ticks"]) for row in rows],
             [float(row["mean_acquisition_ticks"]) for row in rows], policy, pos,
             "Two retained samples" if pos == 0 else None)
    axes[1, 0].set_xlabel("Initial outage (virtual ticks)")
    axes[1, 0].set_ylabel("Mean acquisition per request (ticks)")
    axes[1, 0].set_title("Partial updates before an outage", loc="left", fontweight="bold", fontsize=9)
    axes[1, 0].legend(frameon=False, fontsize=7)

    for pos, policy in enumerate(("exact_static", "ordered_greedy", "refresh_all", "boot_expiry")):
        rows = sorted((row for row in summaries if row["study"] == "sensor_timing" and
                       row["policy"] == policy and row["planner_rate"] == "600"),
                      key=lambda row: int(row["outage_ticks"]))
        draw(axes[1, 1], [int(row["outage_ticks"]) / 10 for row in rows],
             [100 * float(row["valid_rate"]) for row in rows], policy, pos,
             "Exact" if pos == 0 else None)
    axes[1, 1].set_xlabel("Initial outage (modeled ms)")
    axes[1, 1].set_ylabel("Valid frames (%)")
    axes[1, 1].set_title("Datasheet-anchored I²C workloads", loc="left", fontweight="bold", fontsize=9)
    axes[1, 1].legend(frameon=False, fontsize=7)
    fig.tight_layout(w_pad=2.4, h_pad=2.0)
    fig.savefig(directory / "timed_recovery.pdf", metadata={"CreationDate": None})
    fig.savefig(directory / "timed_recovery.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ROOT / "results")
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--plots", action="store_true")
    args = parser.parse_args()
    if args.bootstrap < 1:
        parser.error("bootstrap draws must be positive")
    analyze(args.results, args.bootstrap)
    if args.plots:
        plot(args.results)


if __name__ == "__main__":
    main()

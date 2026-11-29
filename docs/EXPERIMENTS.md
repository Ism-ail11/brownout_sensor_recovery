# Experiment protocol

## Workloads and pairing

The main campaign uses four synthetic profiles and six initial outage lengths of 2, 8, 16, 32, 64, and 112 ticks. Each cell contains 120 replicates. A replicate shares its initial sensor history and channel characteristics across outage lengths. The profiles cover equal readout durations, heterogeneous capture and readout, repeated short powered windows, and independent timing jitter. The short-window generator deliberately limits each powered interval to a fraction of the time required to acquire every channel.

The additional campaigns probe specific effects.

| Study | Design and purpose |
|---|---|
| Timed replay | Independently seeded capture-offset and short-window cases at three charged planner throughputs and an uncharged control. Every policy sees the same input for each throughput. |
| Partial prior sampling | Each case starts with a coherent complete sampling pass followed by a partial second pass. Both committed slots are available. Compare access to both samples with newest-only recovery under charged and uncharged planning. |
| Datasheet-anchored I²C | Mixed ADC, current-monitor, and temperature conversion durations. Vary the initial outage, modeled instruction throughput, and powered windows. |
| Channel scaling | Independently seeded 3-, 6-, 9-, and 12-channel cases with age and spread ranges scaled by channel count. Report planner work with and without the mandatory-read shortcut and reused sorts. |
| Optional runtime policies | Pruning overhead around an expiry boundary and on a broader jitter cohort. A separate cohort varies the startup cost of guarded fallback. |

All involved policies see the same stored records, power schedule, ages, spread, and delay on each paired run. Channel and attempt number determine the seeded draw for each acquisition phase, so changing the order preserves draws for the same channel and read attempt. The entire input corpus is provided as one scenario object per line in `results/scenarios.jsonl.gz`. The named cases have full event traces in `results/targeted_traces.json`.

## Planner-time and I²C models

In each marked planner phase, at configured throughput `r`, virtual time advances by one tick when instructions 1, `r+1`, and so on are started. A phase with `N` started instructions thus takes `ceil(N/r)` ticks. The final MMIO phase marker counts toward the charge. The CPU stops at the first instruction assigned to a powered-window boundary, before that instruction's side effects. Clock reads within a phase see charges accrued so far. Rate zero is the uncharged control. Boot setup, driver instructions outside marked phases, and instruction-specific cycle variation are abstracted. Isolated sensor, persistence, and publication delays are charged separately.

For the I²C cohort, one virtual tick represents 100 µs. The nominal pre-capture anchors are ADS1115 conversions at 860 and 250 samples/s, INA226 nominal conversion settings of 140, 588, and 1,100 µs, and a TMP117 active conversion at 15.5 ms. The generator samples four to six of these roles and rounds both modeled conversion endpoints at ±10% of the nominal anchors up to whole ticks. These variation intervals are experiment parameters. It adds a 36-bit transaction for triggering and one or two modeled 45-bit register reads at 100 or 400 kHz after capture. Readout overhead, atomic storage timing, scheduling ages, and power windows are simulation inputs. Planner rates of 600 and 2,400 instructions per tick correspond to stylized 6 and 24 million instructions/s. [ADS1115 datasheet](https://www.ti.com/lit/ds/symlink/ads1115.pdf) · [INA226 configuration](https://software-dl.ti.com/zephyr-sdk/esd/AM13E2X/01_00_00_02/exports/zephyr/build/dts/api/bindings/sensor/ti,ina226.html) · [TMP117 datasheet](https://www.ti.com/lit/ds/symlink/tmp117.pdf)

## Policies and controls

| Policy | Behavior |
|---|---|
| `exact_static` | Uses both committed samples for zero-read recovery, a mandatory-read lower bound, shared sorted lists, and an actual-launch check in timed runs |
| `ordered_greedy` | Uses the same retained history and launch handling. Picks the longest readout among initially necessary channels as its last read, propagates all subsequent expirations, and orders the rest by deadline. |
| `resort_per_last` | Equivalent fixed-launch optimization with last-channel-specific sorting, the same history, and the same timed launch checks |
| `exact_full_search` | Allows shared sorting and bypasses the mandatory-bound shortcut |
| `exact_latest_only` | Limits the solver to the newest committed sample on each channel |
| `exact_single_attempt` | Checks the actual launch and drops an expired plan at that point |
| `exact_pruned` | Tries to remove a suffix read after a short acquisition |
| `refresh_all` | Rereads every channel, using a feasible upper-bound order when available |
| `boot_expiry` | Rereads only channels that are missing or expired at boot |
| `no_cascade` | Checks cached deadlines against the initial projected finish once |
| `index_order` | Restricts selected reads to ascending channel index |
| `completion_stamp` | Plans using the end of readout and persistence as the timestamp |
| `nominal_timing` | Plans using midpoint durations from the outset |
| `no_persistence` | Keeps new samples in volatile memory and pays the same modeled storage delay |
| `enumerate_all_last` | Uses candidate-specific sorting even when readout durations are equal |
| `nominal_fallback` | Tries an exact upper-bound plan, then tries the midpoint on infeasibility |
| `search_fallback` | Searches eight progressively conservative levels below the upper endpoint |
| `search_with_early_checks` | Uses the same bound search and checks for early delivery or impossibility after each read |

Fixed-mask policies attempt their reads when the upper-bound projection fails because realized jitter can still permit a valid result. All policies share the final timestamp guard and the virtual board always uses actual capture times. Multiple equally optimal plans may order the same reads differently and thus expose different persistent prefixes to a cut.

## Metrics and analysis

The board independently checks that each published payload came from an observed sample. It checks per-channel age, frame timestamp spread, and the publication deadline. The delivery denominator includes every request, including partial attempts, infeasible schedules, and rejections.

Acquisition ticks include time in capture, readout, and storage, including interrupted work. End-to-end latency starts at the first reboot and includes timed planning and later off intervals when applicable. Conditional latency and acquisition comparisons use only pairs in which both runs published a valid frame. Per-request acquisition and instruction counts retain unsuccessful runs. Report both where applicable.

The interpreter counts started instructions and records the lowest SRAM address touched. Planner instructions, planner ticks, elapsed ticks, and word writes are distinct metrics. The analysis reports 95% percentile intervals over 1,000 bootstrap resamples. A resampling unit is a matched profile and replicate across the related outage settings. Intervals quantify variability under these generators.

## Scenario format

A scenario is a JSON object. `initial` supplies one absolute timestamp or `null` per channel. The optional `alternate` supplies the second slot for every channel. Firmware picks the newest timestamp if both slots are valid. `windows` contains ordered `[start, end]` pairs with an off gap. A cut wins ties at an exact time boundary.

```json
{
  "name": "compatible-history",
  "seed": 0,
  "channels": [
    {"capture_min": 4, "capture_max": 4, "readout_min": 0, "readout_max": 0, "max_age": 60},
    {"capture_min": 4, "capture_max": 4, "readout_min": 0, "readout_max": 0, "max_age": 60},
    {"capture_min": 4, "capture_max": 4, "readout_min": 0, "readout_max": 0, "max_age": 60}
  ],
  "initial": [80, 81, 82],
  "alternate": [null, 100, null],
  "windows": [[100, 190]],
  "spread": 3,
  "planner_rate": 600
}
```

Save the object and run `python3 -m scripts.run_case --scenario example.json`. Optional nonnegative delays are `publish_delay` (default 1), `plan_delay`, `trim_delay`, `fallback_delay`, and `fram_word_ticks` (default 0 for the latter four). `deadline` is an optional absolute publication tick. `fault` can specify an exact event count, for example `{"event": "after_write", "occurrence": 3}`. Supported events are `before_sensor`, `after_capture`, `after_readout`, `before_write`, `after_write`, and `before_publish`.

The MMIO layout is in `firmware/protocol.h`. Each boot starts at the ELF entry with clean SRAM and retained FRAM.

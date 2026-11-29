# Sensor recovery after microcontroller brownouts

This artifact implements a firmware scheduler that finds the minimum worst-case sensor acquisition time for a fresh, time-aligned frame after reset. It can use both committed samples on each channel to recover a frame without starting a sensor. When a read is necessary, a mandatory-read bound and shared sorted deadline lists reduce planning work. In timed runs the firmware accounts for planner execution and checks the clock before it launches a schedule.

All campaign runs execute a bare-metal C binary on a self-contained 32-bit Intel MCU instruction model. The virtual board supplies the sensors, retained clock and memory, and power cuts. The simulator verifies the GNU-disassembled instruction bytes against the ELF.

## Run it

Use Linux or WSL on x86-64 with Python 3.10 or newer, GNU Make, GCC with Intel MCU target support, and GNU binutils. The recorded toolchain is GCC 14.2.0, binutils 2.44, and Python 3.12.14. The build uses freestanding headers. Matplotlib is needed to regenerate figures.

```sh
make test
python3 -m scripts.run_case --case compatible_history --policy all --no-events
make quick
```

To reproduce the full campaign and figures, run

```sh
make study
make figures
```

The output directory is `build/reproduced` by default. Set `OUT` on the Make command line to choose another. The recorded run is in `results/`.

```sh
python3 -m scripts.run_case --case plan_ages_during_compute --policy exact_static
python3 -m scripts.run_case --case order_aware_greedy --policy ordered_greedy
python3 -m scripts.run_study --help
```

The `--scenario` option to `scripts.run_case` accepts one JSON object. See [the workload and input format](docs/EXPERIMENTS.md).

## Recorded findings

- At 12 channels, the optimized exact planner reduced median planner work from **41,336 to 2,430 instructions** compared with sorting separately for each candidate last read. Both delivered 87 of 120 frames with the same acquisition cost in the scaling cohort.
- When instruction time was charged at 600 instructions per tick, it recovered **208 of 360** frames in short powered windows. Per-candidate sorting recovered 182 and order-aware greedy recovered 205. In the heterogeneous capture and readout cohort, it recovered **158 versus 141** for greedy.
- On the datasheet-anchored I²C cohort at that rate, exact and greedy recovered **272 and 270 of 480**. This is a small difference. The comparison to per-candidate sorting showed a larger latency difference on jointly successful runs.
- Access to the older committed record reduced acquisition work by **6.9%** in the timed partial-history cohort, with 415 of 480 delivered by both policies.

The record includes **87,060 simulated runs** across **9,850 scenarios**. The virtual board observed zero invalid publications. All methods use the same final guard. The timing and peripheral assumptions are documented, including the nominal datasheet anchors and the modeled CPU throughput.

## Contents

| Path | Contents |
|---|---|
| `firmware/` | Bare-metal C scheduler, recovery code, reset entry, and linker script |
| `sim/` | Instruction executor, virtual board, scenario generators, and independent small-case oracle |
| `scripts/` | Build, deterministic replay, paired studies, analysis, and plotting |
| `tests/` | Firmware verification, exhaustive comparisons, power cuts, timing, history, and statistics |
| `reference_build/` | Reproduced MCU ELF, disassembly, linker map, stack estimates, and build manifest |
| `results/` | Raw results, scenario archive, paired tables, figures, traces, and test log |
| `docs/` | Algorithm proof, study protocol, and IEEE ESL paper outline |

Start with [the results report](results/REPORT.md) and [the proof](docs/ALGORITHM.md).

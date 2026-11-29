# Recorded simulator results

The campaign executed the compiled firmware **87,060 times across 9,850 scenarios**. It used 18 policies across the main study, ablations, and targeted cohorts. The board observer detected zero invalid publications. Each policy shares the final validity check.

## The exact scheduler under measured planner time

| Cohort | Optimized exact | Comparison | Difference |
|---|---:|---:|---:|
| Short powered windows, 600 instructions/tick | 208 / 360 | 182 / 360 with per-candidate sorting | +7.2 pp, 95% paired interval +4.7 to +10.0 |
| Short powered windows, 600 instructions/tick | 208 / 360 | 205 / 360 with order-aware greedy | +0.8 pp |
| Heterogeneous capture/readout, 600 instructions/tick | 158 / 360 | 141 / 360 with order-aware greedy | +4.7 pp, interval +2.5 to +7.5 |
| Datasheet-anchored I²C, 600 instructions/tick | 272 / 480 | 270 / 480 with order-aware greedy | +0.4 pp, interval −0.4 to +1.5 |
| Datasheet-anchored I²C, 600 instructions/tick | 272 / 480 | 265 / 480 with per-candidate sorting | +1.5 pp, interval +0.2 to +3.1 |

The exact solver improved on the greedy anchor in the heterogeneous timing cohort. Greedy was competitive in both short powered windows and the I²C cohort. The I²C paired confidence interval against greedy includes zero. Against per-candidate sorting on I²C, exact reduced mean reboot-to-publication latency by **23.83 ticks** on the 265 requests both completed, equivalent to 2.38 ms under the model. See [timed and scaling results](timed_recovery.pdf).

At 12 channels, median planner instructions went from **41,336** with per-candidate sorting to **2,430** with the optimized solver. Both delivered 87 of 120 frames, and their observed acquisition work matched on this scaling cohort. On the 87 valid requests, the respective medians were 35,687 and 1,986 instructions. The mean over all 120 fell from 41,203 to 6,194, so the change is visible on both the median and the mean. On heterogeneous cases at 200 instructions/tick, the launch retry recovered five additional frames over the single-attempt policy (152 vs 147 of 360).

The timed two-slot cohort delivered 415 of 480 frames with either history policy. Access to both slots avoided every sensor read on **42 published frames** by choosing a compatible older sample. Mean acquisition fell from 39.36 to 36.64 ticks per request (**6.9%**), and paired mean publication latency fell by 3.05 ticks among the 415 valid pairs.

## Main comparison and ablations

| Policy | Delivered frames |
|---|---:|
| Capture-aware exact scheduling | 1,627 / 2,880 |
| Reread every channel | 822 / 2,880 |
| Reread channels expired or missing at boot | 1,417 / 2,880 |
| Order-aware greedy | 1,592 / 2,880 |

On the 765 cases where both exact scheduling and reread-all published, acquisition fell from 51.16 to 24.66 ticks, a **51.8%** reduction. The profile with deliberately short windows contributes to the full-set delivery gain. Excluding it, delivery is 1,179 / 2,160 (54.6%) for exact and 822 / 2,160 (38.1%) for full reread. See [valid frames by workload](valid_frames.pdf).

Modeling capture and readout separately improved delivery by 7.4 percentage points in the heterogeneous cohort compared with assigning the completion timestamp in the planner. Cascading expiry, deadline-based order, and retaining completed samples yielded gains of 3.3, 4.8, and 2.5 points in their reported cohorts. The targeted expiry cascade uses 10 acquisition ticks versus 30 for reread-all. The partial-history example publishes a coherent frame immediately after the modeled planner and publication phases. See [the component ablations](ablations.pdf).

## Optional jitter policies

| Wide-jitter policy | Delivered frames | Acquisition ticks per request |
|---|---:|---:|
| Strict upper bounds | 387 / 720 | 5.35 |
| Nominal timing from the outset | 457 / 720 | 10.99 |
| Strict planning with guarded midpoint | 464 / 720 | 11.38 |
| Strict planning with bound search | 478 / 720 | 35.85 |
| Bound search with early checks | 478 / 720 | 24.54 |

The midpoint fallback spends less per request, while searching further delivers 14 additional valid frames. Early checks reduced acquisition by **31.5%** relative to completing the bound-search plan. These figures use the uncharged main cohort. The dedicated overhead sweep varies the time allowed for fallback. See [jitter and fallback](fallback.pdf).

Pruning benefits are concentrated near an expiry threshold. In the boundary cohort it saved 1.53 ticks of acquisition with zero modeled pass cost. At a four-tick pass cost it increased average publication latency by 0.78 ticks. This supports treating pruning as an optional setting.

## Verification and scope

The suite covers 2,350 exhaustive small-problem comparisons of upper-bound planning, 420 exhaustive fallback-search comparisons, additional exhaustive checks of both retained records, and 400 comparisons of the optimized and general exact planners. It also injects cuts before and after every atomic storage word and at exact instruction boundaries during planning. See `test_log.txt`.

The recorded ELF contains **6,388 bytes of text**. The largest SRAM access footprint observed in the campaign was **1,540 bytes** from the top of SRAM. These numbers describe the included binary under the virtual MCU and its instrumented policies. The study uses synthetic input values and powered windows, nominal conversion timings from datasheets, abstract memory transfers, and configurable instruction throughput. Use modeled elapsed time, instruction counts, and sensor work as separate results. The artifact supports claims about software behavior under this model.

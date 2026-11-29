# Positioning for IEEE Embedded Systems Letters

**Working title**  
Minimum-Time, Capture-Aware Recovery of Multisensor Frames After Brownouts

**Core claim**  
For bounded serial capture and readout times, the MCU computes the minimum worst-case acquisition time for a frame satisfying joint age and timestamp-spread bounds. A downward timestamp search can combine both committed history slots for zero-read recovery. A mandatory-read bound and shared sorted lists reduce the remaining optimization to quadratic time and linear scratch space.

**Evaluation claim**  
The timed virtual MCU experiments compare the exact solver with an order-aware greedy repair policy, a per-candidate sorting implementation of the same optimization, and targeted ablations. The proof and the measured cost of finding an exact plan are the paper's strongest results. The I²C comparison to greedy is close and should be reported as such. Guarded fallback is secondary and has a clear coverage/work trade-off.

## Related work to discuss

| Work | Relevant contribution |
|---|---|
| Hester, Storer, and Sorber, Mayfly, SenSys 2017 | Time-aware sensing tasks and expiry annotations across power failures. [Paper](https://www.cs.virginia.edu/~bjc8c/class/cs6501-f18/papers/hester17mayfly.pdf) |
| Kortbeek et al., TICS, ASPLOS 2020 | Timestamp alignment and programmer-specified expiration for intermittent code. [Paper](https://doi.org/10.1145/3373376.3378476) |
| Surbatovich, Jia, and Lucia, Ocelot, PLDI 2021 | Enforces freshness and temporal consistency with atomic regions and relates the behavior to corresponding continuous executions. [Paper](https://doi.org/10.1145/3453483.3454081) |
| Time-selective data fusion in ad hoc sensor networks | Selects temporally compatible readings from multiple input streams. It is relevant to the zero-read compatibility step. [Paper](https://doi.org/10.1177/1550147718811302) |
| Kang et al., Bao, October 2026 preprint | Optimizes region placement and memory allocation for intermittent execution. [Preprint](https://arxiv.org/abs/2610.02624) |
| Lee et al., IEEE ESL 2026 | Coordinates processor and radio progress across failures using checkpoint-safe speculation. [Letter](https://doi.org/10.1109/LES.2026.3726509) |

The defensible contribution is the precise post-reset minimum-time reread problem, its exact solution under the stated timing model, and its firmware evaluation. The cited literature contains closely related notions of data expiry, temporal compatibility, and replay. Cite and compare those mechanisms explicitly.

## Four-page structure

1. Show an expiry cascade or capture-time example and define age, spread, readout, and launch time.
2. Prove the mandatory-read bound, reverse ordering rule, and shared sort. State the scope of optimality when planning consumes time.
3. Use the 12-channel cost and timed comparison to report instruction savings, delivery, and paired latency. Include the greedy comparison and distinguish modeled timings from direct hardware measurements.
4. Fit the archive handling, related work, limitations, acknowledgments, and references into the remaining space.

IEEE ESL limits submitted letters to four pages including references, requires disclosure of AI use in the research or manuscript, and expects a clear comparison with related work. Describe the assistance received with problem formulation, code, verification, and analysis accurately. [IEEE CEDA author instructions](https://ieee-ceda.org/publication/esl/esl-author-instructions)

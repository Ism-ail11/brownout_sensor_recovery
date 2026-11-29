# Minimum-time recovery with separate capture and readout

## Model

The MCU requests one frame of $n$ channels. Channel $i$ has a maximum age $A_i$. Timestamp spread is bounded by $S$. Publication takes a fixed $q$ ticks after acquisition and may have an absolute deadline $D$. The clock advances through outages.

At planning time $t_0$ each channel has up to two committed samples. A fresh read uses a serial interface. The pre-capture phase is bounded by $u_i>0$ and the post-capture phase by $v_i\geq0$. The latter includes readout and four modeled FRAM writes. The upper service time is $p_i=u_i+v_i$. Timing bounds apply componentwise, with the joint upper endpoint included in the uncertainty model.

The objective is minimum total upper acquisition time for a fixed schedule in the current uninterrupted attempt. A reset can interrupt that attempt. A later boot solves the problem using the durable records and its current clock.

## Zero-read recovery with two retained samples

First try the newest committed sample on every channel. If any newest sample is missing or expired by $t_0+q$, older samples cannot repair that channel. Otherwise let $L$ be the largest newest timestamp. For each channel, choose its newest timestamp $s_i$ at or below $L$. If $L-s_i>S$, lower $L$ to at most $s_i+S$.

Every zero-read frame still under consideration has a latest timestamp at or below the current $L$. Its selected value on channel $i$ is no later than $s_i$. Thus its latest timestamp cannot exceed $s_i+S$. A missing or expired choice at or below $L$ rules out all remaining possibilities. On a successful pass, every selected value is the newest available under the remaining upper bound. The resulting frame is componentwise at least as recent as every feasible zero-read frame, so it also has the latest possible expiration horizon. Each of the two versions on a channel can tighten $L$ at most once. The search costs $O(n^2)$ time and $O(n)$ space.

When a reread is required, the final fresh capture is later than all retained samples. A newer retained value then always improves or preserves both age and spread. One representative per channel, the newest, suffices for the reread optimization.

## Upper endpoints certify a fixed order

For a fixed nonempty order, the latest timestamp is the capture of the last channel. It includes all phases of earlier acquisitions and the last channel's pre-capture phase. A saved sample's age and its distance from the latest capture are nondecreasing in those phases.

For a fresh sample, the elapsed time after capture determines age. The elapsed time between its capture and the last capture determines spread. Both are sums of nonnegative phases and are componentwise nondecreasing. The publication deadline is also monotone in those phase durations. Therefore all joint timing bounds hold over the timing box exactly when they hold at its joint upper endpoint.

## Mandatory-read lower bound

For any set $M$ already known to be necessary, define $P_M=\sum_{i\in M}p_i$ and $V_M=\max_{i\in M}v_i$, with an empty maximum of zero. Every plan including $M$ has acquisition end at or after $t_0+P_M$. Its last capture is at or after $t_0+P_M-V_M$. If the last channel belongs to $M$, only one of the required readout phases can occur after that capture. If the last channel lies outside $M$, every required read finishes before that last capture.

Force all missing samples and all cached samples that violate age at $t_0+P_M+q$ or spread relative to $t_0+P_M-V_M$. Recompute the lower bounds as channels are added. Both bounds are monotone, including when a new channel becomes the longest readout. This proves every added channel necessary for every feasible plan. If the resulting set passes the ordering test with its longest-readout channel last, its acquisition time attains the lower bound and the optimizer can finish immediately.

## Exact search when the lower bound is unattainable

Fix the last reread to channel $l$. The end of acquisition is $T=t_0+\sum_{i\in R}p_i$ for selected set $R$. The last capture is $T-v_l$. A saved sample $s_i$ can remain if

$$
T\leq \min(s_i+A_i-q,\ s_i+S+v_l).
$$

Start with the mandatory set and $l$. In increasing deadline order, add each channel whose deadline is strictly earlier than the current $T$. Adding work can force further reads. Every feasible plan with last channel $l$ includes the resulting set. Once the sweep finishes, any saved sample outside the set satisfies both bounds.

For a freshly read channel $i$, let $B_i$ be the total service after its slot. It must satisfy

$$
B_i\leq\min(A_i-q-v_i,\ S+v_l-v_i).
$$

Reverse the read order, keeping $l$ first. The completion deadline for job $i$ is its bound on $B_i$ plus $p_i$, which simplifies to $\min(u_i+A_i-q,\ u_i+S+v_l)$. Sort the remaining jobs by increasing reverse deadline and test their completion times. Earliest due date minimizes maximum lateness on a single machine when jobs share a release time. The last channel's age and the global deadline also require explicit checks. [Earliest-due-date scheduling](https://perso.ens-lyon.fr/loris.marchal/scheduling/01.classical-1-machine-2012.pdf)

If a feasible plan with last channel $l$ exists, delete all reads outside the forced set. The retained replacements satisfy the sweep, remaining fresh samples have shorter tails, and the publication deadline is no later. Thus it suffices to seek an order for the forced set. Taking the cheapest feasible candidate over all last channels proves exactness.

## Reuse sorted deadline lists

Each deadline above is the smaller of an age key and a spread key shifted by the same $v_l$ for every channel. Sort the two age and two spread lists once. The minimum remaining deadline is the smaller active head of the two corresponding lists. Removing a channel retires it from both lists. Shifting a whole list preserves its order, so each cursor makes at most one pass per last-channel candidate.

Including the mandatory bound, the optimized heterogeneous solve uses $O(n^2)$ time and $O(n)$ scratch space. The repeated-sort ablation sorts candidate-specific deadlines and takes $O(n^2\log n)$. The acquisition fast path for equal readout costs uses $O(n\log n)$ once a compatible zero-read frame has been checked.

## Launch time when planning consumes time

For an already feasible nonempty plan of acquisition time $P$ ending in $l$, each kept sample bounds the latest start by $s_i+A_i-q-P$ and $s_i+S-P+v_l$. An application deadline adds $D-q-P$. With an empty read order, saved skew is invariant and only age and the publication deadline constrain start.

If the first optimal plan remains feasible after the measured computation time, it remains optimal. At later launches the feasible set can only shrink while the costs of the same plans remain fixed. The firmware computes this deadline during planning and checks the clock before issuing any sensor command. If the deadline has passed, it permits one retry and projects its launch using the first pass's observed time. It checks the retry's actual launch as well. That forecast is a heuristic for recovering from self-expiration. The exact result applies to a specified launch time, and to initial plans that stay feasible at their actual launch.

## Optional jitter policies and scope

Suffix pruning removes a remaining read after early completion only when the projected suffix meets the timing bounds with the configured additional delay. Guarded fallback tries midpoint phase durations or searches for the most conservative feasible interpolation below the upper endpoint. The bound search with early checks can publish a ready frame or abandon a fixed suffix that is impossible even at the minimum phase durations. Every policy checks actual timestamps before publication. Certified lower-bound optimality concerns upper-bound fixed schedules, while fallback delivery and acquisition cost are evaluated empirically.

The two-slot storage protocol clears the target validity word, writes timestamp and payload, and sets the validity word last. The other slot remains readable. The virtual board models aligned, atomic word writes, a retained clock and memory, a single serial acquisition, and one atomic publication. Its power windows, acquisition phases, and modeled instruction throughput define the simulation results.

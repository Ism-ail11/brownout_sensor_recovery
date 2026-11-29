"""Independent exhaustive oracle for small, uninterrupted timing problems."""
from itertools import permutations, product


def timestamps(case, order, phases, start=None):
    if start is None:
        start = case.windows[0][0] + case.plan_delay
    saved = list(case.initial)
    now = start
    for i in order:
        before, after = phases[i]
        saved[i] = now + before
        now += before + after + case.persistence_ticks
    return saved, now + case.publish_delay, now - start


def valid_frame(case, saved, publish):
    if case.deadline is not None and publish > case.deadline:
        return False
    if any(stamp is None or not 0 <= publish - stamp <= channel.max_age
           for stamp, channel in zip(saved, case.channels)):
        return False
    return max(saved) - min(saved) <= case.spread


def fixed_order_valid(case, order, maximum=True):
    phases = [(c.capture_max, c.readout_max) if maximum else
              (c.capture_min, c.readout_min) for c in case.channels]
    saved, publish, _ = timestamps(case, order, phases)
    return valid_frame(case, saved, publish)


def minimum_plan(case):
    """Enumerate every subset and order using its upper timing bounds."""
    if len(case.channels) > 7:
        raise ValueError("Exhaustive oracle is limited to seven channels")
    phases = [(c.capture_max, c.readout_max) for c in case.channels]
    best = None
    indices = range(len(case.channels))
    for length in range(len(case.channels) + 1):
        for order in permutations(indices, length):
            saved, publish, cost = timestamps(case, order, phases)
            if (best is None or cost < best[0]) and valid_frame(case, saved, publish):
                best = cost, order
        if best is not None and best[0] == 0:
            break
    return best


def endpoint_valid(case, order):
    """Check all independent phase endpoints, without using the upper-only rule."""
    channel_bounds = [
        sorted(set(product((c.capture_min, c.capture_max),
                           (c.readout_min, c.readout_max))))
        for c in case.channels
    ]
    for selected in product(*(channel_bounds[i] for i in order)):
        phases = [bounds[0] for bounds in channel_bounds]
        for i, phase in zip(order, selected):
            phases[i] = phase
        saved, publish, _ = timestamps(case, order, phases)
        if not valid_frame(case, saved, publish):
            return False
    return True

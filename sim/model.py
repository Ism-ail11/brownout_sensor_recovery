"""Input format for a single frame request across one or more powered windows."""
from dataclasses import dataclass
from typing import Optional

MAX_CHANNELS = 12
MAX_TICK = 100_000_000
UNBOUNDED = 0xFFFFFFFF

POLICIES = (
    "exact_static",
    "exact_pruned",
    "refresh_all",
    "boot_expiry",
    "no_cascade",
    "index_order",
    "completion_stamp",
    "nominal_timing",
    "no_persistence",
    "enumerate_all_last",
    "nominal_fallback",
    "search_fallback",
    "search_with_early_checks",
    "resort_per_last",
    "ordered_greedy",
    "exact_latest_only",
    "exact_single_attempt",
    "exact_full_search",
)

FAULT_EVENTS = frozenset({
    "before_sensor", "after_capture", "after_readout",
    "before_write", "after_write", "before_publish",
})


@dataclass(frozen=True)
class Channel:
    capture_min: int
    capture_max: int
    readout_min: int
    readout_max: int
    max_age: int

    def __post_init__(self):
        if not 1 <= self.capture_min <= self.capture_max <= MAX_TICK:
            raise ValueError("Invalid capture-time range")
        if not 0 <= self.readout_min <= self.readout_max <= MAX_TICK:
            raise ValueError("Invalid readout-time range")
        if not 0 <= self.max_age <= MAX_TICK:
            raise ValueError("Invalid age limit")

    @classmethod
    def fixed(cls, capture, readout, age):
        return cls(capture, capture, readout, readout, age)


@dataclass(frozen=True)
class Fault:
    event: str
    occurrence: int = 1

    def __post_init__(self):
        if self.event not in FAULT_EVENTS or self.occurrence < 1:
            raise ValueError("Invalid fault trigger")


@dataclass(frozen=True)
class Scenario:
    name: str
    seed: int
    channels: tuple[Channel, ...]
    initial: tuple[Optional[int], ...]
    windows: tuple[tuple[int, int], ...]
    spread: int
    publish_delay: int = 1
    plan_delay: int = 0
    trim_delay: int = 0
    fallback_delay: int = 0
    fram_word_ticks: int = 0
    deadline: Optional[int] = None
    fault: Optional[Fault] = None
    planner_rate: int = 0
    alternate: tuple[Optional[int], ...] = ()

    def __post_init__(self):
        if not 1 <= len(self.channels) <= MAX_CHANNELS:
            raise ValueError(f"Expected 1 to {MAX_CHANNELS} channels")
        if len(self.initial) != len(self.channels):
            raise ValueError("Expected one initial timestamp per channel")
        if not self.windows:
            raise ValueError("Expected at least one powered window")
        prior_end = -1
        for start, end in self.windows:
            if not 0 <= start < end <= MAX_TICK or start <= prior_end:
                raise ValueError("Powered windows must be ordered and separated")
            prior_end = end
        if self.alternate and len(self.alternate) != len(self.channels):
            raise ValueError("Expected one alternate timestamp per channel")
        for stamp in (*self.initial, *self.alternate):
            if stamp is not None and not 0 <= stamp <= self.windows[0][0]:
                raise ValueError("Initial timestamp is later than the first boot")
        timing = (self.spread, self.publish_delay, self.plan_delay, self.trim_delay,
                  self.fallback_delay, self.fram_word_ticks)
        if any(not 0 <= tick <= MAX_TICK for tick in timing):
            raise ValueError("Invalid timing parameter")
        if self.deadline is not None and not 0 <= self.deadline <= MAX_TICK:
            raise ValueError("Invalid publication deadline")
        if type(self.planner_rate) is not int or not 0 <= self.planner_rate <= MAX_TICK:
            raise ValueError("Invalid planner throughput")
        # Signed deadline arithmetic in firmware must remain inside int32.
        large_terms = sum(c.capture_max + c.readout_max + self.persistence_ticks
                          for c in self.channels)
        if large_terms + sum(timing) + 3 * MAX_TICK >= (1 << 31):
            raise ValueError("Timing limits exceed the firmware arithmetic range")

    @property
    def persistence_ticks(self):
        return 4 * self.fram_word_ticks

    @classmethod
    def from_json(cls, entry):
        data = dict(entry)
        data["channels"] = tuple(Channel(**channel) for channel in data["channels"])
        data["initial"] = tuple(data["initial"])
        data["alternate"] = tuple(data.get("alternate", ()))
        data["windows"] = tuple(tuple(window) for window in data["windows"])
        if data.get("fault") is not None:
            data["fault"] = Fault(**data["fault"])
        return cls(**data)


def sample_value(channel, timestamp):
    """Deterministic virtual input. Timestamp/value mismatches are observable."""
    return ((timestamp * 2654435761) ^ ((channel + 1) * 2246822519)) & 0xFFFFFFFF

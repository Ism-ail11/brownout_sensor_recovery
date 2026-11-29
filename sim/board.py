"""Virtual board, power interruptions, and measurements outside the firmware."""
from collections import Counter
from dataclasses import dataclass, field
import random

from sim.model import POLICIES, UNBOUNDED, sample_value

DEVICE = 0x40000000
FRAM = 0x41000000
MARKER = 0x51A7F00D
CLOCK, CHANNELS, SPREAD, PUBLISH_TICKS, DEADLINE, POLICY, PLAN_TICKS, TRIM_TICKS = range(0, 0x20, 4)
TAKE_SAMPLE, SAMPLE_TIME, SAMPLE_VALUE, WAIT_TICKS, PLAN_BEGIN, PLAN_END = range(0x20, 0x38, 4)
OUTCOME, PRUNED, PLANNED_TICKS, PLANNED_READS, WRITE_PADDING = range(0x38, 0x4C, 4)
PLAN_LEVEL, FALLBACK_TICKS, EARLY_EXIT = 0x4C, 0x50, 0x54
PLANNER_RATE, LAUNCH_RETRY, HISTORY_REUSE = 0x58, 0x5C, 0x60
CHANNEL_BASE, CHANNEL_STRIDE = 0x100, 28
FRAME_BASE, FRAME_STRIDE = 0x300, 8
OUTCOMES = {1: "published", 2: "infeasible", 3: "rejected"}


class PowerLoss(Exception):
    bus_code = 1


@dataclass
class Boot:
    start: int
    cut: int
    status: str = "running"
    instructions: int = 0
    ram_bytes: int = 0
    planner_instructions: int = 0
    planner_ticks: int = 0
    planned_ticks: int | None = None
    planned_reads: int | None = None
    timing_level: int | None = None
    reads: list[int] = field(default_factory=list)


class Board:
    """A single pending frame request with a clock and FRAM that survive reset."""

    def __init__(self, scenario, policy, trace=False):
        self.case = scenario
        self.policy = policy
        self.policy_number = POLICIES.index(policy)
        self.trace = trace
        self.events = []
        self.event_count = Counter()
        self.ticks = Counter()
        self.exposed = [set() for _ in scenario.channels]
        self.read_occurrences = Counter()
        self.boots = []
        self.nvm = [0] * (len(scenario.channels) * 6)
        for slot, history in enumerate((scenario.initial, scenario.alternate)):
            for i, stamp in enumerate(history):
                if stamp is not None:
                    offset = 6 * i + 3 * slot
                    self.nvm[offset:offset + 3] = [MARKER, stamp, sample_value(i, stamp)]
                    self.exposed[i].add(stamp)
        self.sample_attempts = 0
        self.samples_completed = 0
        self.nvm_writes = 0
        self.pruned = 0
        self.early_finish = 0
        self.early_reject = 0
        self.launch_retries = 0
        self.history_reuse = 0
        self.frame = None
        self.violations = []

    def _event(self, name, **details):
        if self.trace:
            self.events.append({"event": name, "tick": self.now,
                                "boot": len(self.boots), **details})
        self.event_count[name] += 1
        fault = self.case.fault
        if fault is not None and name == fault.event and self.event_count[name] == fault.occurrence:
            raise PowerLoss(name)

    def _advance(self, duration, category):
        target = self.now + duration
        if target >= self.boot.cut:
            self.ticks[category] += self.boot.cut - self.now
            self.now = self.boot.cut
            raise PowerLoss(category)
        self.ticks[category] += duration
        self.now = target
        if self.plan_start is not None and category != "planner":
            self._set_planner_interrupt()

    def _set_planner_interrupt(self):
        rate = self.case.planner_rate
        if rate:
            safe_ticks = self.plan_elapsed + self.boot.cut - self.now - 1
            self.cpu.interrupt_at = self.plan_start + safe_ticks * rate + 1

    def _account_planner(self):
        rate = self.case.planner_rate
        if self.plan_start is None or not rate:
            return
        instructions = self.cpu.executed - self.plan_start
        elapsed = (instructions + rate - 1) // rate
        additional = elapsed - self.plan_elapsed
        if additional:
            self.boot.planner_ticks += min(additional, self.boot.cut - self.now)
            self._advance(additional, "planner")
            self.plan_elapsed = elapsed

    def _channel_times(self, i):
        spec = self.case.channels[i]
        self.read_occurrences[i] += 1
        attempt = self.read_occurrences[i]
        # Independent of policy order. Read occurrence k on channel i receives
        # the same draw under every policy in this scenario.
        draw = random.Random((self.case.seed << 16) ^ (i << 8) ^ attempt)
        return (draw.randint(spec.capture_min, spec.capture_max),
                draw.randint(spec.readout_min, spec.readout_max))

    def _sample(self, i):
        self._event("before_sensor", channel=i)
        self.sample_attempts += 1
        self.boot.reads.append(i)
        before_capture, readout = self._channel_times(i)
        self._advance(before_capture, "sensor")
        stamp = self.now
        value = sample_value(i, stamp)
        self._event("after_capture", channel=i, stamp=stamp, value=value)
        self._advance(readout, "sensor")
        self.latch = stamp, value
        self.samples_completed += 1
        self.exposed[i].add(stamp)
        self._event("after_readout", channel=i, stamp=stamp)

    def _read_config(self, offset):
        scenario = self.case
        if CHANNEL_BASE <= offset < CHANNEL_BASE + CHANNEL_STRIDE * len(scenario.channels):
            index, member = divmod(offset - CHANNEL_BASE, CHANNEL_STRIDE)
            channel = scenario.channels[index]
            padding = scenario.persistence_ticks
            return (
                channel.capture_max, channel.readout_max + padding, channel.max_age,
                (channel.capture_min + channel.capture_max) // 2,
                (channel.readout_min + channel.readout_max) // 2 + padding,
                channel.capture_min, channel.readout_min + padding,
            )[member // 4]
        config = {
            CLOCK: self.now, CHANNELS: len(scenario.channels), SPREAD: scenario.spread,
            PUBLISH_TICKS: scenario.publish_delay,
            DEADLINE: UNBOUNDED if scenario.deadline is None else scenario.deadline,
            POLICY: self.policy_number, PLAN_TICKS: scenario.plan_delay,
            TRIM_TICKS: scenario.trim_delay, FALLBACK_TICKS: scenario.fallback_delay,
            PLANNER_RATE: scenario.planner_rate,
        }
        if offset in {SAMPLE_TIME, SAMPLE_VALUE}:
            if self.latch is None:
                raise ValueError("Firmware read an empty sensor latch")
            return self.latch[(offset - SAMPLE_TIME) // 4]
        if offset in config:
            return config[offset]
        raise ValueError(f"Invalid device read at offset {offset:#x}")

    def read(self, address, width):
        self._account_planner()
        if width != 4 or address % 4:
            raise ValueError(f"Board expects aligned 32-bit reads, got {address:#x}/{width}")
        if FRAM <= address < FRAM + 4 * len(self.nvm):
            return self.nvm[(address - FRAM) // 4]
        return self._read_config(address - DEVICE)

    def _publish(self):
        self._event("before_publish")
        count = len(self.case.channels)
        stamps = [self.staging.get(2 * i) for i in range(count)]
        payload = [self.staging.get(2 * i + 1) for i in range(count)]
        self.frame = {"tick": self.now, "stamps": stamps, "values": payload}
        if any(stamp is None for stamp in stamps):
            self.violations.append("incomplete")
            return
        for i, (stamp, value) in enumerate(zip(stamps, payload)):
            if stamp > self.now or self.now - stamp > self.case.channels[i].max_age:
                self.violations.append(f"age:{i}")
            if sample_value(i, stamp) != value:
                self.violations.append(f"timestamp-value:{i}")
            if stamp not in self.exposed[i]:
                self.violations.append(f"unobserved-sample:{i}")
        if max(stamps) - min(stamps) > self.case.spread:
            self.violations.append("spread")
        if self.case.deadline is not None and self.now > self.case.deadline:
            self.violations.append("deadline")
        self._event("published", stamps=stamps)

    def write(self, address, width, value):
        self._account_planner()
        if width != 4 or address % 4:
            raise ValueError(f"Board expects aligned 32-bit writes, got {address:#x}/{width}")
        if FRAM <= address < FRAM + 4 * len(self.nvm):
            word = (address - FRAM) // 4
            self._event("before_write", word=word, value=value)
            self._advance(self.case.fram_word_ticks, "persistence")
            self.nvm[word] = value
            self.nvm_writes += 1
            self._event("after_write", word=word, value=value)
            return

        offset = address - DEVICE
        if offset == TAKE_SAMPLE:
            self._sample(value)
        elif offset == WAIT_TICKS:
            self._advance(value, "wait")
        elif offset == WRITE_PADDING:
            self._advance(self.case.persistence_ticks, "persistence")
        elif offset == PLAN_BEGIN:
            self.plan_start = self.cpu.executed
            self.plan_elapsed = 0
            self._set_planner_interrupt()
            self._event("planner_begin")
        elif offset == PLAN_END:
            instructions = self.cpu.executed - self.plan_start
            self.boot.planner_instructions += instructions
            self.plan_start = None
            self.cpu.interrupt_at = 0
            self._event("planner_end", instructions=instructions, planner_ticks=self.plan_elapsed)
        elif offset == OUTCOME:
            if value == 1:
                self._publish()
            self.boot.status = OUTCOMES[value]
        elif offset == PRUNED:
            self.pruned += value
        elif offset == PLANNED_TICKS:
            self.boot.planned_ticks = value
        elif offset == PLANNED_READS:
            self.boot.planned_reads = value
        elif offset == PLAN_LEVEL:
            self.boot.timing_level = value
        elif offset == EARLY_EXIT:
            if value == 1:
                self.early_finish += 1
            elif value == 2:
                self.early_reject += 1
            else:
                raise ValueError("Invalid early-exit register value")
        elif offset == LAUNCH_RETRY:
            self.launch_retries += value
            self._event("launch_retry")
        elif offset == HISTORY_REUSE:
            self.history_reuse += value
        elif FRAME_BASE <= offset < FRAME_BASE + FRAME_STRIDE * len(self.case.channels):
            self.staging[(offset - FRAME_BASE) // 4] = value
        else:
            raise ValueError(f"Invalid device write at offset {offset:#x}")

    def run(self, mcu):
        for start, cut in self.case.windows:
            self.now = start
            self.boot = Boot(start, cut)
            self.boots.append(self.boot)
            self.latch = None
            self.staging = {}
            self.plan_start = None
            self._event("boot")
            exit_code, instructions, ram_bytes = mcu.boot(self)
            self.boot.instructions = int(instructions)
            self.boot.ram_bytes = ram_bytes
            if self.plan_start is not None:
                self.boot.planner_instructions += self.cpu.executed - self.plan_start
                try:
                    self._account_planner()
                except PowerLoss:
                    # The CPU was interrupted at the planner instruction limit.
                    pass
            if exit_code == 1:
                self.boot.status = "power_loss"
                self._event("power_loss")
            elif self.boot.status == "running":
                raise RuntimeError("MCU halted without an outcome")
            if self.frame is not None:
                break
        return self

    def metrics(self):
        start = self.case.windows[0][0]
        return {
            "outcome": self.boots[-1].status,
            "published": int(self.frame is not None),
            "valid": int(self.frame is not None and not self.violations),
            "violations": len(self.violations),
            "latency_ticks": self.frame["tick"] - start if self.frame else None,
            "resume_latency_ticks": self.frame["tick"] - self.boots[-1].start if self.frame else None,
            "sensor_ticks": self.ticks["sensor"],
            "persistence_ticks": self.ticks["persistence"],
            "acquisition_ticks": self.ticks["sensor"] + self.ticks["persistence"],
            "wait_ticks": self.ticks["wait"],
            "sample_attempts": self.sample_attempts,
            "samples_completed": self.samples_completed,
            "nvm_writes": self.nvm_writes,
            "boots": len(self.boots),
            "power_losses": sum(boot.status == "power_loss" for boot in self.boots),
            "instructions": sum(boot.instructions for boot in self.boots),
            "planner_instructions": sum(boot.planner_instructions for boot in self.boots),
            "planner_ticks": self.ticks["planner"],
            "ram_bytes": max(boot.ram_bytes for boot in self.boots),
            "pruned_reads": self.pruned,
            "initial_plan_ticks": self.boots[0].planned_ticks,
            "initial_plan_reads": self.boots[0].planned_reads,
            "fallback_plans": sum(boot.timing_level is not None and boot.timing_level < 8
                                  for boot in self.boots),
            "initial_timing_level": self.boots[0].timing_level,
            "early_finishes": self.early_finish,
            "early_rejections": self.early_reject,
            "launch_retries": self.launch_retries,
            "history_reused": self.history_reuse,
        }

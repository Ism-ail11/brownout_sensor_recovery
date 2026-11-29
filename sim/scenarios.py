"""Named examples and seeded workloads for the reproduction scripts."""
from dataclasses import dataclass, replace
from itertools import product
import random

from sim.model import Channel, Fault, Scenario

OUTAGES = (2, 8, 16, 32, 64, 112)
PROFILES = ("equal_readout", "capture_offsets", "short_windows", "wide_jitter")
TIMED_RATES = (0, 200, 600, 1800)
TIMED_PROFILES = ("capture_offsets", "short_windows")
TIMED_OUTAGES = (8, 32, 64)
HISTORY_RATES = (0, 600)
HISTORY_OUTAGES = (8, 32, 64, 112)
I2C_RATES = (600, 2400)
I2C_OUTAGES = (10, 50, 160, 320)
CHANNEL_COUNTS = (3, 6, 9, 12)


def named_cases():
    fixed = Channel.fixed
    return {
        "cascade": Scenario(
            "cascade", 1, (fixed(8, 0, 15), fixed(2, 0, 40), fixed(20, 0, 50)),
            (80, 85, 95), ((100, 1000),), spread=20,
        ),
        "capture_offsets": Scenario(
            "capture_offsets", 1, (fixed(1, 9, 14), fixed(2, 0, 20)),
            (None, None), ((100, 1000),), spread=4,
        ),
        "tight_ages": Scenario(
            "tight_ages", 1, (fixed(2, 0, 2), fixed(6, 0, 20)),
            (None, None), ((100, 1000),), spread=20,
        ),
        "prunable_suffix": Scenario(
            "prunable_suffix", 3, (Channel(2, 8, 0, 0, 30), fixed(1, 0, 10)),
            (None, 95), ((100, 1000),), spread=20,
        ),
        "partial_progress": Scenario(
            "partial_progress", 1, (fixed(4, 0, 60),) * 3, (None,) * 3,
            ((100, 106), (108, 114), (116, 122), (124, 130)), spread=24,
        ),
        "interrupted_write": Scenario(
            "interrupted_write", 1, (fixed(1, 0, 6),), (0,),
            ((10, 12), (14, 100)), spread=0, fault=Fault("after_write", 3),
        ),
        "fallback_search": Scenario(
            "fallback_search", 7, (Channel(1, 9, 0, 1, 30), Channel(1, 10, 0, 1, 30)),
            (None, None), ((100, 1000),), spread=3,
        ),
        "compatible_history": Scenario(
            "compatible_history", 0, (fixed(4, 0, 60),) * 3,
            (80, 81, 82), ((100, 190),), spread=3, planner_rate=600,
            alternate=(None, 100, None),
        ),
        "order_aware_greedy": Scenario(
            "order_aware_greedy", 0, (fixed(3, 8, 30), fixed(2, 0, 3)),
            (None, None), ((100, 200),), spread=20, planner_rate=600,
        ),
        "plan_ages_during_compute": Scenario(
            "plan_ages_during_compute", 0, (fixed(2, 0, 3),),
            (98,), ((100, 190),), spread=0, planner_rate=600,
        ),
    }


@dataclass(frozen=True)
class Trial:
    study: str
    profile: str
    outage: int
    replicate: int
    scenario: Scenario


def campaign_case(profile, outage, index, root_seed):
    """Pair a replicate's sensor history and jitter across outage lengths."""
    profile_index = PROFILES.index(profile)
    seed = root_seed + profile_index * 1_000_003 + index * 997
    rng = random.Random(seed)
    n = rng.choice((3, 4, 5, 6, 8))
    origin = 200
    initial = tuple(
        None if rng.random() < 0.09 else origin - rng.randint(1, 24)
        for _ in range(n)
    )
    channels = []
    common_readout = rng.randint(1, 5)
    word_ticks = 1 if rng.random() < 0.18 else 0
    padding = 4 * word_ticks
    for i in range(n):
        if profile == "equal_readout":
            capture = rng.randint(2, 20)
            channel = Channel.fixed(capture, common_readout, rng.randint(26, 110))
        elif profile == "capture_offsets":
            capture = rng.randint(1, 12)
            readout = rng.randint(0, 4) if i % 2 else rng.randint(9, 25)
            channel = Channel.fixed(capture, readout, rng.randint(25, 115))
        elif profile == "short_windows":
            capture, readout = rng.randint(2, 14), rng.randint(0, 9)
            channel = Channel.fixed(capture, readout, rng.randint(55, 150))
        else:
            capture, readout = rng.randint(4, 23), rng.randint(1, 14)
            channel = Channel(rng.randint(1, 4), capture, 0, readout,
                              rng.randint(45, 135))
        channels.append(channel)

    boot = origin + outage
    total_upper = sum(c.capture_max + c.readout_max + padding for c in channels)
    longest = max(c.capture_max + c.readout_max + padding for c in channels)
    span = rng.randint(16, 81)
    publish = rng.randint(1, 5)
    if profile == "short_windows":
        width = max(longest + 2, int(total_upper * rng.uniform(0.36, 0.68)))
        windows = tuple((boot + i * (width + outage), boot + i * (width + outage) + width)
                        for i in range(4))
        span += 12
    else:
        windows = ((boot, boot + total_upper + 120),)
    return Scenario(
        name=f"{profile}-d{outage}-r{index}", seed=seed, channels=tuple(channels),
        initial=initial, windows=windows, spread=span, publish_delay=publish,
        plan_delay=1, fram_word_ticks=word_ticks,
    )


def trials(replicates, root_seed, trim_replicates):
    for profile, outage, index in product(PROFILES, OUTAGES, range(replicates)):
        yield Trial("main", profile, outage, index,
                    campaign_case(profile, outage, index, root_seed))
    for profile, rate, outage, index in product(
        TIMED_PROFILES, TIMED_RATES, TIMED_OUTAGES, range(replicates)
    ):
        base = campaign_case(profile, outage, index, root_seed + 63_916_399)
        case = replace(base, name=f"timed-{profile}-i{rate}-d{outage}-r{index}",
                       planner_rate=rate)
        yield Trial("timed", profile, outage, index, case)
    for rate, outage, index in product(HISTORY_RATES, HISTORY_OUTAGES, range(replicates)):
        case = history_case(outage, index, root_seed + 77_839_349, rate)
        yield Trial("history", "retained_history", outage, index, case)
    for rate, outage, index in product(I2C_RATES, I2C_OUTAGES, range(replicates)):
        case = i2c_case(outage, index, root_seed + 91_013_021, rate)
        yield Trial("sensor_timing", "mixed_i2c", outage, index, case)
    for count, index in product(CHANNEL_COUNTS, range(replicates)):
        case = scaling_case(count, index, root_seed + 122_825_251)
        yield Trial("scaling", "channel_scaling", 0, index, case)
    for delay, index in product((0, 1, 2, 4, 8), range(trim_replicates)):
        base = campaign_case("wide_jitter", 16, index, root_seed + 20_000_003)
        scenario = replace(base, name=f"trim_cost-d{delay}-r{index}", trim_delay=delay)
        yield Trial("trim_cost", "wide_jitter", 16, index, scenario)
        boundary = pruning_margin_case(index, root_seed + 39_700_553)
        yield Trial("trim_boundary", "wide_jitter", 16, index,
                    replace(boundary, name=f"trim_boundary-d{delay}-r{index}",
                            trim_delay=delay))
    for delay, index in product((0, 1, 4, 8), range(trim_replicates)):
        base = campaign_case("wide_jitter", 32, index, root_seed + 53_000_071)
        yield Trial("fallback_cost", "wide_jitter", 32, index,
                    replace(base, name=f"fallback_cost-d{delay}-r{index}",
                            fallback_delay=delay))
    for name, scenario in named_cases().items():
        yield Trial("targeted", name, scenario.windows[0][0], 0, scenario)


def pruning_margin_case(index, seed):
    """A separate stress cohort with one missing and several nearly old samples."""
    seed += index * 997
    rng = random.Random(seed)
    count = rng.randint(3, 5)
    boot = 100
    first = Channel(rng.randint(1, 5), rng.randint(17, 30), 0, 0, 110)
    cached = tuple(boot - rng.randint(4, 20) for _ in range(count - 1))
    others = tuple(
        Channel.fixed(rng.randint(1, 7), 0, boot - stamp + rng.randint(6, 18))
        for stamp in cached
    )
    return Scenario("trim-boundary", seed, (first, *others), (None, *cached),
                    ((boot, boot + 500),), spread=85, plan_delay=1)


def capture_sequence(channels, start, order, persistence=0):
    stamps = {}
    for i in order:
        channel = channels[i]
        stamps[i] = start + channel.capture_max
        start = stamps[i] + channel.readout_max + persistence
    return stamps, start


def history_case(outage, index, root_seed, planner_rate):
    """A complete stored frame followed by a partially committed sampling pass."""
    seed = root_seed + 997 * index
    rng = random.Random(seed)
    n = rng.randint(3, 8)
    phases = [(rng.randint(1, 10), rng.randint(0, 8)) for _ in range(n)]
    channels = tuple(Channel.fixed(a, b, rng.randint(55, 215)) for a, b in phases)
    prior, end = capture_sequence(channels, 600, rng.sample(range(n), n))
    prefix = rng.sample(range(n), rng.randrange(n))
    new, off = capture_sequence(channels, end + rng.randint(2, 28), prefix)
    spread = max(0, max(prior.values()) - min(prior.values()) + rng.randint(-12, 24))
    boot = off + outage
    return Scenario(
        f"history-i{planner_rate}-d{outage}-r{index}", seed, channels,
        tuple(prior[i] for i in range(n)), ((boot, boot + 500),), spread,
        publish_delay=2, planner_rate=planner_rate,
        alternate=tuple(new.get(i) for i in range(n)),
    )


# Nominal conversion anchors in microseconds. The launch model adds a
# trigger transaction and explicitly assumed timing variation.
I2C_CONVERSION_US = (1163, 4000, 140, 588, 1100, 15500)


def i2c_case(outage, index, root_seed, planner_rate):
    """Timing profiles anchored to ADS1115, INA226, and TMP117 specifications."""
    seed = root_seed + 997 * index
    rng = random.Random(seed)
    bus_khz = rng.choice((100, 400))
    trigger = (36 * 10 + bus_khz - 1) // bus_khz
    word_ticks = rng.choice((0, 1))
    channels = []
    ids = sorted(rng.sample(range(len(I2C_CONVERSION_US)), rng.choice((4, 5, 6))))
    for i in ids:
        nominal = I2C_CONVERSION_US[i]
        pre_min = (nominal * 9 + 999) // 1000 + trigger
        pre_max = (nominal * 11 + 999) // 1000 + trigger
        registers = 1 if i in (0, 1, 5) else 2
        post = (45 * registers * 10 + bus_khz - 1) // bus_khz
        max_age = rng.randint(170, 570) if i == 5 else rng.randint(70, 440)
        channels.append(Channel(pre_min, pre_max, post, post + 2, max_age))
    channels = tuple(channels)
    n = len(channels)
    stored, end = capture_sequence(channels, 1600, rng.sample(range(n), n), 4 * word_ticks)
    initial = tuple(None if rng.random() < .06 else stored[i] for i in range(n))
    boot = end + outage
    total = sum(c.capture_max + c.readout_max + 4 * word_ticks for c in channels)
    if index % 3 == 0:
        width = max(max(c.capture_max + c.readout_max + 4 * word_ticks
                        for c in channels) + 8, (total * rng.randint(55, 95)) // 100)
        windows = tuple((boot + k * (width + outage),
                         boot + k * (width + outage) + width) for k in range(3))
    else:
        windows = ((boot, boot + total + 90),)
    return Scenario(f"i2c-i{planner_rate}-d{outage}-r{index}", seed, channels, initial,
                    windows, spread=rng.randint(55, 245), publish_delay=2,
                    planner_rate=planner_rate, fram_word_ticks=word_ticks)


def scaling_case(count, index, root_seed):
    seed = root_seed + 997 * index + 45_653 * count
    rng = random.Random(seed)
    boot = 1000
    channels = tuple(Channel.fixed(rng.randint(1, 22), rng.randint(0, 20),
                                   rng.randint(15 + 6 * count, 35 + 25 * count))
                     for _ in range(count))
    initial = tuple(None if rng.random() < .17 else boot - rng.randint(3, 145)
                    for _ in range(count))
    return Scenario(f"scaling-n{count}-r{index}", seed, channels, initial,
                    ((boot, boot + 700),), spread=rng.randint(20 + 10 * count, 35 + 24 * count))

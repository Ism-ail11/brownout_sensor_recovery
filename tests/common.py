from functools import lru_cache
import os
from pathlib import Path
import random

from scripts.build import DEFAULT_BUILD
from sim.isa import MCU
from sim.model import Channel, Scenario


@lru_cache
def get_mcu():
    build = Path(os.environ.get("BROWNOUT_BUILD", DEFAULT_BUILD))
    return MCU(build)


def generated_case(rng: random.Random, i, common=False, jitter=False):
    n = rng.randint(1, 6)
    boot = 1000
    pad = rng.choice((0, 0, 0, 1, 2))
    common_post = rng.randint(0, 16)
    channels = []
    for _ in range(n):
        capture = rng.randint(1, 26)
        readout = common_post if common else rng.randint(0, 25)
        age = rng.randint(0, 145)
        channels.append(Channel(
            rng.randint(1, capture) if jitter else capture, capture,
            rng.randint(0, readout) if jitter else readout, readout, age,
        ))
    initial = tuple(
        None if rng.random() < 0.16 else boot - rng.randint(0, 108)
        for _ in range(n)
    )
    deadline = boot + rng.randint(2, 150) if i % 4 == 0 else None
    return Scenario(
        f"random-{i}", i, tuple(channels), initial, ((boot, boot + 2000),),
        spread=rng.randint(0, 100), publish_delay=rng.randint(0, 9),
        plan_delay=rng.randint(0, 4), fram_word_ticks=pad, deadline=deadline,
    )

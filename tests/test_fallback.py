from dataclasses import replace
import random
import unittest

from sim.board import Board
from sim.model import Channel
from sim.oracle import minimum_plan
from sim.scenarios import named_cases
from tests.common import generated_case, get_mcu


def at_level(case, level):
    channels = tuple(Channel.fixed(
        channel.capture_min + (channel.capture_max - channel.capture_min) * level // 8,
        channel.readout_min + (channel.readout_max - channel.readout_min) * level // 8,
        channel.max_age,
    ) for channel in case.channels)
    return replace(case, channels=channels, plan_delay=case.plan_delay + case.fallback_delay)


class FallbackTests(unittest.TestCase):
    def run_case(self, case, policy):
        return Board(case, policy, trace=True).run(get_mcu())

    def test_search_can_find_a_valid_frame_below_the_midpoint(self):
        case = named_cases()["fallback_search"]
        strict = self.run_case(case, "exact_static")
        nominal = self.run_case(case, "nominal_fallback")
        search = self.run_case(case, "search_fallback")
        self.assertEqual(strict.boot.status, "infeasible")
        self.assertEqual(nominal.boot.status, "infeasible")
        self.assertEqual(search.boot.timing_level, 2)
        self.assertEqual(search.boot.planned_ticks, 6)
        self.assertEqual(search.metrics()["valid"], 1)

    def test_publication_guard_checks_real_timestamps_after_optimistic_plan(self):
        case = replace(named_cases()["fallback_search"], seed=0)
        for policy in ("search_fallback", "search_with_early_checks"):
            with self.subTest(policy=policy):
                result = self.run_case(case, policy)
                self.assertEqual(result.boot.timing_level, 2)
                self.assertEqual(result.boot.status, "rejected")
                self.assertIsNone(result.frame)

    def test_search_uses_exact_worst_case_plan_when_available(self):
        case = named_cases()["cascade"]
        strict = self.run_case(case, "exact_static")
        for policy in ("nominal_fallback", "search_fallback", "search_with_early_checks"):
            with self.subTest(policy=policy):
                fallback = self.run_case(replace(case, fallback_delay=50), policy)
                self.assertEqual(fallback.boot.timing_level, 8)
                self.assertEqual(strict.boot.reads, fallback.boot.reads)
                self.assertEqual(strict.frame, fallback.frame)

    def test_fallback_setup_respects_power_cut(self):
        case = replace(named_cases()["fallback_search"], windows=((100, 102),),
                       fallback_delay=3)
        result = self.run_case(case, "search_fallback")
        self.assertEqual(result.boot.status, "power_loss")
        self.assertEqual(result.sample_attempts, 0)

    def test_bound_search_matches_exhaustive_level_and_order(self):
        rng = random.Random(14_008)
        for i in range(420):
            case = generated_case(rng, i, jitter=True)
            case = replace(case, fallback_delay=rng.randint(0, 4))
            strict = minimum_plan(case)
            execution = self.run_case(case, "search_fallback")
            with self.subTest(case=i):
                self.assertFalse(execution.violations)
                if strict is not None:
                    self.assertEqual(execution.boot.timing_level, 8)
                    self.assertEqual(execution.boot.planned_ticks, strict[0])
                    self.assertEqual(execution.metrics()["valid"], 1)
                    continue
                best = next(
                    ((level, plan[0]) for level in range(7, -1, -1)
                     if (plan := minimum_plan(at_level(case, level))) is not None), None
                )
                actual = (execution.boot.timing_level, execution.boot.planned_ticks)
                self.assertEqual(actual, best if best is not None else (None, None))

    def test_early_checks_preserve_every_success_in_uninterrupted_attempts(self):
        rng = random.Random(27_593)
        for i in range(400):
            case = generated_case(rng, i, jitter=True)
            baseline = Board(case, "search_fallback").run(get_mcu())
            early = Board(case, "search_with_early_checks").run(get_mcu())
            with self.subTest(case=i):
                self.assertGreaterEqual(early.metrics()["valid"], baseline.metrics()["valid"])
                self.assertLessEqual(early.metrics()["acquisition_ticks"],
                                     baseline.metrics()["acquisition_ticks"])
                self.assertEqual(early.boot.reads, baseline.boot.reads[:len(early.boot.reads)])
                self.assertFalse(early.violations)

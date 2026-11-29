from dataclasses import replace
from itertools import product
import random
import unittest

from sim.board import Board
from sim.model import Channel, Scenario
from sim.oracle import endpoint_valid, fixed_order_valid, minimum_plan
from sim.scenarios import named_cases
from tests.common import generated_case, get_mcu


class PlannerTests(unittest.TestCase):
    def run_case(self, case, policy="exact_static"):
        return Board(case, policy).run(get_mcu())

    def check_mcu_against_oracle(self, case):
        expected = minimum_plan(case)
        run = self.run_case(case)
        if expected is None:
            self.assertEqual(run.boot.status, "infeasible")
            self.assertEqual(run.sample_attempts, 0)
        else:
            self.assertEqual(run.boot.planned_ticks, expected[0])
            self.assertEqual(run.metrics()["acquisition_ticks"], expected[0])
            self.assertEqual(run.metrics()["valid"], 1)
            self.assertTrue(fixed_order_valid(case, run.boot.reads))

    def test_heterogeneous_upper_bounds_against_every_order(self):
        rng = random.Random(12_489)
        for i in range(1000):
            with self.subTest(case=i):
                self.check_mcu_against_oracle(generated_case(rng, i))

    def test_homogeneous_fast_path_against_every_order(self):
        rng = random.Random(520_197)
        for i in range(800):
            with self.subTest(case=i):
                self.check_mcu_against_oracle(generated_case(rng, i, common=True))

    def test_exact_fast_path_and_general_search_agree_on_cost(self):
        rng = random.Random(19)
        for i in range(250):
            case = generated_case(rng, i, common=True)
            with self.subTest(case=i):
                fast = self.run_case(case)
                general = self.run_case(case, "enumerate_all_last")
                self.assertEqual(fast.boot.status, general.boot.status)
                self.assertEqual(fast.boot.planned_ticks, general.boot.planned_ticks)

    def test_upper_endpoint_prediction_matches_all_independent_phase_endpoints(self):
        rng = random.Random(72)
        for i in range(550):
            case = generated_case(rng, i, common=i % 2 == 0, jitter=True)
            order = rng.sample(range(len(case.channels)), rng.randint(0, len(case.channels)))
            run = self.run_case(case, "exact_pruned")
            with self.subTest(case=i):
                self.assertEqual(fixed_order_valid(case, order), endpoint_valid(case, order))
                expected = minimum_plan(case)
                self.assertEqual(run.boot.planned_ticks, expected[0] if expected else None)
                self.assertFalse(run.violations)
                if expected is not None:
                    self.assertTrue(run.metrics()["valid"])

    def test_exact_timing_boundaries(self):
        for maximum_age, spread, deadline in product((8, 9, 10), (2, 3, 4), (104, 105, 106)):
            with self.subTest(age=maximum_age, spread=spread, deadline=deadline):
                case = Scenario(
                    "boundaries", 1,
                    (Channel.fixed(1, 0, maximum_age), Channel.fixed(4, 0, 9)),
                    (96, 99), ((100, 1000),), spread=spread,
                    publish_delay=2, deadline=deadline,
                )
                self.check_mcu_against_oracle(case)

    def test_retained_frame_policies(self):
        case = Scenario("reuse", 4, (Channel.fixed(3, 0, 12),) * 3,
                        (96, 95, 96), ((100, 1000),), spread=2)
        self.assertEqual(self.run_case(case).sample_attempts, 0)
        self.assertEqual(self.run_case(case, "refresh_all").sample_attempts, 3)

    def test_equal_readout_with_skew_failure_and_no_age_failure(self):
        case = Scenario("spread-seed", 1, (Channel.fixed(1, 10, 50),) * 2,
                        (90, 97), ((100, 1000),), spread=5)
        result = self.run_case(case)
        self.assertEqual(result.boot.reads, [0])
        self.assertEqual(result.frame["stamps"], [101, 97])

    def test_capture_offsets_change_the_best_order(self):
        case = named_cases()["capture_offsets"]
        result = self.run_case(case)
        completion = self.run_case(case, "completion_stamp")
        self.assertEqual(result.boot.reads, [1, 0])
        self.assertEqual(completion.boot.reads, [0, 1])
        self.assertEqual(completion.boot.status, "rejected")

    def test_timestamp_cascade_needs_two_reads(self):
        case = named_cases()["cascade"]
        full = self.run_case(case)
        self.assertEqual(full.boot.reads, [0, 1])
        self.assertEqual(full.metrics()["acquisition_ticks"], 10)
        self.assertEqual(self.run_case(case, "refresh_all").metrics()["acquisition_ticks"], 30)
        self.assertEqual(self.run_case(case, "boot_expiry").boot.status, "rejected")
        self.assertEqual(self.run_case(case, "no_cascade").boot.status, "infeasible")

    def test_earliest_deadline_in_reverse_with_heterogeneous_age(self):
        case = named_cases()["tight_ages"]
        self.assertEqual(self.run_case(case).boot.reads, [1, 0])
        self.assertEqual(self.run_case(case, "index_order").boot.status, "infeasible")

    def test_pruning_can_remove_a_remaining_read(self):
        case = named_cases()["prunable_suffix"]
        static = self.run_case(case)
        trimmed = self.run_case(case, "exact_pruned")
        self.assertEqual(static.boot.reads, [0, 1])
        self.assertEqual(trimmed.boot.reads, [0])
        self.assertEqual(trimmed.pruned, 1)
        self.assertFalse(trimmed.violations)

    def test_pruning_checks_margin_for_its_own_delay(self):
        case = replace(named_cases()["prunable_suffix"], trim_delay=100)
        static = self.run_case(case)
        trimmed = self.run_case(case, "exact_pruned")
        self.assertEqual(trimmed.frame, static.frame)
        self.assertEqual(trimmed.pruned, 0)
        self.assertEqual(trimmed.metrics()["wait_ticks"], static.metrics()["wait_ticks"])

    def test_maximum_supported_channel_count(self):
        case = Scenario(
            "maximum-count", 34, tuple(Channel.fixed(1 + i, i % 3, 999) for i in range(12)),
            (None,) * 12, ((1000, 3000),), spread=999,
        )
        result = self.run_case(case)
        self.assertEqual(sorted(result.boot.reads), list(range(12)))
        self.assertEqual(result.metrics()["valid"], 1)
        self.assertLess(result.metrics()["ram_bytes"], 8192)

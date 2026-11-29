from dataclasses import replace
from itertools import product
import random
import unittest

from sim.board import Board
from sim.model import Channel, Scenario
from sim.oracle import minimum_plan, valid_frame
from sim.scenarios import named_cases
from tests.common import generated_case, get_mcu


class TimedAndHistoryTests(unittest.TestCase):
    def run_case(self, case, policy="exact_static"):
        return Board(case, policy, trace=True).run(get_mcu())

    def test_planning_instructions_advance_the_publication_clock(self):
        case = Scenario(
            "timing-check", 0, (Channel.fixed(2, 0, 100),) * 3,
            (98, 98, 98), ((100, 190),), spread=0, publish_delay=3,
            plan_delay=2, planner_rate=30,
        )
        result = self.run_case(case)
        boot = result.boot
        ticks = (boot.planner_instructions + case.planner_rate - 1) // case.planner_rate
        self.assertGreater(ticks, 0)
        self.assertEqual(boot.planner_ticks, ticks)
        self.assertEqual(result.frame["tick"], 100 + 2 + ticks + 3)
        self.assertEqual(result.sample_attempts, 0)

    def test_cut_interrupts_at_first_instruction_charged_to_boundary_tick(self):
        for length in (1, 2, 3):
            case = replace(named_cases()["order_aware_greedy"], planner_rate=60,
                           windows=((100, 100 + length), (200, 300)))
            result = self.run_case(case)
            with self.subTest(length=length):
                self.assertEqual(result.boots[0].status, "power_loss")
                self.assertEqual(result.boots[0].planner_ticks, length)
                self.assertEqual(result.boots[0].planner_instructions, (length - 1) * 60 + 1)
                self.assertEqual(result.boots[0].reads, [])
                self.assertEqual(result.metrics()["valid"], 1)

    def test_launch_retry_replaces_plan_that_expired_during_compute(self):
        case = named_cases()["plan_ages_during_compute"]
        retried = self.run_case(case)
        single = self.run_case(case, "exact_single_attempt")
        self.assertEqual(retried.metrics()["launch_retries"], 1)
        self.assertEqual(retried.metrics()["valid"], 1)
        self.assertEqual(retried.boot.reads, [0])
        self.assertEqual(single.boot.status, "rejected")
        self.assertEqual(single.boot.reads, [])

    def test_exact_order_outperforms_greedy_anchor_in_tight_age_case(self):
        case = named_cases()["order_aware_greedy"]
        self.assertEqual(self.run_case(case, "ordered_greedy").boot.status, "infeasible")
        result = self.run_case(case)
        self.assertEqual(result.boot.reads, [0, 1])
        self.assertEqual(result.metrics()["valid"], 1)

    def test_carry_both_committed_slots_through_timed_recovery(self):
        case = named_cases()["compatible_history"]
        result = self.run_case(case)
        self.assertEqual(result.frame["stamps"], [80, 81, 82])
        self.assertEqual(result.metrics()["history_reused"], 1)
        self.assertEqual(result.sample_attempts, 0)
        self.assertEqual(result.nvm_writes, 0)
        self.assertFalse(result.violations)
        latest = self.run_case(case, "exact_latest_only")
        self.assertEqual(latest.boot.status, "infeasible")

    def test_covers_mixed_slot_zero_read_optimization_by_exhaustive_search(self):
        rng = random.Random(918_856)
        for i in range(400):
            case = generated_case(rng, i)
            other = tuple(None if rng.random() < .30 else 1000 - rng.randint(0, 130)
                          for _ in case.initial)
            case = replace(case, alternate=other)
            options = [tuple({first, second} - {None}) or (None,)
                       for first, second in zip(case.initial, other)]
            expectation = None
            publication = case.windows[0][0] + case.plan_delay + case.publish_delay
            compatible = [stamps for stamps in product(*options)
                          if valid_frame(case, stamps, publication)]
            for history in product(*options):
                result = minimum_plan(replace(case, initial=history, alternate=()))
                if result and (expectation is None or result[0] < expectation):
                    expectation = result[0]
                if expectation == 0:
                    break
            execution = Board(case, "exact_static").run(get_mcu())
            with self.subTest(case=i):
                self.assertEqual(execution.boot.planned_ticks, expectation)
                self.assertFalse(execution.violations)
                if expectation is not None:
                    self.assertTrue(valid_frame(case, execution.frame["stamps"], execution.frame["tick"]))
                if expectation == 0:
                    self.assertEqual(
                        execution.frame["stamps"],
                        [max(stamps[j] for stamps in compatible)
                         for j in range(len(case.channels))],
                    )

    def test_mandatory_bound_and_shared_sort_preserve_global_minimum(self):
        rng = random.Random(811_245)
        for i in range(400):
            case = generated_case(rng, i, jitter=True)
            exact = Board(case, "exact_static").run(get_mcu())
            for policy in ("exact_full_search", "resort_per_last"):
                result = Board(case, policy).run(get_mcu())
                with self.subTest(case=i, policy=policy):
                    self.assertEqual(result.boot.planned_ticks, exact.boot.planned_ticks)
                    self.assertEqual(result.metrics()["valid"], exact.metrics()["valid"])
                    self.assertFalse(result.violations)

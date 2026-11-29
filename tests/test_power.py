from dataclasses import replace
from itertools import product
import unittest

from sim.board import Board, MARKER
from sim.model import Channel, Fault, POLICIES, Scenario, sample_value
from sim.scenarios import OUTAGES, PROFILES, campaign_case, named_cases
from tests.common import get_mcu


class PowerTests(unittest.TestCase):
    def run_case(self, case, policy="exact_static"):
        return Board(case, policy, trace=True).run(get_mcu())

    def test_each_persistent_word_before_and_after_commit(self):
        base = named_cases()["interrupted_write"]
        for point, word in product(("before_write", "after_write"), range(1, 5)):
            with self.subTest(point=point, word=word):
                case = replace(base, fault=Fault(point, word))
                result = self.run_case(case)
                self.assertEqual(result.boots[0].status, "power_loss")
                self.assertEqual(result.metrics()["valid"], 1)
                completed = point == "after_write" and word == 4
                self.assertEqual(result.boots[1].reads, [] if completed else [0])
                self.assertEqual(result.frame["stamps"], [11] if completed else [15])
                self.assertEqual(result.frame["values"][0], sample_value(0, result.frame["stamps"][0]))

    def test_initial_slot_with_marker_clear_is_ignored(self):
        case = Scenario("invalid-slot", 2, (Channel.fixed(2, 0, 30),),
                        (15,), ((20, 90),), spread=0)
        board = Board(case, "exact_static")
        board.nvm[3:] = [0, 19, 123]
        board.run(get_mcu())
        self.assertEqual(board.frame["stamps"], [15])
        self.assertEqual(board.frame["values"], [sample_value(0, 15)])

    def test_newest_committed_slot_wins(self):
        case = Scenario("newest-slot", 2, (Channel.fixed(2, 0, 30),),
                        (15,), ((20, 90),), spread=0)
        board = Board(case, "exact_static")
        board.nvm[3:] = [MARKER, 19, sample_value(0, 19)]
        board.exposed[0].add(19)
        board.run(get_mcu())
        self.assertEqual(board.frame["stamps"], [19])
        self.assertFalse(board.violations)

    def test_sensor_and_publication_faults_use_only_complete_records(self):
        base = replace(named_cases()["interrupted_write"], windows=((10, 13), (14, 100)))
        for point in ("before_sensor", "after_capture", "after_readout", "before_publish"):
            with self.subTest(point=point):
                result = self.run_case(replace(base, fault=Fault(point)))
                self.assertEqual(result.boots[0].status, "power_loss")
                self.assertEqual(result.metrics()["valid"], 1)
                if point == "before_publish":
                    self.assertEqual(result.boots[1].reads, [])
                    self.assertEqual(result.frame["stamps"], [11])
                else:
                    self.assertEqual(result.boots[1].reads, [0])
                self.assertEqual(result.event_count["published"], 1)

    def test_cut_during_capture_readout_and_each_nonvolatile_write(self):
        for cut in range(102, 114):
            with self.subTest(cut=cut):
                case = Scenario("temporal-cut", 1, (Channel.fixed(3, 4, 100),),
                                (None,), ((100, cut), (130, 400)), spread=0,
                                fram_word_ticks=1, publish_delay=4)
                result = self.run_case(case)
                self.assertEqual(result.boots[0].status, "power_loss")
                self.assertEqual(result.metrics()["valid"], 1)
                # The fourth write finishes at tick 111; a cut on that tick
                # precedes the atomic word update.
                self.assertEqual(result.boots[1].reads, [] if cut > 111 else [0])

    def test_short_power_windows_need_persistent_partial_progress(self):
        case = named_cases()["partial_progress"]
        durable = self.run_case(case)
        volatile = self.run_case(case, "no_persistence")
        self.assertEqual(durable.metrics()["valid"], 1)
        self.assertEqual(durable.frame["stamps"], [104, 112, 120])
        self.assertEqual(volatile.metrics()["valid"], 0)
        self.assertEqual(volatile.nvm_writes, 0)

    def test_identical_replay_is_deterministic(self):
        case = campaign_case("wide_jitter", 16, 35, 10)
        first = self.run_case(case, "exact_pruned")
        second = self.run_case(case, "exact_pruned")
        self.assertEqual(first.events, second.events)
        self.assertEqual(first.metrics(), second.metrics())

    def test_no_policy_can_publish_a_frame_that_fails_the_real_limits(self):
        for profile, outage, index, policy in product(PROFILES, OUTAGES, range(5), POLICIES):
            with self.subTest(profile=profile, outage=outage, index=index, policy=policy):
                case = campaign_case(profile, outage, index, 981)
                run = Board(case, policy).run(get_mcu())
                self.assertFalse(run.violations)
                self.assertEqual(run.event_count["published"], int(run.frame is not None))

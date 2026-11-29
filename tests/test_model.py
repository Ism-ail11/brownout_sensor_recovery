from dataclasses import replace
import unittest

from sim.isa import decode, parse_operand
from sim.model import Channel, Fault, Scenario
from sim.scenarios import named_cases


class InputTests(unittest.TestCase):
    def test_json_round_trip(self):
        from dataclasses import asdict
        import json

        for name, case in named_cases().items():
            with self.subTest(case=name):
                self.assertEqual(Scenario.from_json(json.loads(json.dumps(asdict(case)))), case)

    def test_reject_overlapping_windows_and_future_initial_samples(self):
        case = named_cases()["cascade"]
        for changes in (
            {"windows": ((100, 110), (108, 140))}, {"windows": ()},
            {"windows": ((100, 100),)}, {"initial": (80, 85, 101)},
            {"initial": (80,)}, {"spread": -1}, {"deadline": -1},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    replace(case, **changes)

    def test_reject_invalid_capture_ranges(self):
        with self.assertRaises(ValueError):
            Channel(0, 1, 0, 0, 1)
        with self.assertRaises(ValueError):
            Channel(1, 1, 2, 1, 1)

    def test_reject_unknown_fault_event(self):
        with self.assertRaises(ValueError):
            Fault("spurious")
        with self.assertRaises(ValueError):
            Fault("before_write", 0)

    def test_signed_indexed_address(self):
        operand = parse_operand("DWORD PTR [ebp+ebx*4-0x18]")
        self.assertEqual((operand.base, operand.index, operand.scale, operand.width),
                         (5, 3, 4, 4))
        self.assertEqual(operand.value, 0xFFFFFFE8)

    def test_unknown_instruction_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            decode("  100000: sysenter")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.analyze import pair_summary, read_csv, write_csv
from scripts.run_study import STUDY_POLICIES, run_study
from tests.common import get_mcu
from scripts.build import DEFAULT_BUILD
from sim.model import POLICIES
from sim.scenarios import trials


class AnalysisTests(unittest.TestCase):
    def test_paired_timing_uses_only_shared_valid_outcomes(self):
        def row(replicate, valid, duration):
            return {"profile": "profile", "replicate": replicate, "valid": str(valid),
                    "pruned_reads": "0", "acquisition_ticks": duration,
                    "latency_ticks": duration}
        cases = {
            "shared": {"treatment": row(0, 1, 9), "baseline": row(0, 1, 15)},
            "one": {"treatment": row(1, 1, 20), "baseline": row(1, 0, 100)},
        }
        result = pair_summary("main", "all", 0, "treatment", "baseline", cases, 100, 6)
        self.assertEqual(result["delta_valid_pp"], 50)
        self.assertEqual(result["shared_valid_frames"], 1)
        self.assertEqual(result["delta_acquisition_shared"], -6)
        self.assertEqual(result["delta_acquisition_percent_shared"], -40)

    def test_csv_never_turns_unavailable_metrics_into_zero(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "data.csv"
            write_csv(path, [{"observation": 0, "missing": None}])
            self.assertEqual(read_csv(path), [{"observation": "0", "missing": ""}])

    def test_full_analysis_pipeline_with_small_campaign(self):
        get_mcu()
        from os import environ
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            count, cases = run_study(Path(environ.get("BROWNOUT_BUILD", DEFAULT_BUILD)),
                                     output, 1, 1, 219, 24)
            expected = list(trials(1, 219, 1))
            self.assertEqual(cases, len(expected))
            self.assertEqual(count, sum(len(STUDY_POLICIES.get(trial.study, POLICIES))
                                        for trial in expected))
            self.assertEqual(len(read_csv(output / "raw_runs.csv")), count)
            self.assertTrue(read_csv(output / "paired.csv"))
            self.assertTrue((output / "scenarios.jsonl.gz").exists())

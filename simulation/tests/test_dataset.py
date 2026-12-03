import contextlib
from dataclasses import asdict
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from simulation.dataset import (
    MARKER_FIELDS,
    SAMPLE_FIELDS,
    fit_curve,
    import_session,
    load_pace_model,
    load_sessions,
    read_samples,
    segment_laps,
    validate_metadata,
    write_csv,
)
from simulation.research import split_sessions
from simulation.train_rl import NO_DATA, main as training_main


class DatasetTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.metadata = {
            "schema_version": 1,
            "source": "real",
            "session_id": "unit-test",
            "lineage": "Unit test fixture used to exercise the real-import schema",
            "calibration_id": "test-fixture",
            "calibration_status": "calibrated",
            "timestamp_quality": "monotonic_device",
            "sample_gap_s": 0.11,
            "usable_energy_wh": 450,
            "controller_cutoff_v": 10.8,
            "race_duration_s": 4200,
            "stop_duration_s": 35,
        }
        self.meta = self.root / "metadata.json"
        self.samples = self.root / "samples.csv"
        self.timing = self.root / "timing.csv"
        self.dataset = self.root / "imported"
        voltage = 12
        self.rows = [
            {"timestamp_s": index / 10, "voltage_v": voltage, "current_a": 30}
            for index in range(32)
        ]
        self.marks = [
            {"timestamp_s": stamp, "kind": kind, "driver_id": "a", "pace": pace, "timing_source": "manual"}
            for start, end, pace in [(0.05, 1.25, "eco"), (1.25, 2.25, "normal"), (2.25, 3.05, "fast")]
            for stamp, kind in [(start, "lap_start"), (end, "lap_end")]
        ]
        write_csv(self.timing, MARKER_FIELDS, self.marks)

    def _write_sources(self):
        self.meta.write_text(json.dumps(self.metadata), encoding="utf-8")
        write_csv(self.samples, SAMPLE_FIELDS, self.rows)

    def _import(self):
        self._write_sources()
        return import_session(self.meta, self.samples, self.timing, self.dataset)

    def test_import_energy_and_provenance(self):
        target = self._import()
        metadata, laps = load_sessions(self.dataset)[0]
        self.assertEqual(metadata["session_id"], "unit-test")
        self.assertEqual(len(laps), 3)
        self.assertAlmostEqual(laps[0]["lap_time_s"], 1.2)
        self.assertAlmostEqual(laps[0]["energy_Wh"], 0.12)
        (target / "laps.csv").write_text("edited", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed laps"):
            load_sessions(self.dataset)

    def test_fitted_pace_model_round_trip(self):
        self._import()
        sessions = load_sessions(self.dataset)
        curve = fit_curve(sessions)
        model = self.root / "pace.json"
        model.write_text(json.dumps({
            "schema_version": 1,
            "source": "MEASURED_SESSION_FIT",
            "sessions": {sessions[0][0]["session_id"]: sessions[0][0]["sha256"]},
            "curve": [asdict(pace) for pace in curve],
        }), encoding="utf-8")
        self.assertEqual(load_pace_model(model), curve)

    def test_gap_rejected_and_staging_removed(self):
        self.rows.pop(5)
        with self.assertRaisesRegex(ValueError, "gap spans lap"):
            self._import()
        self.assertEqual(list(self.dataset.iterdir()), [])

    def test_non_monotonic_and_missing_pair_rejected(self):
        self.rows[5]["timestamp_s"] = self.rows[4]["timestamp_s"]
        self._write_sources()
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            read_samples(self.samples)
        write_csv(self.timing, MARKER_FIELDS, self.marks[:-1])
        with self.assertRaisesRegex(ValueError, "unpaired"):
            segment_laps(self.timing)

    def test_synthetic_metadata_rejected(self):
        self.metadata["source"] = "synthetic"
        with self.assertRaisesRegex(ValueError, "source=real"):
            validate_metadata(self.metadata)

    def test_whole_sessions_held_out(self):
        for index in range(5):
            self.metadata["session_id"] = f"session-{index}"
            for row in self.rows:
                row["current_a"] = 30 + index
            self._import()
        training, testing = split_sessions(self.dataset, 42)
        self.assertEqual(len(training), 4)
        self.assertEqual(len(testing), 1)
        train_ids = {metadata["session_id"] for metadata, _ in training}
        self.assertNotIn(testing[0][0]["session_id"], train_ids)

    def test_training_guard_without_running_algorithm(self):
        output = io.StringIO()
        checkpoint = self.root / "checkpoint"
        with contextlib.redirect_stderr(output):
            self.assertEqual(training_main(["--output", str(checkpoint)]), 2)
        self.assertIn(NO_DATA, output.getvalue())
        self.assertFalse(checkpoint.exists())

import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from firmware.convert_sd_log import LOG_FIELDS, convert
from simulation.dataset import SAMPLE_FIELDS


class SdConversionTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.capture = Path(directory.name) / "capture.csv"
        self.output = io.StringIO()

    def write(self, rows):
        with self.capture.open("w", newline="", encoding="ascii") as stream:
            capture = csv.DictWriter(stream, LOG_FIELDS)
            capture.writeheader()
            for row in rows:
                record = dict.fromkeys(LOG_FIELDS, "0")
                record.update(schema=1, boot_id=42, calibration_version=1, voltage_V=12,
                              current_A=20, battery_temp_C=25, imu1_ax_g=1)
                record.update(row)
                capture.writerow(record)

    def converter(self, **options):
        writer = csv.DictWriter(self.output, SAMPLE_FIELDS)
        writer.writeheader()
        count = convert([self.capture], writer, **options)
        self.output.seek(0)
        return count, list(csv.DictReader(self.output))

    def test_distinct_valid_electrical_rows_and_optional_units(self):
        self.write([
            dict(time_ms=10, adc_ms=10, status_flags=30),
            dict(time_ms=20, adc_ms=10, status_flags=30),
            dict(time_ms=30, adc_ms=29, status_flags=2),
            dict(time_ms=50, adc_ms=49, status_flags=6),
        ])
        with self.capture.open("a", encoding="ascii") as stream:
            stream.write("1,42,0,1,")
        count, rows = self.converter()
        self.assertEqual(count, 2)
        self.assertEqual([float(row["timestamp_s"]) for row in rows], [0.01, 0.049])
        self.assertEqual(float(rows[0]["imu1_ax_m_s2"]), 9.80665)
        self.assertEqual(rows[1]["imu1_ax_m_s2"], "")
        self.assertEqual(rows[1]["battery_temp_c"], "")

    def test_refuses_mixed_boots_and_missing_calibration(self):
        self.write([
            dict(time_ms=10, adc_ms=10, status_flags=6),
            dict(time_ms=20, adc_ms=20, status_flags=6, boot_id=43),
        ])
        with self.assertRaisesRegex(ValueError, "each boot"):
            self.converter()
        with self.assertRaisesRegex(ValueError, "Calibration evidence"):
            self.converter(require_calibrated=True)

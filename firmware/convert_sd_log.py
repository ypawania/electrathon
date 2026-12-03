"""Convert vehicle SD log fragments to the lap importer's sample format."""
import argparse
import csv
import math
from pathlib import Path

from simulation.dataset import SAMPLE_FIELDS, number

LOG_FIELDS = (
    "schema", "boot_id", "reset_reason", "calibration_version", "current_calibrated",
    "time_ms", "adc_ms", "temp_ms", "speed_m_s", "voltage_V", "current_A",
    "battery_temp_C", "amp_hours", "watt_hours", "status_flags",
    "imu1_us", "imu1_ax_g", "imu1_ay_g", "imu1_az_g",
    "imu1_gx_deg_s", "imu1_gy_deg_s", "imu1_gz_deg_s",
    "imu2_us", "imu2_ax_g", "imu2_ay_g", "imu2_az_g",
    "imu2_gx_deg_s", "imu2_gy_deg_s", "imu2_gz_deg_s",
    "wheel_rejects", "i2c_errors", "log_drops", "tx_errors", "tx_drops",
)


def log_rows(paths):
    for path in paths:
        with path.open(newline="", encoding="ascii") as stream:
            header = stream.readline().rstrip("\r\n").split(",")
            if header != list(LOG_FIELDS):
                raise ValueError(f"{path} has an unsupported SD log header")
            for line, row in enumerate(stream, start=2):
                if not row.endswith("\n"):
                    print(f"Skipped incomplete trailing row {line} in {path}")
                    break
                fields = row.rstrip("\r\n").split(",")
                if len(fields) != len(header):
                    raise ValueError(f"{path} has a malformed record at line {line}")
                yield dict(zip(header, fields))


def convert(paths, writer, *, require_calibrated=False):
    identity = None
    last_log_ms = -1
    last_adc_ms = -1
    count = 0
    for row in log_rows(paths):
        if row["schema"] != "1":
            raise ValueError("Unknown SD log schema")
        calibrated = row["current_calibrated"]
        row_identity = (
            int(row["boot_id"]), int(row["calibration_version"]), calibrated
        )
        if calibrated not in {"0", "1"} or (require_calibrated and calibrated != "1"):
            raise ValueError("Calibration evidence is missing for this capture")
        if identity is None:
            identity = row_identity
        if identity != row_identity:
            raise ValueError("Convert each boot and calibration version separately")

        time_ms = int(row["time_ms"])
        if not 0 <= time_ms < 2**32 or time_ms <= last_log_ms:
            raise ValueError("Log timestamps must increase. Pass fragments in acquisition order")
        last_log_ms = time_ms
        flags = int(row["status_flags"])
        if not 0 <= flags <= 0x1FF:
            raise ValueError("Unknown SD log status flags")
        if flags & 0x06 != 0x06:
            continue

        adc_ms = int(row["adc_ms"])
        if not last_adc_ms <= adc_ms <= time_ms or adc_ms < 0:
            raise ValueError("ADC timestamps are inconsistent with the acquisition clock")
        if adc_ms == last_adc_ms:
            continue
        last_adc_ms = adc_ms
        sample = {
            "timestamp_s": adc_ms / 1000,
            "voltage_v": number(row["voltage_V"], 0, 20),
            "current_a": number(row["current_A"], -150, 150),
            "speed_m_s": number(row["speed_m_s"], 0, 80) if flags & 0x01 else None,
            "battery_temp_c": number(row["battery_temp_C"], -55, 125) if flags & 0x08 else None,
        }
        for index, flag in ((1, 0x10), (2, 0x100)):
            transform = {"ax_m_s2": ("ax_g", 9.80665), "ay_m_s2": ("ay_g", 9.80665),
                         "yaw_rad_s": ("gz_deg_s", math.pi / 180)}
            prefix = f"imu{index}_"
            for target, (source, scale) in transform.items():
                sample[prefix + target] = number(row[prefix + source]) * scale if flags & flag else None
        writer.writerow(sample)
        count += 1

    if count < 2:
        raise ValueError("At least two distinct valid electrical samples are required")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fragments", nargs="+", type=Path, help="SD log fragments in acquisition order")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--require-calibrated", action="store_true")
    args = parser.parse_args()
    try:
        with args.output.open("x", newline="", encoding="utf-8") as stream:
            try:
                writer = csv.DictWriter(stream, SAMPLE_FIELDS)
                writer.writeheader()
                count = convert(args.fragments, writer, require_calibrated=args.require_calibrated)
            except (OSError, ValueError):
                stream.close()
                args.output.unlink()
                raise
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Wrote {count} samples to {args.output}")


if __name__ == "__main__":
    main()

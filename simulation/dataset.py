"""Versioned, provenance-preserving real-session import and lap features."""

from dataclasses import dataclass
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import statistics
from tempfile import TemporaryDirectory

from simulation.model import Pace

SAMPLE_FIELDS = (
    "timestamp_s", "voltage_v", "current_a", "battery_temp_c", "speed_m_s",
    "imu1_ax_m_s2", "imu1_ay_m_s2", "imu1_yaw_rad_s",
    "imu2_ax_m_s2", "imu2_ay_m_s2", "imu2_yaw_rad_s",
)
MARKER_FIELDS = ("timestamp_s", "driver_id", "kind", "timing_source", "pace")
FEATURE_FIELDS = (
    "session_id", "driver_id", "start_s", "end_s", "pace", "lap_time_s",
    "energy_Wh", "charge_Ah", "minimum_voltage_v", "timing_source",
)
PACE_LEVELS = ("eco", "normal", "fast")
SCHEMA_VERSION = 1
TIMING_SOURCES = {"manual", "official_timing", "track_marker"}
SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            sha.update(block)
    return sha.hexdigest()


def read_csv(path, fields):
    with Path(path).open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(fields):
            raise ValueError(f"{path}: columns must be {', '.join(fields)} in order")
        for line, row in enumerate(reader, start=2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}:{line}: malformed row")
            yield row


def write_csv(path, fields, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def number(value, minimum=-math.inf, maximum=math.inf):
    if isinstance(value, bool):
        raise ValueError(f"Invalid number {value!r}")
    try:
        result = float(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid number {value!r}") from exc
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise ValueError(f"Number {value!r} outside [{minimum}, {maximum}]")
    return result


def validate_metadata(raw):
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unknown session schema version")
    if raw.get("source") != "real":
        raise ValueError("Expected source=real and original vehicle measurements")
    if raw.get("timestamp_quality") not in {"monotonic_device", "synchronized"}:
        raise ValueError("Expected documented timestamp quality")
    if raw.get("calibration_status") not in {"calibrated", "uncalibrated"}:
        raise ValueError("Invalid calibration status")
    for key in ("lineage", "calibration_id"):
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing {key}")
    session_id = raw.get("session_id")
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        raise ValueError("Invalid session_id")
    return {
        **raw,
        "sample_gap_s": number(raw.get("sample_gap_s"), 0.001, 0.25),
        "race_duration_s": number(raw.get("race_duration_s"), 1, 14400),
        "usable_energy_wh": number(raw.get("usable_energy_wh"), 1, 10000),
        "controller_cutoff_v": number(raw.get("controller_cutoff_v"), 1, 30),
        "stop_duration_s": number(raw.get("stop_duration_s"), 1, 600),
    }


def read_samples(path):
    rows = []
    last = -1.0
    for row in read_csv(path, SAMPLE_FIELDS):
        timestamp = number(row["timestamp_s"], 0)
        if timestamp <= last:
            raise ValueError("Sample timestamps must be strictly increasing")
        last = timestamp
        sample = {
            "timestamp_s": timestamp,
            "voltage_v": number(row["voltage_v"], 0, 30),
            "current_a": number(row["current_a"], -200, 200),
            "battery_temp_c": number(row["battery_temp_c"], -55, 125) if row["battery_temp_c"] else None,
            "speed_m_s": number(row["speed_m_s"], 0, 80) if row["speed_m_s"] else None,
        }
        for key in SAMPLE_FIELDS[5:]:
            sample[key] = number(row[key], -500, 500) if row[key] else None
        rows.append(sample)
    if len(rows) < 2:
        raise ValueError("At least two electrical samples are required")
    return rows


@dataclass(frozen=True)
class Lap:
    start_s: float
    end_s: float
    driver_id: str
    pace: str
    timing_source: str


def segment_laps(path):
    active = None
    laps = []
    last = -1.0
    for row in read_csv(path, MARKER_FIELDS):
        timestamp = number(row["timestamp_s"], 0)
        if timestamp < last:
            raise ValueError("Timing marks must be in timestamp order")
        last = timestamp
        driver = row["driver_id"]
        pace = row["pace"]
        timing_source = row["timing_source"]
        if not SESSION_ID.fullmatch(driver) or pace not in PACE_LEVELS or timing_source not in TIMING_SOURCES:
            raise ValueError("Bad driver, timing source or pace")
        if row["kind"] == "lap_start" and active is None:
            active = (timestamp, driver, pace, timing_source)
        elif row["kind"] == "lap_end" and active is not None:
            start, end_driver, end_pace, end_source = active
            if timestamp <= start or (driver, pace, timing_source) != (end_driver, end_pace, end_source):
                raise ValueError("Timing marks must form consistent start/end pairs")
            laps.append(Lap(start, timestamp, driver, pace, timing_source))
            active = None
        else:
            raise ValueError("Timing marks must form successive start/end pairs")
    if active is not None or not laps:
        raise ValueError("No complete timing pairs or trailing unpaired mark")
    return laps


def extract_features(samples, laps, metadata):
    """Integrate signed power and charge across observed, explicitly marked laps."""
    cursor = 0
    features = []
    for lap in laps:
        if lap.start_s < samples[0]["timestamp_s"] or lap.end_s > samples[-1]["timestamp_s"]:
            raise ValueError("Timing marks outside the measurement interval")
        energy = charge = 0.0
        minimum_v = math.inf
        while cursor + 1 < len(samples) and samples[cursor + 1]["timestamp_s"] <= lap.start_s:
            cursor += 1
        while cursor + 1 < len(samples) and samples[cursor]["timestamp_s"] < lap.end_s:
            left, right = samples[cursor:cursor + 2]
            begin = left["timestamp_s"]
            duration = right["timestamp_s"] - begin
            if duration > metadata["sample_gap_s"] + 1e-9:
                raise ValueError(f"Electrical measurement gap spans lap at {begin:.3f}s")
            start = max(begin, lap.start_s)
            end = min(right["timestamp_s"], lap.end_s)
            weights = ((start - begin) / duration, (end - begin) / duration)
            voltage = [left["voltage_v"] + w * (right["voltage_v"] - left["voltage_v"]) for w in weights]
            current = [left["current_a"] + w * (right["current_a"] - left["current_a"]) for w in weights]
            p_left = left["voltage_v"] * left["current_a"]
            p_right = right["voltage_v"] * right["current_a"]
            power = [p_left + w * (p_right - p_left) for w in weights]
            minimum_v = min(minimum_v, *voltage)
            energy += sum(power) * (end - start) / 7200
            charge += sum(current) * (end - start) / 7200
            if right["timestamp_s"] > lap.end_s:
                break
            cursor += 1
        features.append({
            "session_id": metadata["session_id"],
            "driver_id": lap.driver_id,
            "start_s": lap.start_s,
            "end_s": lap.end_s,
            "pace": lap.pace,
            "lap_time_s": lap.end_s - lap.start_s,
            "energy_Wh": energy,
            "charge_Ah": charge,
            "minimum_voltage_v": minimum_v,
            "timing_source": lap.timing_source,
        })
    return features


def import_session(metadata_path, samples_path, markers_path, dataset_root):
    metadata = validate_metadata(json.loads(Path(metadata_path).read_text(encoding="utf-8")))
    root = Path(dataset_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / metadata["session_id"]
    if destination.exists():
        raise FileExistsError(f"Session already exists: {destination}")
    with TemporaryDirectory(prefix=".import-", dir=root) as temp_dir:
        staging = Path(temp_dir) / "session"
        staging.mkdir()
        shutil.copyfile(samples_path, staging / "samples.csv")
        shutil.copyfile(markers_path, staging / "timing.csv")
        features = extract_features(
            read_samples(staging / "samples.csv"), segment_laps(staging / "timing.csv"), metadata
        )
        write_csv(staging / "laps.csv", FEATURE_FIELDS, features)
        metadata["sha256"] = {
            name: digest(staging / name) for name in ("samples.csv", "timing.csv", "laps.csv")
        }
        (staging / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        staging.rename(destination)
    return destination


def load_sessions(root, *, require_calibrated=True):
    if root is None:
        raise ValueError("Provide a directory of imported sessions with --dataset")
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"No dataset directory: {root}")
    sessions = []
    sample_hashes = set()
    for manifest_path in sorted(root.glob("*/manifest.json")):
        metadata = validate_metadata(json.loads(manifest_path.read_text(encoding="utf-8")))
        if metadata["session_id"] != manifest_path.parent.name:
            raise ValueError(f"{manifest_path}: session ID disagrees with directory name")
        if require_calibrated and metadata["calibration_status"] != "calibrated":
            raise ValueError(f"{manifest_path}: electrical calibration required")
        hashes = metadata.get("sha256", {})
        for name in ("samples.csv", "timing.csv", "laps.csv"):
            if digest(manifest_path.parent / name) != hashes.get(name):
                raise ValueError(f"{manifest_path}: invalid or changed {name}")
        if hashes["samples.csv"] in sample_hashes:
            raise ValueError("Duplicate source sample file across sessions")
        sample_hashes.add(hashes["samples.csv"])
        features = extract_features(
            read_samples(manifest_path.parent / "samples.csv"),
            segment_laps(manifest_path.parent / "timing.csv"), metadata
        )
        sessions.append((metadata, features))
    if not sessions:
        raise ValueError("No imported real sessions found")
    return sessions


def fit_curve(sessions):
    """Median time/energy per recorded pace, using the lowest observed terminal voltage."""
    points = []
    for pace in PACE_LEVELS:
        rows = [row for _, features in sessions for row in features if row["pace"] == pace]
        if not rows:
            raise ValueError(f"Measured data missing pace {pace}")
        points.append(Pace(
            statistics.median(row["lap_time_s"] for row in rows),
            statistics.median(row["energy_Wh"] for row in rows),
            min(row["minimum_voltage_v"] for row in rows),
        ))
    if not points[0].lap_s > points[1].lap_s > points[2].lap_s:
        raise ValueError("Measured pace medians must progress from slow to fast")
    return tuple(points)


def load_pace_model(path):
    """Load the versioned output of fit_lap_model for advisory use."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Invalid pace model schema")
    if raw.get("source") != "MEASURED_SESSION_FIT" or not raw.get("sessions"):
        raise ValueError("Pace advisory requires a fitted measured-session model")
    points = raw.get("curve")
    if not isinstance(points, list) or len(points) != len(PACE_LEVELS):
        raise ValueError("Pace model must have three measured points")
    try:
        curve = tuple(Pace(**point) for point in points)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid measured pace point") from exc
    if not curve[0].lap_s > curve[1].lap_s > curve[2].lap_s:
        raise ValueError("Measured pace curve must progress from slow to fast")
    return curve

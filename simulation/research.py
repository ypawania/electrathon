"""Session-level splits and stress-test setup shared by the optional RL tools."""

from dataclasses import asdict, replace
import random

from simulation.dataset import fit_curve, load_sessions
from simulation.race import RaceConfig


def split_sessions(dataset, seed):
    sessions = load_sessions(dataset)
    if len(sessions) < 3:
        raise ValueError("Provide at least three distinct calibrated real sessions for a session-level holdout")
    random.Random(seed).shuffle(sessions)
    holdout = max(1, len(sessions) // 5)
    training, testing = sessions[holdout:], sessions[:holdout]
    # Validate both sets before entering the training path.
    fit_curve(training)
    for session in testing:
        fit_curve([session])
    return training, testing


def session_records(sessions):
    return {metadata["session_id"]: metadata["sha256"] for metadata, _ in sessions}


def race_config(metadata):
    return RaceConfig(
        duration_s=metadata["race_duration_s"],
        usable_wh=metadata["usable_energy_wh"],
        cutoff_v=metadata["controller_cutoff_v"],
        stop_s=metadata["stop_duration_s"],
    )


def stress_config(config, seed):
    rng = random.Random(seed)
    return replace(
        config,
        usable_wh=config.usable_wh * rng.uniform(0.85, 1.0),
        stop_s=config.stop_s * rng.uniform(1.0, 1.2),
        noise_fraction=rng.uniform(0.02, 0.12),
    )


def curve_records(curve):
    return [asdict(pace) for pace in curve]

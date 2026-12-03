"""Future real-session-backed SB3 training entry point."""

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from simulation.dataset import digest, fit_curve
from simulation.research import curve_records, race_config, session_records, split_sessions, stress_config

NO_DATA = "NO REAL DATA — TRAINING NOT RUN"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset")
    parser.add_argument("--algorithm", default="dqn", choices=("dqn", "ppo"))
    parser.add_argument("--output", default="checkpoints/race-policy", help="New checkpoint bundle directory")
    parser.add_argument("--steps", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    try:
        training, held_out = split_sessions(args.dataset, args.seed)
    except (OSError, ValueError) as exc:
        print(f"{NO_DATA}. {exc}. See README.md#measured-data-and-research.", file=sys.stderr)
        return 2
    if args.steps < 1:
        parser.error("--steps must be positive")
    output = Path(args.output)
    if output.exists():
        parser.error(f"Checkpoint destination already exists: {output}")
    try:
        from stable_baselines3 import DQN, PPO
        from stable_baselines3.common.vec_env import DummyVecEnv
        from simulation.env import RaceEnv
    except ImportError as exc:
        parser.error(f"Install the optional simulation rl extra: {exc}")

    curve = fit_curve(training)
    configurations = [race_config(metadata) for metadata, _ in training]
    configurations += [stress_config(config, args.seed + i) for i, config in enumerate(configurations)]
    environment = DummyVecEnv([
        lambda config=config: RaceEnv(config, curve, source="MEASURED_SESSION_SIMULATION")
        for config in configurations
    ])
    algorithm = {"dqn": DQN, "ppo": PPO}[args.algorithm]
    kwargs = {"learning_starts": min(1000, args.steps // 10)} if args.algorithm == "dqn" else {}
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        model = algorithm("MlpPolicy", environment, device="cpu", seed=args.seed, **kwargs)
        model.learn(total_timesteps=args.steps)
        with TemporaryDirectory(prefix=".checkpoint-", dir=output.parent) as temporary:
            staging = Path(temporary) / "bundle"
            staging.mkdir()
            model.save(staging / "policy.zip")
            metadata = {
                "schema_version": 1,
                "algorithm": args.algorithm,
                "seed": args.seed,
                "timesteps": model.num_timesteps,
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "stable_baselines3": version("stable-baselines3"),
                "gymnasium": version("gymnasium"),
                "curve": curve_records(curve),
                "training_sessions": session_records(training),
                "held_out_sessions": session_records(held_out),
                "policy_sha256": digest(staging / "policy.zip"),
            }
            (staging / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
            staging.rename(output)
    finally:
        environment.close()
    print(f"Saved policy bundle to {output}. Use evaluate_rl with the held-out sessions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

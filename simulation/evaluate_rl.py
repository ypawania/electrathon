"""Evaluate the offline baseline or compare an optional checkpoint against held-out sessions."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from simulation.dataset import digest, fit_curve, load_sessions
from simulation.race import Race, RaceConfig, run_episode
from simulation.research import race_config, session_records, stress_config


def evaluation_sessions(dataset, metadata):
    sessions = load_sessions(dataset)
    if metadata is None:
        return sessions
    training = metadata["training_sessions"]
    held_out = metadata["held_out_sessions"]
    records = session_records(sessions)
    train_sample_hashes = {hashes["samples.csv"] for hashes in training.values()}
    for session_id, hashes in records.items():
        if session_id in held_out and held_out[session_id] != hashes:
            raise ValueError(f"Held-out session manifest has changed: {session_id}")
        if session_id in training and training[session_id] != hashes:
            raise ValueError(f"Training session manifest has changed: {session_id}")
    selected = [
        session for session in sessions
        if session[0]["session_id"] not in training and session[0]["sha256"]["samples.csv"] not in train_sample_hashes
    ]
    if not selected:
        raise ValueError("Evaluation requires held-out or independent sessions")
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset")
    parser.add_argument("--checkpoint", help="Trusted checkpoint bundle from train_rl")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 365, 2026])
    args = parser.parse_args()
    if args.checkpoint and not args.dataset:
        parser.error("--checkpoint requires a real-session --dataset")
    metadata = None
    policy = None
    try:
        if args.checkpoint:
            bundle = Path(args.checkpoint)
            metadata = json.loads((bundle / "metadata.json").read_text(encoding="utf-8"))
            if metadata["schema_version"] != 1 or digest(bundle / "policy.zip") != metadata["policy_sha256"]:
                raise ValueError("Invalid checkpoint bundle")
        if args.dataset:
            scenarios = [
                (manifest["session_id"], race_config(manifest), fit_curve([(manifest, features)]))
                for manifest, features in evaluation_sessions(args.dataset, metadata)
            ]
            label = "MEASURED-SESSION SIMULATION / NOT ACTUAL RACE RESULTS"
        else:
            scenarios = [("synthetic", RaceConfig(), Race().curve)]
            label = "SIMULATED / NOT ACTUAL RACE DATA"
        if metadata:
            import numpy as np
            from stable_baselines3 import DQN, PPO
            algorithm = {"dqn": DQN, "ppo": PPO}[metadata["algorithm"]]
            policy = algorithm.load(bundle / "policy.zip", device="cpu")

        def policy_action(race):
            action, _ = policy.predict(np.array(race.observation(), dtype=np.float32), deterministic=True)
            return int(action.item())

        results = []
        for session_id, config, curve in scenarios:
            for seed in args.seeds:
                stressed = stress_config(config, seed)
                race = Race(stressed, curve, source=label)
                row = {
                    "session_id": session_id,
                    "stress": asdict(stressed),
                    "baseline": run_episode(race, seed),
                }
                if policy is not None:
                    row["policy"] = run_episode(race, seed, choose_action=policy_action)
                results.append(row)
        print(label)
        print(json.dumps(results, indent=2))
    except (ImportError, OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

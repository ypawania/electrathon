"""Offline baseline demonstration."""

import argparse
import json

from simulation.race import Race, RaceConfig, run_episode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duration", type=float, default=4200.0, help="Race horizon in seconds")
    parser.add_argument("--energy", type=float, default=450.0, help="Synthetic battery budget in Wh")
    args = parser.parse_args()
    race = Race(RaceConfig(duration_s=args.duration, usable_wh=args.energy))
    print("SIMULATED / NOT ACTUAL RACE DATA")
    print(json.dumps(run_episode(race, args.seed), indent=2))


if __name__ == "__main__":
    main()

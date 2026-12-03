"""Convert explicit lap-start/lap-end marks to ordered lap intervals."""

import argparse
from dataclasses import asdict
import json

from simulation.dataset import segment_laps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timing_csv")
    args = parser.parse_args()
    try:
        print(json.dumps([asdict(lap) for lap in segment_laps(args.timing_csv)], indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

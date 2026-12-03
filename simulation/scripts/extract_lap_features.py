"""Export one row per validated lap from an imported dataset."""

import argparse

from simulation.dataset import FEATURE_FIELDS, load_sessions, write_csv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        rows = (row for _, features in load_sessions(args.dataset, require_calibrated=False) for row in features)
        write_csv(args.output, FEATURE_FIELDS, rows)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

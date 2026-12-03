"""Import a user-recorded session and verify its timing marks and calibration metadata."""

import argparse

from simulation.dataset import import_session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--samples", required=True)
    parser.add_argument("--timing", required=True)
    parser.add_argument("--dataset", required=True)
    args = parser.parse_args()
    try:
        print(import_session(args.metadata, args.samples, args.timing, args.dataset))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

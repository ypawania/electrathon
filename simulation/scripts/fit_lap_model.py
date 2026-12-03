"""Fit a median measured pace curve from explicitly imported calibrated sessions."""

import argparse
import json
from pathlib import Path

from simulation.dataset import fit_curve, load_sessions
from simulation.research import curve_records, session_records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        sessions = load_sessions(args.dataset)
        model = {
            "schema_version": 1,
            "source": "MEASURED_SESSION_FIT",
            "sessions": session_records(sessions),
            "curve": curve_records(fit_curve(sessions)),
        }
        with Path(args.output).open("x", encoding="utf-8") as stream:
            json.dump(model, stream, indent=2)
            stream.write("\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

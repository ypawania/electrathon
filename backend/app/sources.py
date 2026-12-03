"""Source adapters share the same byte-level decoder."""
import csv
import json
import math
import random
import struct
from pathlib import Path

from .protocol import RADIO, USBFramer, decode, encode, usb_record


def synthetic(seed, tick):
    rng = random.Random(seed * 1_000_003 + tick)
    phase = tick * 0.19
    speed = 11.3 + 3.4 * math.sin(phase) + 0.9 * math.sin(phase * 2.7)
    current = 18 + 8 * math.sin(phase + 0.48) + rng.uniform(-1.3, 1.3)
    voltage = 12.58 - 0.020 * current - min(tick, 4200) * 0.00012
    flags = 0x5F
    payload = encode(1, 1, 42, 1 + seed % 65535, tick % 65536, tick * 1000 % 2**32,
                     round(speed * 100), round(voltage * 1000), round(current * 10),
                     round((27.2 + min(tick, 4200) * .0018) * 100),
                     round(72 * math.cos(phase)), round(210 * math.sin(phase * 1.6)),
                     round(730 * math.sin(phase * 1.6)), min(65535, round(tick * .62)), 0, 0, flags)
    return payload, tick * 1000 % 2**32, round(-73 + rng.uniform(-8, 8), 1), round(rng.uniform(5, 11), 1)


def replay_records(path):
    path = Path(path)
    if path.suffix in {".bin", ".cobs"}:
        framer = USBFramer()
        with path.open("rb") as handle:
            while chunk := handle.read(4096):
                yield from framer.feed(chunk)
        if framer.buffer or framer.discard:
            yield ValueError("replay_incomplete_frame")
        return

    def from_row(row):
        payload = bytes.fromhex(row["packet_hex"])
        decode(payload)
        receiver_ms = int(row["receiver_ms"])
        rssi = float(row["rssi_dbm"])
        snr = float(row["snr_db"])
        RADIO.pack(receiver_ms, round(4 * rssi), round(4 * snr), 1)
        return payload, receiver_ms, rssi, snr

    with path.open(encoding="utf-8", newline="") as handle:
        rows = csv.DictReader(handle) if path.suffix == ".csv" else handle
        for row in rows:
            try:
                yield from_row(row if isinstance(row, dict) else json.loads(row))
            except (KeyError, ValueError, OverflowError, TypeError, struct.error) as error:
                yield ValueError(f"replay_invalid_record: {error}")


def replay_is_synthetic(path):
    """Preserve the provenance in exported CSV and packaged JSONL replays."""
    try:
        with Path(path).open(encoding="utf-8", newline="") as handle:
            if Path(path).suffix == ".csv":
                first = next(csv.DictReader(handle))
            elif Path(path).suffix in {".jsonl", ".ndjson"}:
                first = json.loads(handle.readline())
            else:
                return False
            return first.get("provenance") == "synthetic" or str(first.get("synthetic")).lower() in {"1", "true"}
    except (OSError, StopIteration, ValueError, AttributeError):
        return False


def make_fixture(path, count=90):
    with Path(path).open("w", encoding="utf-8") as handle:
        for tick in range(count):
            payload, time_ms, rssi, snr = synthetic(7, tick)
            handle.write(json.dumps(dict(packet_hex=payload.hex(), receiver_ms=time_ms,
                                         rssi_dbm=rssi, snr_db=snr, provenance="synthetic")) + "\n")

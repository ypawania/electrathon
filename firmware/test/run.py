"""Compile and verify the host C++ protocol implementation against Python."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))

from backend.app.protocol import USBFramer, decode, encode, usb_record

fmt = struct.Struct("<BBHHHIHHhhhhhHHIH")
fixture = json.loads((root / "contracts/golden_vectors.json").read_text())
body = fmt.pack(*fixture["values"])
golden = body + struct.pack("<I", zlib.crc32(body))
assert golden.hex() == fixture["hex"]
assert encode(*fixture["values"]) == golden

with tempfile.TemporaryDirectory(prefix="telemetry-native-") as directory:
    binary = Path(directory) / "native"
    subprocess.run(
        [
            os.environ.get("CXX", "c++"), "-std=c++11", "-Wall", "-Wextra", "-Werror",
            str(Path(__file__).with_name("native.cpp")), "-o", str(binary),
        ],
        check=True,
    )
    raw_packet, raw_frame = subprocess.check_output(
        [str(binary), golden.hex()], text=True
    ).splitlines()

assert bytes.fromhex(raw_packet) == golden
usb = bytes.fromhex(raw_frame)
assert len(usb) == 50 and usb[-1] == 0 and 0 not in usb[:-1]
assert usb == usb_record(golden, 4294967290, -77.0, -3.25)
framer = USBFramer()
assert list(framer.feed(usb[:13])) == []
assert list(framer.feed(usb[13:])) == [(golden, 4294967290, -77.0, -3.25)]
decoded = decode(bytes.fromhex(raw_packet))
assert decoded.vehicle_id == 42 and decoded.sequence == 65535
assert decoded.accel_long_mg == -90 and decoded.yaw_cdeg_s == -350
print("C++ protocol, Python golden vector, USB COBS envelope, wheel, integration and quantization passed")

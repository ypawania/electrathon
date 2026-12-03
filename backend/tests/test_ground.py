from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import time
import unittest

from backend.app.api import route
from backend.app.link import Link
from backend.app.protocol import USBFramer, cobs_decode, cobs_encode, decode, encode, usb_record
from backend.app.service import RaceService
from backend.app.sources import make_fixture, replay_is_synthetic, replay_records, synthetic

ROOT = Path(__file__).resolve().parents[2]


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((ROOT / "contracts/golden_vectors.json").read_text())
        self.values = fixture["values"]
        self.golden = bytes.fromhex(fixture["hex"])

    def test_golden_and_units(self):
        self.assertEqual(encode(*self.values), self.golden)
        packet = decode(self.golden)
        values, anomalies = packet.measurements()
        self.assertEqual(packet.sequence, 65535)
        self.assertEqual(values["current_a"], 23.5)
        self.assertEqual(values["voltage_v"], 11.8)
        self.assertEqual(values["accel_long_g"], -.09)
        self.assertEqual(anomalies, [])

    def test_corruption_version_reserved_flags_and_sensor_validity(self):
        for data, reason in ((self.golden[1:], "packet_length"),
                             (self.golden[:-1] + bytes([self.golden[-1] ^ 1]), "application_crc")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                decode(data)
        for index, value, reason in ((0, 2, "packet_version"), (16, 512, "reserved_flags")):
            fields = self.values[:]
            fields[index] = value
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                decode(encode(*fields))
        packet = replace(decode(self.golden), voltage_mv=40000, flags=2)
        values, anomalies = packet.measurements()
        self.assertIsNone(values["speed_mps"])
        self.assertIsNone(values["voltage_v"])
        self.assertEqual(anomalies, ["voltage_v"])

    def test_cobs_roundtrip_and_bounded_resynchronization(self):
        for payload in (b"", b"\0", bytes(range(256)), b"x" * 254, b"x" * 254 + b"\0x", b"x" * 508):
            self.assertEqual(cobs_decode(cobs_encode(payload)), payload)
        frame = usb_record(self.golden, 230, -77, -3.25)
        self.assertEqual(len(frame), 50)
        framer = USBFramer()
        self.assertEqual(list(framer.feed(frame[:17])), [])
        self.assertEqual(list(framer.feed(frame[17:])), [(self.golden, 230, -77, -3.25)])
        events = list(framer.feed(b"\x02\0" + b"x" * 4000 + b"\0" + frame))
        self.assertEqual([str(item) for item in events[:2]], ["invalid_cobs", "usb_overlong"])
        self.assertEqual(events[-1], (self.golden, 230, -77, -3.25))


class LinkTest(unittest.TestCase):
    def test_wrap_late_duplicate_outage_and_reboot(self):
        tracker = Link()
        fixture = decode(synthetic(1, 0)[0])

        def receive(sequence, uptime, clock, boot=1):
            packet = replace(fixture, sequence=sequence, uptime_ms=uptime, boot_id=boot)
            return tracker.accept(packet, clock, -78, 6)

        self.assertTrue(receive(65535, 2**32 - 50, 0))
        self.assertTrue(receive(0, 50, 1))
        self.assertTrue(receive(2, 2050, 2))
        self.assertFalse(receive(2, 2050, 2.1))
        self.assertFalse(receive(1, 1050, 2.2))
        self.assertFalse(receive(3, 2000, 2.3))
        health = tracker.health(6)
        self.assertEqual(health["state"], "stale")
        self.assertEqual(health["outage_s"], 1)
        self.assertEqual(health["estimated_delivery"], .75)
        self.assertEqual(health["observed_missing"], 1)
        self.assertEqual(health["duplicates"], 1)
        self.assertEqual(health["late"], 1)
        self.assertEqual(health["timestamp_rejected"], 1)
        self.assertTrue(receive(0, 10, 6, boot=2))
        self.assertFalse(receive(3, 3000, 6.5, boot=1))
        self.assertEqual(tracker.health(7)["boot_changes"], 1)
        self.assertEqual(tracker.health(17)["state"], "disconnected")


class GroundTest(unittest.TestCase):
    def test_demo_to_validation_sqlite_api_and_replay_export(self):
        with tempfile.TemporaryDirectory() as folder:
            service = RaceService(Path(folder) / "run.sqlite3")
            self.addCleanup(service.close)
            service.configure("demo")
            for tick in range(8):
                service.demo_tick(tick, service.generation)
            status, _, data = route(service, "GET", "/api/state")
            expected = decode(synthetic(7, 7)[0])
            self.assertEqual(status, 200)
            self.assertTrue(data["synthetic"])
            self.assertEqual(data["measurement"]["speed_mps"], expected.speed_cm_s / 100)
            self.assertEqual(data["measurement"]["battery"]["status"], "UNCALIBRATED")
            ident = data["measurement"]["session_id"]
            self.assertEqual(route(service, "POST", "/api/events", {"kind": "lap"})[0], 201)
            self.assertEqual(route(service, "POST", "/api/events", {"kind": "lap"})[0], 400)
            self.assertEqual(route(service, "POST", "/api/events", {"kind": "driver_stop"})[0], 201)
            self.assertEqual(route(service, "POST", "/api/events", {"kind": "driver_stop"})[0], 400)
            self.assertEqual(len(route(service, "GET", f"/api/sessions/{ident}/history")[2]), 8)
            self.assertEqual(route(service, "GET", f"/api/sessions/{ident}/laps")[2][0]["duration_s"], 7)
            export = Path(folder) / "export.csv"
            export.write_text(route(service, "GET", f"/api/sessions/{ident}/export")[2])
            self.assertTrue(replay_is_synthetic(export))
            replay = list(replay_records(export))
            self.assertEqual(len(replay), 8)
            self.assertEqual(replay[-1][0], synthetic(7, 7)[0])

    def test_fault_stream_remains_usable_after_restart(self):
        service = RaceService(":memory:", fault_demo=True)
        self.addCleanup(service.close)
        service.configure("demo")
        for tick in range(13):
            service.demo_tick(tick, service.generation)
        state = service.snapshot()
        self.assertEqual(state["health"]["duplicates"], 1)
        self.assertEqual(state["health"]["late"], 1)
        self.assertEqual(state["health"]["application_crc"], 1)
        self.assertEqual(state["health"]["observed_missing"], 3)
        self.assertIsNone(state["measurement"]["speed_mps"])
        self.assertEqual(state["measurement"]["sequence"], 12)
        for tick in range(13, 25):
            service.demo_tick(tick, service.generation)
        self.assertEqual(service.snapshot()["health"]["state"], "disconnected")
        for tick in range(25, 34):
            service.demo_tick(tick, service.generation)
        current = service.snapshot()
        self.assertEqual(current["health"]["boot_changes"], 1)
        self.assertNotEqual(current["measurement"]["session_id"], state["measurement"]["session_id"])
        self.assertEqual(len(service.store.sessions()), 2)

    def test_replay_pause_resume_and_end(self):
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder) / "session.jsonl"
            make_fixture(capture, 4)
            service = RaceService(":memory:", replay=capture)
            self.addCleanup(service.close)
            service.configure("replay", 8)
            route(service, "POST", "/api/replay/pause", {"paused": True})
            service.start()
            time.sleep(.13)
            self.assertIsNone(service.snapshot()["measurement"])
            route(service, "POST", "/api/replay/pause", {"paused": False})
            deadline = time.monotonic() + 3
            while service.snapshot()["source_error"] != "Replay complete" and time.monotonic() < deadline:
                time.sleep(.02)
            state = service.snapshot()
            self.assertEqual(state["source_error"], "Replay complete")
            self.assertEqual(state["measurement"]["sequence"], 3)
            self.assertTrue(state["synthetic"])

    def test_unusable_serial_and_database_surface_status(self):
        with tempfile.TemporaryDirectory() as folder:
            service = RaceService(folder)
            self.addCleanup(service.close)
            service.configure("serial")
            with self.assertLogs("telemetry", "WARNING"):
                service.start()
                deadline = time.monotonic() + 2
                while service.snapshot()["source_error"] is None and time.monotonic() < deadline:
                    time.sleep(.01)
            state = service.snapshot()
            self.assertEqual(state["health"]["state"], "disconnected")
            self.assertIn("TELEMETRY_SERIAL_PORT", state["source_error"])
            self.assertTrue(state["storage_error"])

    @unittest.skipUnless(find_spec("fastapi") and find_spec("httpx"), "FastAPI test dependencies unavailable")
    def test_fastapi_rest_websocket_and_dashboard(self):
        from fastapi.testclient import TestClient
        from backend.app.main import create_app

        service = RaceService(":memory:")
        service.configure("demo")
        with TestClient(create_app(service)) as client:
            self.assertEqual(client.get("/api/config").json()["source"], "demo")
            with client.websocket_connect("/ws") as socket:
                state = socket.receive_json()
                for _ in range(4):
                    if state["measurement"]:
                        break
                    state = socket.receive_json()
                self.assertEqual(state["measurement"]["vehicle_id"], 42)
                self.assertEqual(state["measurement"]["voltage_v"], 12.122)
            if (ROOT / "frontend/dist/index.html").exists():
                self.assertIn("Electrathon", client.get("/").text)


if __name__ == "__main__":
    unittest.main()

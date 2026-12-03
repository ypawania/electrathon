"""Ingestion, source lifecycle and race state shared by both local HTTP runtimes."""
import logging
import os
import sqlite3
import threading
import time
from dataclasses import asdict, fields, replace
from itertools import count
from pathlib import Path
from uuid import uuid4

from simulation.model import BatteryEstimator, BatteryProfile, optimize

from .link import Link
from .protocol import USBFramer, decode, encode, usb_record
from .sources import replay_is_synthetic, replay_records, synthetic
from .store import Store

log = logging.getLogger("telemetry")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPLAY = ROOT / "examples/synthetic/session.jsonl"


class RaceService:
    def __init__(self, db_path, *, replay=DEFAULT_REPLAY, port=None, seed=7, replay_synthetic=None,
                 race_s=4200, interval=1, vehicle_id=None, battery_profile=None, fault_demo=False,
                 pace_curve=None):
        if interval not in {0.5, 1, 2} or not 0 < race_s < 24 * 3600:
            raise ValueError("Invalid packet interval or race duration")
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.replay = Path(replay)
        self.replay_synthetic = replay_is_synthetic(self.replay) if replay_synthetic is None else replay_synthetic
        self.port, self.seed = port, seed
        self.race_s, self.interval, self.vehicle_id = race_s, interval, vehicle_id
        self.profile = battery_profile or BatteryProfile()
        self.pace_curve = pace_curve
        self.fault_demo = fault_demo
        self.storage_error = None
        try:
            self.store = Store(db_path)
        except (sqlite3.Error, OSError) as error:
            self.storage_error = str(error)
            log.error("storage_fallback reason=%s", error)
            self.store = Store(":memory:")
        self.thread = None
        self.generation = 0
        self.configure("idle")

    def configure(self, mode, rate=1.0):
        if mode not in {"demo", "serial", "replay", "idle"} or not 0.25 <= rate <= 16:
            raise ValueError("source or replay rate outside supported range")
        with self.lock:
            self.generation += 1
            self.mode, self.rate, self.paused = mode, rate, False
            self.link = Link()
            self.error = None
            self.connected = False
            self.latest = None
            self.estimator = BatteryEstimator(self.profile)
            self.session = None
            self.last_uptime = None
            self.race_elapsed = 0.0
            self.lap_elapsed = 0.0
            self.lap_start_wh = 0.0
            self.lap_count = 0
            self.stops = 0
            self.last_stop_lap = None
            self.selected_vehicle = self.vehicle_id
            return self.config()

    def config(self):
        return {
            "source": self.mode, "rate": self.rate, "paused": self.paused,
            "serial_configured": bool(self.port), "replay_configured": self.replay.is_file(),
            "race_duration_s": self.race_s, "packet_interval_s": self.interval,
            "measured_pace_configured": self.pace_curve is not None,
            "battery_profile": asdict(self.profile),
        }

    @property
    def simulated(self):
        return self.mode == "demo" or self.mode == "replay" and self.replay_synthetic

    def record_error(self, error):
        label = str(error).partition(":")[0]
        self.link.counts[label] += 1
        if self.session:
            self.write(self.store.event, self.session, time.time(), "validation", {"error": label})
        if self.link.counts[label] == 1:
            log.warning("ingest_error reason=%s source=%s", label, self.mode)

    def write(self, method, *args):
        try:
            method(*args)
        except (sqlite3.Error, OSError) as error:
            if self.storage_error is None:
                log.error("storage_write_failed reason=%s", error)
            self.storage_error = str(error)

    def ingest(self, record, now=None):
        with self.lock:
            if isinstance(record, ValueError):
                self.record_error(record)
                return False
            raw, receiver_ms, rssi, snr = record
            try:
                packet = decode(raw)
            except ValueError as error:
                self.record_error(error)
                return False
            if self.selected_vehicle is not None and packet.vehicle_id != self.selected_vehicle:
                self.link.counts["other_vehicle"] += 1
                return False
            self.selected_vehicle = packet.vehicle_id
            now = time.monotonic() if now is None else now
            if not self.link.accept(packet, now, rssi, snr):
                return False
            self.connected = True
            received = time.time()
            if self.latest is None or packet.boot_id != self.latest["boot_id"]:
                self.session = uuid4().hex
                self.estimator = BatteryEstimator(self.profile)
                self.last_uptime = None
                self.race_elapsed = self.lap_elapsed = self.lap_start_wh = 0.0
                self.lap_count = self.stops = 0
                self.last_stop_lap = None
                origin = f"{self.mode}:synthetic" if self.simulated else self.mode
                self.write(self.store.session, self.session, origin, received, packet.vehicle_id, packet.boot_id)
                self.write(self.store.event, self.session, received, "boot", {"boot_id": packet.boot_id})
            dt = 0 if self.last_uptime is None else (packet.uptime_ms - self.last_uptime) % (2**32) / 1000
            self.last_uptime = packet.uptime_ms
            self.race_elapsed += dt
            self.lap_elapsed += dt
            values, anomalies = packet.measurements()
            battery = self.estimator.update(values["voltage_v"], values["current_a"], values["temperature_c"], dt)
            pace = self.pace(battery)
            self.latest = {
                **values, "schema_version": 1, "session_id": self.session, "received_at": received,
                "vehicle_id": packet.vehicle_id, "boot_id": packet.boot_id, "sequence": packet.sequence,
                "uptime_ms": packet.uptime_ms, "receiver_ms": receiver_ms,
                "rssi_dbm": rssi, "snr_db": snr, "flags": packet.flags, "anomalies": anomalies,
                "device_energy_wh": packet.energy_dwh / 10,
                "estimated_laps": packet.lap_count if packet.flags & 32 else None,
                "estimated_lap_s": packet.current_lap_ms / 1000 if packet.flags & 32 else None,
                "race_elapsed_s": self.race_elapsed, "battery": battery, "pace": pace,
                "synthetic": self.simulated, "source": self.mode,
                "packet_hex": raw.hex(),
            }
            self.write(self.store.sample, self.session, received, self.latest)
            return True

    def pace(self, battery):
        if not self.simulated and self.pace_curve is None:
            return {"status": "MEASURED_PACE_CURVE_REQUIRED", "target_lap_s": None}
        options = {} if self.simulated else {"curve": self.pace_curve, "source": "MEASURED_SESSION_FIT",
                                              "min_voltage_v": self.profile.cutoff_v}
        return optimize(max(0, self.race_s - self.race_elapsed), battery["usable_wh"],
                        self.lap_count, self.stops, can_stop_now=self.last_stop_lap != self.lap_count, **options)

    def mark(self, kind, when=None):
        with self.lock:
            health = self.link.health(time.monotonic(), self.connected,
                                      self.interval / self.rate if self.mode == "replay" else self.interval)
            if (kind not in {"lap", "driver_stop"} or not self.latest or self.paused
                    or health["state"] not in {"live", "degraded"}):
                raise ValueError("active telemetry required for a lap or driver stop")
            when = time.time() if when is None else when
            if kind == "driver_stop":
                if self.stops >= 2 or self.last_stop_lap == self.lap_count:
                    raise ValueError("Driver stops require a lap between stops, up to two per session")
                self.stops += 1
                self.last_stop_lap = self.lap_count
                event = {"kind": kind, "confirmed": True, "number": self.stops, "time": when}
            else:
                if self.lap_elapsed <= 0:
                    raise ValueError("a new sample is required before marking another lap")
                self.lap_count += 1
                current_wh = self.latest["battery"]["wh_used"]
                event = {"kind": kind, "confirmed": True, "number": self.lap_count,
                         "time": when, "duration_s": self.lap_elapsed, "energy_wh": current_wh - self.lap_start_wh,
                         "timing_source": "manual pit mark", "energy_estimated": True}
                self.lap_elapsed, self.lap_start_wh = 0.0, current_wh
            self.write(self.store.event, self.session, when, kind, event)
            self.latest = {**self.latest, "pace": self.pace(self.latest["battery"])}
            return event

    def snapshot(self):
        with self.lock:
            health = self.link.health(time.monotonic(), self.connected, self.interval / self.rate if self.mode == "replay" else self.interval)
            return {"schema_version": 1, "source": self.mode, "synthetic": self.simulated,
                    "paused": self.paused, "source_error": self.error, "storage_error": self.storage_error,
                    "health": health, "measurement": self.latest, "confirmed_laps": self.lap_count,
                    "driver_stops": self.stops, "lap_elapsed_s": self.lap_elapsed}

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, daemon=True, name="telemetry-source")
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)

    def wait(self, generation, seconds):
        remaining = seconds
        while remaining > 0:
            if self.stop.is_set() or generation != self.generation:
                return False
            duration = min(remaining, 0.1)
            self.stop.wait(duration)
            if not self.paused:
                remaining -= duration
        return not self.stop.is_set() and generation == self.generation

    def run(self):
        while not self.stop.is_set():
            with self.lock:
                mode, generation = self.mode, self.generation
            try:
                if mode == "demo":
                    for tick in count():
                        if not self.wait(generation, 0 if tick == 0 else 1):
                            break
                        self.demo_tick(tick, generation)
                elif mode == "replay":
                    self.run_replay(generation)
                elif mode == "serial":
                    self.run_serial(generation)
            except (OSError, ImportError, ValueError) as error:
                log.warning("source_failed source=%s reason=%s", mode, error)
                with self.lock:
                    if generation == self.generation:
                        self.connected, self.error = False, str(error)
            if mode == "serial":
                self.wait(generation, 2)
            else:
                while generation == self.generation and not self.stop.wait(0.15):
                    pass

    def demo_tick(self, tick, generation):
        with self.lock:
            if generation != self.generation:
                return
            record = synthetic(self.seed, tick)
            records = [record]
            if self.fault_demo:
                step = tick % 36
                if step in {5, 6, 20, 21, 22, 23, 24, 25, 26, 27}:
                    if step >= 20:
                        self.connected = False
                    return
                if step == 7:
                    records += [synthetic(self.seed, tick - 1), record]
                if step == 9:
                    raw, *meta = record
                    records = [(raw[:-1] + bytes([raw[-1] ^ 1]), *meta)]
                if step == 12 or tick >= 30:
                    raw, *meta = record
                    packet = decode(raw)
                    packet = replace(packet, flags=packet.flags & ~1) if step == 12 else packet
                    if tick >= 30:
                        packet = replace(packet, boot_id=(packet.boot_id + 1) % 65536,
                                         uptime_ms=(tick - 30) * 1000, sequence=(tick - 30) % 65536)
                    records = [(encode(*(getattr(packet, field.name) for field in fields(packet))), *meta)]
            framer = USBFramer()
            for payload, receiver_ms, rssi, snr in records:
                for event in framer.feed(usb_record(payload, receiver_ms, rssi, snr)):
                    self.ingest(event)

    def run_replay(self, generation):
        previous_ms = None
        for record in replay_records(self.replay):
            if isinstance(record, ValueError):
                delay = 0
            else:
                stamp = record[1]
                delta = 0 if previous_ms is None else (stamp - previous_ms) % (2**32) / 1000
                delay = delta if delta < 300 else 0
                previous_ms = stamp
            while self.paused and self.wait(generation, 0):
                self.stop.wait(.1)
            if not self.wait(generation, delay / self.rate):
                return
            with self.lock:
                if generation == self.generation:
                    self.ingest(record)
        with self.lock:
            if generation == self.generation:
                self.connected, self.error = False, "Replay complete"

    def run_serial(self, generation):
        if not self.port:
            raise ValueError("Set TELEMETRY_SERIAL_PORT to the USB receiver device")
        import serial
        framer = USBFramer()
        with serial.Serial(self.port, 115200, timeout=.25) as port:
            with self.lock:
                if generation == self.generation:
                    self.connected, self.error = True, None
            while generation == self.generation and not self.stop.is_set():
                records = list(framer.feed(port.read(max(1, min(4096, port.in_waiting)))))
                with self.lock:
                    if generation == self.generation:
                        for record in records:
                            self.ingest(record)


def from_environment():
    from simulation.dataset import load_pace_model

    profile_file = os.environ.get("TELEMETRY_BATTERY_PROFILE")
    if profile_file:
        import json
        profile = BatteryProfile(**json.loads(Path(profile_file).read_text()))
    else:
        profile = BatteryProfile()
    pace_path = os.environ.get("TELEMETRY_PACE_MODEL")
    database = os.environ.get("TELEMETRY_DB", str(ROOT / "data/telemetry.sqlite3"))
    if database != ":memory:":
        try:
            Path(database).parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    service = RaceService(database, replay=os.environ.get("TELEMETRY_REPLAY", str(DEFAULT_REPLAY)),
                          port=os.environ.get("TELEMETRY_SERIAL_PORT"), seed=int(os.environ.get("TELEMETRY_SEED", "7")),
                          replay_synthetic=True if os.environ.get("TELEMETRY_REPLAY_SYNTHETIC") == "1" else None,
                          race_s=float(os.environ.get("TELEMETRY_RACE_SECONDS", "4200")),
                          interval=float(os.environ.get("TELEMETRY_PACKET_INTERVAL", "1")),
                          vehicle_id=int(os.environ["TELEMETRY_VEHICLE_ID"]) if "TELEMETRY_VEHICLE_ID" in os.environ else None,
                          battery_profile=profile, fault_demo=os.environ.get("TELEMETRY_FAULT_DEMO") == "1",
                          pace_curve=load_pace_model(pace_path) if pace_path else None)
    service.configure(os.environ.get("TELEMETRY_SOURCE", "demo"),
                      float(os.environ.get("TELEMETRY_REPLAY_RATE", "1")))
    return service

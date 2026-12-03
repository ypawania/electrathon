"""Transport-independent routes for the FastAPI server and offline demo."""
import csv
import io
import math
import re

SESSION = re.compile(r"/api/sessions/([a-f0-9]{32})/(history|laps|export)")
COLUMNS = ("received_at", "session_id", "vehicle_id", "boot_id", "sequence", "uptime_ms",
           "receiver_ms", "speed_mps", "voltage_v", "current_a", "temperature_c", "accel_long_g",
           "accel_lat_g", "yaw_deg_s", "device_energy_wh", "rssi_dbm", "snr_db", "flags", "packet_hex",
           "source", "synthetic")


def route(service, method, path, body=None, query=None):
    deliver = "application/json"
    body, query = body or {}, query or {}
    with service.lock:
        try:
            if method == "GET":
                if path == "/api/state":
                    return 200, deliver, service.snapshot()
                if path == "/api/health":
                    return 200, deliver, service.snapshot()["health"]
                if path == "/api/config":
                    return 200, deliver, service.config()
                if path == "/api/sessions":
                    return 200, deliver, service.store.sessions()
                match = SESSION.fullmatch(path)
                if match:
                    ident, action = match.groups()
                    if action == "history":
                        limit = int(query.get("limit", "600"))
                        if not 1 <= limit <= 5000:
                            raise ValueError("limit must be between 1 and 5000")
                        return 200, deliver, service.store.history(ident, limit)
                    if action == "laps":
                        return 200, deliver, service.store.laps(ident)
                    output = io.StringIO()
                    writer = csv.DictWriter(output, COLUMNS, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(service.store.export(ident))
                    return 200, "text/csv", output.getvalue()
            if method == "POST":
                if not isinstance(body, dict):
                    raise ValueError("expected a JSON object")
                if path == "/api/source":
                    rate = float(body.get("rate", 1))
                    if not math.isfinite(rate):
                        raise ValueError("invalid rate")
                    return 200, deliver, service.configure(body.get("source"), rate)
                if path == "/api/replay/pause":
                    if service.mode != "replay" or not isinstance(body.get("paused"), bool):
                        raise ValueError("pause requires an active replay and a boolean paused value")
                    service.paused = body["paused"]
                    return 200, deliver, service.config()
                if path == "/api/events":
                    return 201, deliver, service.mark(body.get("kind"))
        except (ValueError, TypeError) as error:
            return 400, deliver, {"detail": str(error)}
        return 404, deliver, {"detail": "Route not found"}

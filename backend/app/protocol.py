"""Canonical v1 application packet and bounded COBS USB transport."""
from dataclasses import dataclass
import struct
import zlib

BODY = struct.Struct("<BBHHHIHHhhhhhHHIH")
CRC = struct.Struct("<I")
RADIO = struct.Struct("<IhbB")
USB_SIZE = RADIO.size + 40
FLAG_MASK = 0x1FF


@dataclass(frozen=True, slots=True)
class Packet:
    version: int
    message_type: int
    vehicle_id: int
    boot_id: int
    sequence: int
    uptime_ms: int
    speed_cm_s: int
    voltage_mv: int
    current_da: int
    temperature_cc: int
    accel_long_mg: int
    accel_lat_mg: int
    yaw_cdeg_s: int
    energy_dwh: int
    lap_count: int
    current_lap_ms: int
    flags: int

    def measurements(self):
        rules = (
            ("speed_mps", self.speed_cm_s, 100, 0, 0, 6000),
            ("voltage_v", self.voltage_mv, 1000, 1, 1, 20000),
            ("current_a", self.current_da, 10, 2, -1800, 1800),
            ("temperature_c", self.temperature_cc, 100, 3, -5500, 12500),
            ("accel_long_g", self.accel_long_mg, 1000, 4, -16000, 16000),
            ("accel_lat_g", self.accel_lat_mg, 1000, 4, -16000, 16000),
            ("yaw_deg_s", self.yaw_cdeg_s, 100, 4, -32768, 32767),
        )
        measurements, anomalies = {}, []
        for key, raw, scale, bit, minimum, maximum in rules:
            valid = bool(self.flags & (1 << bit))
            plausible = minimum <= raw <= maximum
            if valid and not plausible:
                anomalies.append(key)
            measurements[key] = raw / scale if valid and plausible else None
        return measurements, anomalies


def encode(*fields):
    body = BODY.pack(*fields)
    return body + CRC.pack(zlib.crc32(body))


def decode(raw):
    if len(raw) != 40:
        raise ValueError("packet_length")
    if CRC.unpack_from(raw, BODY.size)[0] != zlib.crc32(raw[:BODY.size]):
        raise ValueError("application_crc")
    packet = Packet(*BODY.unpack_from(raw))
    if (packet.version, packet.message_type) != (1, 1):
        raise ValueError("packet_version")
    if packet.flags & ~FLAG_MASK:
        raise ValueError("reserved_flags")
    return packet


def cobs_encode(raw):
    output = bytearray([0])
    code_at = 0
    for byte in raw:
        if byte:
            output.append(byte)
        if not byte or len(output) - code_at == 255:
            output[code_at] = len(output) - code_at
            code_at = len(output)
            output.append(0)
    output[code_at] = len(output) - code_at
    return bytes(output)


def cobs_decode(raw):
    output = bytearray()
    index = 0
    while index < len(raw):
        code = raw[index]
        end = index + code
        if not code or end > len(raw):
            raise ValueError("invalid_cobs")
        output.extend(raw[index + 1:end])
        index = end
        if code < 255 and index < len(raw):
            output.append(0)
    return bytes(output)


def usb_record(payload, receiver_ms, rssi_dbm, snr_db):
    header = RADIO.pack(receiver_ms, round(4 * rssi_dbm), round(4 * snr_db), 1)
    return cobs_encode(header + payload) + b"\0"


class USBFramer:
    def __init__(self):
        self.buffer = bytearray()
        self.discard = False

    def feed(self, chunk):
        for byte in chunk:
            if byte:
                if len(self.buffer) == USB_SIZE + 1:
                    self.buffer.clear()
                    self.discard = True
                    yield ValueError("usb_overlong")
                if not self.discard:
                    self.buffer.append(byte)
                continue
            if self.buffer:
                try:
                    record = cobs_decode(self.buffer)
                    if len(record) != USB_SIZE:
                        raise ValueError("usb_length")
                    time_ms, rssi, snr, valid = RADIO.unpack_from(record)
                    if valid != 1:
                        raise ValueError("radio_crc")
                    yield record[RADIO.size:], time_ms, rssi / 4, snr / 4
                except ValueError as error:
                    yield error
            self.buffer.clear()
            self.discard = False

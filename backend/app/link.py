from collections import Counter, deque
from dataclasses import dataclass, field


@dataclass
class Stream:
    high: int
    uptime: int
    recent: set = field(default_factory=set)


class Link:
    def __init__(self):
        self.streams = {}
        self.active = {}
        self.counts = Counter()
        self.delivery = deque(maxlen=60)
        self.signal = deque(maxlen=60)
        self.last_good = None

    def accept(self, packet, now, rssi, snr):
        vehicle, boot = packet.vehicle_id, packet.boot_id
        key = vehicle, boot
        stream = self.streams.get(key)
        if stream is None:
            if vehicle in self.active:
                self.counts["boot_changes"] += 1
                self.delivery.clear()
                self.signal.clear()
            self.active[vehicle] = boot
            if len(self.streams) >= 128:
                expired = next(iter(self.streams))
                del self.streams[expired]
                if self.active.get(expired[0]) == expired[1]:
                    del self.active[expired[0]]
            stream = self.streams[key] = Stream(packet.sequence, packet.uptime_ms, {packet.sequence})
            gap = 0
        else:
            delta = ((packet.sequence - stream.high + 32768) % 65536) - 32768
            extended = stream.high + delta
            if extended in stream.recent:
                self.counts["duplicates"] += 1
                return False
            if self.active.get(vehicle) != boot or delta <= 0:
                self.counts["late"] += 1
                if -512 <= delta <= 0:
                    stream.recent.add(extended)
                return False
            uptime_delta = (packet.uptime_ms - stream.uptime) % (2**32)
            if uptime_delta == 0 or uptime_delta >= 2**31:
                self.counts["timestamp_rejected"] += 1
                return False
            gap = delta - 1
            stream.high, stream.uptime = extended, packet.uptime_ms
            stream.recent.add(extended)
            stream.recent = {sequence for sequence in stream.recent if sequence >= extended - 512}
        self.counts["unique"] += 1
        self.counts["observed_missing"] += gap
        self.delivery.append(1 + gap)
        self.signal.append((rssi, snr))
        self.last_good = now
        return True

    def health(self, now, connected=True, interval=1):
        age = None if self.last_good is None else max(0, now - self.last_good)
        stale_after = 3 * interval
        if not connected or age is None or age >= 10 * interval:
            state = "disconnected"
        elif age >= stale_after:
            state = "stale"
        elif age >= 1.5 * interval or (self.delivery and len(self.delivery) / sum(self.delivery) < 0.85):
            state = "degraded"
        else:
            state = "live"
        return dict(self.counts, state=state, age_s=age,
                    outage_s=None if age is None else max(0, age - stale_after),
                    estimated_delivery=len(self.delivery) / sum(self.delivery) if self.delivery else None,
                    delivery_basis="forward sequence gaps, recent 60 accepted packets",
                    rssi_dbm=self.stats(0), snr_db=self.stats(1))

    def stats(self, index):
        values = [pair[index] for pair in self.signal if pair[index] is not None]
        return None if not values else {"min": min(values), "mean": sum(values) / len(values), "max": max(values)}

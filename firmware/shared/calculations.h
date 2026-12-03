#pragma once

#include <cmath>
#include <cstdint>
#include <limits>

#include "protocol.h"

namespace telemetry {

template <typename T>
T quantize(double value, uint16_t &flags) {
    if (!std::isfinite(value)) {
        flags |= RANGE_OR_GAP;
        return 0;
    }
    if (value < std::numeric_limits<T>::lowest()) {
        flags |= RANGE_OR_GAP;
        return std::numeric_limits<T>::lowest();
    }
    if (value > std::numeric_limits<T>::max()) {
        flags |= RANGE_OR_GAP;
        return std::numeric_limits<T>::max();
    }
    return static_cast<T>(std::lround(value));
}

struct Energy {
    double amp_hours = 0;
    double watt_hours = 0;
    double previous_current = 0;
    double previous_power = 0;
    uint32_t previous_ms = 0;
    bool connected = false;
    bool gap = false;

    void sample(uint32_t time_ms, bool valid, double voltage, double current) {
        if (connected && valid && time_ms - previous_ms <= 125) {
            const double hours = (time_ms - previous_ms) / 3600000.0;
            amp_hours += (previous_current + current) * 0.5 * hours;
            watt_hours += (previous_power + voltage * current) * 0.5 * hours;
        } else if (connected) {
            gap = true;
        }
        connected = valid;
        previous_current = current;
        previous_power = voltage * current;
        previous_ms = time_ms;
    }
};

struct Wheel {
    uint32_t pulse_us = 0;
    uint32_t interval_us = 0;
    uint32_t rejected = 0;
    bool seen = false;
    static constexpr uint32_t timeout_us = 2500000;

    void pulse(uint32_t timestamp, uint32_t minimum_interval) {
        const uint32_t elapsed = timestamp - pulse_us;
        if (seen && elapsed < minimum_interval) {
            ++rejected;
            return;
        }
        interval_us = seen && elapsed <= timeout_us ? elapsed : 0;
        pulse_us = timestamp;
        seen = true;
    }

    void expire(uint32_t timestamp) {
        if (seen && timestamp - pulse_us > timeout_us) {
            seen = false;
            interval_us = 0;
        }
    }

    double speed(uint32_t timestamp, double distance_per_pulse_m) const {
        if (!interval_us || timestamp - pulse_us > timeout_us) {
            return 0;
        }
        return distance_per_pulse_m * 1000000 / interval_us;
    }
};

}  // namespace telemetry

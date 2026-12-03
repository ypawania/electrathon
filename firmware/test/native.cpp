#include "../shared/calculations.h"
#include "../shared/protocol.h"

#include <cassert>
#include <cstdio>
#include <cstring>

void print(const uint8_t *data, size_t size) {
    for (size_t index = 0; index < size; ++index) {
        std::printf("%02x", static_cast<unsigned>(data[index]));
    }
    std::puts("");
}

int main(int argc, char **argv) {
    assert(argc == 2);
    using namespace telemetry;
    Packet sample;
    sample.protocol_version = 1;
    sample.message_type = 1;
    sample.vehicle_id = 42;
    sample.boot_id = 1234;
    sample.sequence = 65535;
    sample.uptime_ms = 123456;
    sample.speed_cm_s = 1250;
    sample.voltage_mV = 11800;
    sample.current_dA = 235;
    sample.battery_temp_cC = 2840;
    sample.accel_long_mg = -90;
    sample.accel_lat_mg = 132;
    sample.yaw_rate_cdeg_s = -350;
    sample.energy_used_dWh = 18;
    sample.status_flags = 31;
    const auto bytes = encode(sample);
    print(bytes.data(), bytes.size());
    const auto usb = frame(bytes, 4294967290, -308, -13);
    print(usb.data(), usb.size());

    Payload golden{};
    assert(std::strlen(argv[1]) == golden.size() * 2);
    for (size_t index = 0; index < golden.size(); ++index) {
        unsigned byte;
        assert(std::sscanf(argv[1] + index * 2, "%2x", &byte) == 1);
        golden[index] = byte;
    }
    Packet decoded;
    assert(decode(golden.data(), golden.size(), decoded));
    assert(encode(decoded) == golden);
    golden[14] ^= 1;
    assert(!decode(golden.data(), golden.size(), decoded));
    assert(!decode(bytes.data(), bytes.size() - 1, decoded));
    assert(crc32(reinterpret_cast<const uint8_t *>("123456789"), 9) == 0xcbf43926);

    Wheel wheel;
    wheel.pulse(UINT32_MAX - 49, 30);
    wheel.pulse(14, 30);
    wheel.pulse(25, 30);
    assert(wheel.interval_us == 64 && wheel.rejected == 1);
    assert(std::abs(wheel.speed(30, 1.0) - 15625.0) < 0.001);
    wheel.expire(3000000);
    assert(wheel.speed(3000000, 1.0) == 0 && !wheel.seen);
    wheel.pulse(3000000, 30);
    assert(wheel.speed(3000000, 1.0) == 0);

    Energy energy;
    energy.sample(UINT32_MAX - 29, true, 12, 10);
    energy.sample(30, true, 12, 20);
    assert(std::abs(energy.amp_hours - 15.0 * 60 / 3600000) < 1e-8);
    assert(std::abs(energy.watt_hours - 180.0 * 60 / 3600000) < 1e-8);
    const auto accumulated = energy.watt_hours;
    energy.sample(250, true, 12, 20);
    assert(energy.gap && energy.watt_hours == accumulated);
    energy.sample(300, false, 0, 0);
    energy.sample(350, true, 12, 20);
    assert(energy.watt_hours == accumulated);

    uint16_t flags = 0;
    assert(quantize<int16_t>(-42.51, flags) == -43 && flags == 0);
    assert(quantize<uint16_t>(-1, flags) == 0 && flags == RANGE_OR_GAP);
    assert(quantize<int16_t>(1e8, flags) == INT16_MAX);
}

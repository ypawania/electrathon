#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <type_traits>

namespace telemetry {

constexpr size_t packet_size = 40;
constexpr size_t body_size = 36;
constexpr size_t envelope_size = 48;
constexpr size_t frame_size = envelope_size + 2;

enum Status : uint16_t {
    SPEED_VALID = 1 << 0,
    VOLTAGE_VALID = 1 << 1,
    CURRENT_VALID = 1 << 2,
    TEMPERATURE_VALID = 1 << 3,
    IMU1_VALID = 1 << 4,
    LAP_VALID = 1 << 5,
    LOGGER_VALID = 1 << 6,
    RANGE_OR_GAP = 1 << 7,
    IMU2_VALID = 1 << 8,
};

struct Packet {
#define FIELD(type, name, offset) type name{};
#include "fields.inc"
#undef FIELD
};

template <typename T>
void put(uint8_t *destination, T value) {
    using U = typename std::make_unsigned<T>::type;
    const auto bits = static_cast<U>(value);
    for (size_t index = 0; index < sizeof(T); ++index) {
        destination[index] = (bits >> (8 * index)) & 0xff;
    }
}

template <typename T>
T get(const uint8_t *source) {
    using U = typename std::make_unsigned<T>::type;
    U bits = 0;
    for (size_t index = 0; index < sizeof(T); ++index) {
        bits |= static_cast<U>(source[index]) << (8 * index);
    }
    if (std::is_signed<T>::value && bits > std::numeric_limits<T>::max()) {
        return static_cast<T>(-1 - static_cast<int64_t>(static_cast<U>(~bits)));
    }
    return static_cast<T>(bits);
}

inline uint32_t crc32(const uint8_t *data, size_t size) {
    uint32_t crc = 0xffffffff;
    for (size_t index = 0; index < size; ++index) {
        crc ^= data[index];
        for (unsigned bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
        }
    }
    return ~crc;
}

using Payload = std::array<uint8_t, packet_size>;

inline Payload encode(const Packet &packet) {
    Payload data{};
#define FIELD(type, name, offset) put(data.data() + offset, packet.name);
#include "fields.inc"
#undef FIELD
    put(data.data() + body_size, crc32(data.data(), body_size));
    return data;
}

inline bool decode(const uint8_t *data, size_t size, Packet &packet) {
    if (size != packet_size || data[0] != 1 || data[1] != 1 ||
        get<uint32_t>(data + body_size) != crc32(data, body_size) ||
        (get<uint16_t>(data + 34) & 0xfe00)) {
        return false;
    }
#define FIELD(type, name, offset) packet.name = get<type>(data + offset);
#include "fields.inc"
#undef FIELD
    return true;
}

// The envelope is always shorter than a maximal 254-byte COBS run.
inline std::array<uint8_t, frame_size> frame(
    const Payload &payload, uint32_t received_ms, int16_t rssi, int8_t snr
) {
    std::array<uint8_t, envelope_size> envelope{};
    put(envelope.data(), received_ms);
    put(envelope.data() + 4, rssi);
    put(envelope.data() + 6, snr);
    envelope[7] = 1;
    for (size_t index = 0; index < packet_size; ++index) {
        envelope[index + 8] = payload[index];
    }

    std::array<uint8_t, frame_size> output{};
    size_t code_index = 0;
    size_t index = 1;
    uint8_t code = 1;
    for (uint8_t byte : envelope) {
        if (byte == 0) {
            output[code_index] = code;
            code_index = index++;
            code = 1;
        } else {
            output[index++] = byte;
            ++code;
        }
    }
    output[code_index] = code;
    return output;
}

}  // namespace telemetry

#pragma once

#include <Arduino.h>
#include <RadioLib.h>

#include "pins.h"
#include "protocol.h"

// Set in a local build profile only after approving the frequency, power,
// antenna, TCXO voltage and RF-switch truth table for this module revision.
#ifndef TELEMETRY_ENABLE_RF
#define TELEMETRY_ENABLE_RF 0
#endif

#if TELEMETRY_ENABLE_RF
#if !defined(TELEMETRY_FREQ_MHZ) || !defined(TELEMETRY_POWER_DBM) || \
    !defined(TELEMETRY_TCXO_V) || !defined(TELEMETRY_TXEN_HIGH_IN_TX)
#error "Configure verified carrier, power, TCXO and RF switch before enabling RF"
#endif

namespace telemetry {
inline int16_t begin_radio(SX1262 &radio) {
    static const uint32_t switch_pins[] = {
        pins::RADIO_TXEN, pins::RADIO_RXEN, RADIOLIB_NC, RADIOLIB_NC, RADIOLIB_NC
    };
    constexpr uint32_t tx = TELEMETRY_TXEN_HIGH_IN_TX ? HIGH : LOW;
    constexpr uint32_t rx = TELEMETRY_TXEN_HIGH_IN_TX ? LOW : HIGH;
    static const Module::RfSwitchMode_t switch_modes[] = {
        {Module::MODE_IDLE, {LOW, LOW}},
        {Module::MODE_RX, {rx, tx}},
        {Module::MODE_TX, {tx, rx}},
        END_OF_MODE_TABLE
    };
    radio.setRfSwitchTable(switch_pins, switch_modes);
    auto state = radio.begin(TELEMETRY_FREQ_MHZ, 125.0, 7, 5,
        RADIOLIB_SX126X_SYNC_WORD_PRIVATE, TELEMETRY_POWER_DBM, 8, TELEMETRY_TCXO_V);
    if (state != RADIOLIB_ERR_NONE) {
        return state;
    }
    state = radio.setDio2AsRfSwitch(false);
    if (state != RADIOLIB_ERR_NONE) {
        return state;
    }
    state = radio.setCRC(true);
    if (state != RADIOLIB_ERR_NONE) {
        return state;
    }
    // Fixed-length implicit mode requires both radios to use PHY CRC.
    return radio.implicitHeader(packet_size);
}
}  // namespace telemetry
#endif

inline void begin_spi() {
    pinMode(pins::RADIO_CS, OUTPUT);
    digitalWrite(pins::RADIO_CS, HIGH);
    pinMode(pins::SD_CS, OUTPUT);
    digitalWrite(pins::SD_CS, HIGH);
    SPI.begin(pins::SCK, pins::MISO, pins::MOSI);
}

#include "../shared/calculations.h"
#include "../shared/protocol.h"
#include "../shared/radio.h"
#include "../shared/watchdog.h"

#include <esp_system.h>
#include <algorithm>

#if TELEMETRY_ENABLE_RF
static SX1262 radio = new Module(
    pins::RADIO_CS, pins::RADIO_IRQ, pins::RADIO_RESET, pins::RADIO_BUSY,
        SPI, SPISettings(2000000, MSBFIRST, SPI_MODE0));
static bool radio_ready = false;
static uint32_t last_attempt_ms = 0;
#endif
static bool watchdog = false;
static uint32_t packets = 0;
static uint32_t crc_errors = 0;
static uint32_t radio_errors = 0;
static uint32_t bad_length = 0;
static uint32_t usb_drops = 0;

void setup() {
    Serial.begin(115200);
    Serial0.begin(115200, SERIAL_8N1, pins::UART_RX, pins::UART_TX);
    Serial0.printf("receiver reset=%d rf_enabled=%d\n", esp_reset_reason(), TELEMETRY_ENABLE_RF);
    begin_spi();
    watchdog = initialize_watchdog() && subscribe_watchdog();
    if (!watchdog) {
        Serial0.println("receiver task watchdog unavailable");
    }
    Serial.setTxTimeoutMs(20);
#if TELEMETRY_ENABLE_RF
    last_attempt_ms = millis() - 5000;
#endif
}

void loop() {
    if (watchdog) {
        esp_task_wdt_reset();
    }
    static uint32_t last_status_ms = 0;
    const uint32_t now = millis();
#if TELEMETRY_ENABLE_RF
    if (!radio_ready && now - last_attempt_ms >= 5000) {
        last_attempt_ms = now;
        radio_ready = telemetry::begin_radio(radio) == RADIOLIB_ERR_NONE &&
                      radio.startReceive() == RADIOLIB_ERR_NONE;
        if (!radio_ready) {
            ++radio_errors;
        }
    }
    if (radio_ready && digitalRead(pins::RADIO_IRQ)) {
        const auto length = radio.getPacketLength();
        uint8_t buffer[256]{};
        const auto state = radio.readData(buffer, length <= 255 ? length : 255);
        if (state == RADIOLIB_ERR_CRC_MISMATCH) {
            ++crc_errors;
        } else if (state != RADIOLIB_ERR_NONE) {
            ++radio_errors;
        } else if (length != telemetry::packet_size) {
            ++bad_length;
        } else {
            telemetry::Payload payload;
            std::copy_n(buffer, payload.size(), payload.begin());
            uint16_t flags = 0;
            const auto rssi = telemetry::quantize<int16_t>(4 * radio.getRSSI(), flags);
            const auto snr = telemetry::quantize<int8_t>(4 * radio.getSNR(), flags);
            const auto frame = telemetry::frame(payload, now, rssi, snr);
            ++packets;
            if (Serial.availableForWrite() < static_cast<int>(frame.size()) ||
                Serial.write(frame.data(), frame.size()) != frame.size()) {
                ++usb_drops;
            }
        }
        radio_ready = radio.startReceive() == RADIOLIB_ERR_NONE;
        if (!radio_ready) {
            ++radio_errors;
        }
    }
#endif
    if (now - last_status_ms >= 5000) {
        last_status_ms = now;
        Serial0.printf("rx=%lu crc=%lu radio_errors=%lu length=%lu usb_drop=%lu\n",
            (unsigned long)packets, (unsigned long)crc_errors, (unsigned long)radio_errors,
            (unsigned long)bad_length, (unsigned long)usb_drops);
    }
    delay(1);
}

#include <Arduino.h>
#include <SD.h>
#include <esp_system.h>
#include <atomic>
#include <algorithm>

#include "../shared/radio.h"
#include "../shared/watchdog.h"
#include "sensors.h"

namespace {
struct LogRow {
    uint32_t time_ms = 0;
    uint32_t adc_ms = 0;
    uint32_t temperature_ms = 0;
    ImuSample imu[2];
    double speed = 0;
    float voltage = 0;
    float current = 0;
    float temperature = 0;
    double ah = 0;
    double wh = 0;
    uint16_t flags = 0;
    uint32_t wheel_rejects = 0;
    uint32_t i2c_errors = 0;
};

Sensors sensors;
telemetry::Wheel wheel;
portMUX_TYPE wheel_lock = portMUX_INITIALIZER_UNLOCKED;
uint16_t boot_id = 0;
uint16_t reset_reason = 0;
uint16_t sequence = 0;
QueueHandle_t log_queue = nullptr;
QueueHandle_t tx_queue = nullptr;
std::atomic<uint32_t> log_drops{0};
std::atomic<uint32_t> tx_drops{0};
std::atomic<bool> logger_ready{false};
bool wheel_seen = false;
bool sensor_watchdog = false;

void IRAM_ATTR wheel_interrupt() {
    const auto now = micros();
    portENTER_CRITICAL_ISR(&wheel_lock);
    wheel.pulse(now, vehicle_config::minimum_pulse_us);
    portEXIT_CRITICAL_ISR(&wheel_lock);
}

LogRow take_sample() {
    LogRow row;
    row.time_ms = millis();
    row.adc_ms = sensors.adc_ms;
    row.temperature_ms = sensors.temperature_ms;
    row.imu[0] = sensors.imu[0];
    row.imu[1] = sensors.imu[1];
    portENTER_CRITICAL(&wheel_lock);
    const auto now_us = micros();
    wheel_seen = wheel_seen || wheel.seen;
    wheel.expire(now_us);
    row.speed = wheel.speed(now_us, vehicle_config::meters_per_pulse);
    row.wheel_rejects = wheel.rejected;
    portEXIT_CRITICAL(&wheel_lock);
    row.voltage = sensors.voltage;
    row.current = sensors.current;
    row.temperature = sensors.temperature;
    row.ah = sensors.energy.amp_hours;
    row.wh = sensors.energy.watt_hours;
    row.i2c_errors = sensors.bus_errors;
    row.flags = (wheel_seen ? telemetry::SPEED_VALID : 0)
                | (sensors.voltage_valid ? telemetry::VOLTAGE_VALID : 0)
                | (sensors.current_valid ? telemetry::CURRENT_VALID : 0)
                | (sensors.temperature_valid ? telemetry::TEMPERATURE_VALID : 0)
                | (row.imu[0].valid ? telemetry::IMU1_VALID : 0)
                | (row.imu[1].valid ? telemetry::IMU2_VALID : 0)
                | (logger_ready.load() ? telemetry::LOGGER_VALID : 0)
                | ((sensors.analog_range_error || sensors.energy.gap || row.imu[0].clipped || row.imu[1].clipped) ? telemetry::RANGE_OR_GAP : 0);
    return row;
}

telemetry::Payload snapshot(const LogRow &row) {
    using telemetry::quantize;
    telemetry::Packet packet;
    packet.protocol_version = 1;
    packet.message_type = 1;
    packet.vehicle_id = vehicle_config::vehicle_id;
    packet.boot_id = boot_id;
    packet.sequence = sequence;
    packet.uptime_ms = row.time_ms;
    packet.status_flags = row.flags;
    if (row.flags & telemetry::SPEED_VALID) {
        packet.speed_cm_s = quantize<uint16_t>(row.speed * 100, packet.status_flags);
    }
    if (row.flags & telemetry::VOLTAGE_VALID) {
        packet.voltage_mV = quantize<uint16_t>(row.voltage * 1000, packet.status_flags);
    }
    if (row.flags & telemetry::CURRENT_VALID) {
        packet.current_dA = quantize<int16_t>(row.current * 10, packet.status_flags);
    }
    if (row.flags & telemetry::TEMPERATURE_VALID) {
        packet.battery_temp_cC = quantize<int16_t>(row.temperature * 100, packet.status_flags);
    }
    if (row.flags & telemetry::IMU1_VALID) {
        packet.accel_long_mg = quantize<int16_t>(row.imu[0].accel_g[0] * 1000, packet.status_flags);
        packet.accel_lat_mg = quantize<int16_t>(row.imu[0].accel_g[1] * 1000, packet.status_flags);
        packet.yaw_rate_cdeg_s = quantize<int16_t>(row.imu[0].gyro_deg_s[2] * 100, packet.status_flags);
    }
    packet.energy_used_dWh = quantize<uint16_t>(std::max(0.0, row.wh) * 10, packet.status_flags);
    return telemetry::encode(packet);
}

class Logger {
public:
    uint32_t errors = 0;
    void service(uint32_t now, uint32_t tx_errors) {
        if (!file && now - last_attempt >= 5000) {
            last_attempt = now;
            open();
        }
        LogRow row;
        // Limit writes per pass so even a backlog leaves time for radio IRQs.
        for (unsigned index = 0; index < 8 && xQueueReceive(log_queue, &row, 0); ++index) {
            if (!file || !write(row, tx_errors)) {
                ++log_drops;
                if (file) {
                    close_error();
                }
            }
        }
        if (file && now - last_flush >= 3000) {
            last_flush = now;
            file.flush();
            if (file.getWriteError()) {
                close_error();
            }
        }
    }

private:
    File file;
    uint32_t last_attempt = UINT32_MAX - 5000;
    uint32_t last_flush = 0;

    void open() {
        if (!SD.begin(pins::SD_CS, SPI, 4000000U)) {
            ++errors;
            return;
        }
        char name[28];
        for (unsigned fragment = 0; fragment < 100; ++fragment) {
            snprintf(name, sizeof(name), "/race-%04X-%02u.csv", boot_id, fragment);
            if (SD.exists(name)) {
                continue;
            }
            file = SD.open(name, FILE_WRITE);
            if (file && file.println(
                "schema,boot_id,reset_reason,calibration_version,current_calibrated,time_ms,adc_ms,temp_ms,"
                "speed_m_s,voltage_V,current_A,battery_temp_C,amp_hours,watt_hours,status_flags,"
                "imu1_us,imu1_ax_g,imu1_ay_g,imu1_az_g,imu1_gx_deg_s,imu1_gy_deg_s,imu1_gz_deg_s,"
                "imu2_us,imu2_ax_g,imu2_ay_g,imu2_az_g,imu2_gx_deg_s,imu2_gy_deg_s,imu2_gz_deg_s,"
                "wheel_rejects,i2c_errors,log_drops,tx_errors,tx_drops")) {
                logger_ready.store(true);
                return;
            }
            break;
        }
        close_error();
    }

    void close_error() {
        ++errors;
        logger_ready.store(false);
        if (file) {
            file.close();
        }
        SD.end();
    }

    bool write(const LogRow &row, uint32_t tx_errors) {
        char line[384];
        const auto &a = row.imu[0];
        const auto &b = row.imu[1];
        const int written = snprintf(line, sizeof(line),
            "1,%u,%u,%u,%u,%lu,%lu,%lu,%.3f,%.3f,%.3f,%.2f,%.7f,%.7f,%u,"
            "%lu,%.4f,%.4f,%.4f,%.3f,%.3f,%.3f,%lu,%.4f,%.4f,%.4f,%.3f,%.3f,%.3f,"
            "%lu,%lu,%lu,%lu,%lu\n",
            (unsigned)boot_id, (unsigned)reset_reason, vehicle_config::calibration_version,
            (unsigned)vehicle_config::lem_calibrated, (unsigned long)row.time_ms,
            (unsigned long)row.adc_ms, (unsigned long)row.temperature_ms,
            row.speed, row.voltage, row.current, row.temperature, row.ah, row.wh, (unsigned)row.flags,
            (unsigned long)a.time_us, a.accel_g[0], a.accel_g[1], a.accel_g[2],
            a.gyro_deg_s[0], a.gyro_deg_s[1], a.gyro_deg_s[2],
            (unsigned long)b.time_us, b.accel_g[0], b.accel_g[1], b.accel_g[2],
            b.gyro_deg_s[0], b.gyro_deg_s[1], b.gyro_deg_s[2],
            (unsigned long)row.wheel_rejects, (unsigned long)row.i2c_errors,
            (unsigned long)log_drops.load(), (unsigned long)tx_errors, (unsigned long)tx_drops.load());
        return written > 0 && static_cast<size_t>(written) < sizeof(line)
            && file.write(reinterpret_cast<const uint8_t *>(line), written) == static_cast<size_t>(written)
            && !file.getWriteError();
    }
};

void spi_worker(void *) {
    const bool watchdog = subscribe_watchdog();
    if (!watchdog) {
        Serial0.println("SPI task watchdog unavailable");
    }
    begin_spi();
    Logger logger;
    uint32_t tx_errors = 0;
    uint32_t last_status_ms = 0;
#if TELEMETRY_ENABLE_RF
    SX1262 radio = new Module(pins::RADIO_CS, pins::RADIO_IRQ, pins::RADIO_RESET, pins::RADIO_BUSY,
        SPI, SPISettings(2000000, MSBFIRST, SPI_MODE0));
    bool ready = false;
    bool sending = false;
    uint32_t send_ms = 0;
    uint32_t last_radio_init = UINT32_MAX - 5000;
#endif
    for (;;) {
        if (watchdog) {
            esp_task_wdt_reset();
        }
        const auto now = millis();
#if TELEMETRY_ENABLE_RF
        if (!ready && now - last_radio_init >= 5000) {
            last_radio_init = now;
            ready = telemetry::begin_radio(radio) == RADIOLIB_ERR_NONE;
            if (!ready) {
                ++tx_errors;
            }
        }
        if (sending && (digitalRead(pins::RADIO_IRQ) || now - send_ms >= 350)) {
            const bool irq = digitalRead(pins::RADIO_IRQ);
            const bool finished = radio.finishTransmit() == RADIOLIB_ERR_NONE;
            if (!irq || !finished) {
                ++tx_errors;
                ready = false;
            }
            sending = false;
        }
        telemetry::Payload next;
        if (xQueueReceive(tx_queue, &next, 0)) {
            if (!ready || sending) {
                ++tx_drops;
            } else {
                sending = radio.startTransmit(next.data(), next.size()) == RADIOLIB_ERR_NONE;
                if (sending) {
                    send_ms = millis();
                } else {
                    ++tx_errors;
                    ready = false;
                }
            }
        }
#endif
        logger.service(now, tx_errors);
        if (now - last_status_ms >= 5000) {
            last_status_ms = now;
            Serial0.printf("sd_errors=%lu sd_drops=%lu tx_errors=%lu tx_drops=%lu\n",
                (unsigned long)logger.errors, (unsigned long)log_drops.load(),
                (unsigned long)tx_errors, (unsigned long)tx_drops.load());
        }
        delay(1);
    }
}
}  // namespace

void setup() {
    Serial0.begin(115200, SERIAL_8N1, pins::UART_RX, pins::UART_TX);
    boot_id = static_cast<uint16_t>(esp_random());
    reset_reason = esp_reset_reason();
    Serial0.printf("vehicle boot=%u reset=%u rf_enabled=%d\n",
        (unsigned)boot_id, (unsigned)reset_reason, TELEMETRY_ENABLE_RF);
    pinMode(pins::WHEEL, INPUT);
    attachInterrupt(pins::WHEEL, wheel_interrupt, FALLING);
    sensors.begin();
    log_queue = xQueueCreate(128, sizeof(LogRow));
#if TELEMETRY_ENABLE_RF
    tx_queue = xQueueCreate(1, sizeof(telemetry::Payload));
#endif
    sensor_watchdog = initialize_watchdog() && subscribe_watchdog();
    if (!sensor_watchdog) {
        Serial0.println("sensor task watchdog unavailable");
    }
    if (log_queue && (!TELEMETRY_ENABLE_RF || tx_queue)) {
        if (xTaskCreatePinnedToCore(spi_worker, "telemetry_spi", 8192, nullptr, 1, nullptr, 0) != pdPASS) {
            Serial0.println("SPI worker unavailable");
            vQueueDelete(log_queue);
            log_queue = nullptr;
            if (tx_queue) {
                vQueueDelete(tx_queue);
                tx_queue = nullptr;
            }
        }
    } else {
        Serial0.println("SPI queues unavailable");
        if (log_queue) {
            vQueueDelete(log_queue);
            log_queue = nullptr;
        }
        if (tx_queue) {
            vQueueDelete(tx_queue);
            tx_queue = nullptr;
        }
    }
}

void loop() {
    if (sensor_watchdog) {
        esp_task_wdt_reset();
    }
    static uint32_t imu_ms = 0;
    const uint32_t now = millis();
    sensors.poll(now);
    if (now - imu_ms >= 10) {
        imu_ms = now;
        sensors.sample_imus(now);
        auto row = take_sample();
        if (log_queue && !xQueueSend(log_queue, &row, 0)) {
            ++log_drops;
        }
    }
#if TELEMETRY_ENABLE_RF
    static uint32_t tx_ms = 0;
    const auto slots = (now - tx_ms) / vehicle_config::telemetry_period_ms;
    if (tx_queue && slots) {
        tx_ms += slots * vehicle_config::telemetry_period_ms;
        sequence += slots;
        tx_drops += slots - 1;
        telemetry::Payload dropped;
        if (xQueueReceive(tx_queue, &dropped, 0)) {
            ++tx_drops;
        }
        auto payload = snapshot(take_sample());
        xQueueOverwrite(tx_queue, &payload);
    }
#endif
    delay(1);
}

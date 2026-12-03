#pragma once

#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_ADS1X15.h>
#include <Adafruit_MPU6050.h>
#include <DallasTemperature.h>
#include <OneWire.h>

#include "../shared/calculations.h"
#include "../shared/pins.h"
#include "../shared/protocol.h"
#include "config.h"

struct ImuSample {
    uint32_t time_us = 0;
    float accel_g[3]{};
    float gyro_deg_s[3]{};
    bool valid = false;
    bool clipped = false;
};

class Sensors {
public:
    ImuSample imu[2];
    telemetry::Energy energy;
    float voltage = 0;
    float current = 0;
    float temperature = 0;
    bool voltage_valid = false;
    bool current_valid = false;
    bool temperature_valid = false;
    uint32_t adc_ms = 0;
    uint32_t temperature_ms = 0;
    bool analog_range_error = false;
    uint32_t bus_errors = 0;

    void begin() {
        Wire.begin(pins::SDA, pins::SCL, 400000);
        Wire.setTimeOut(4);
        ads.setGain(GAIN_ONE);
        temperatures.begin();
        temperatures.setWaitForConversion(false);
        start_temperature(millis());
    }

    void sample_imus(uint32_t now) {
        for (unsigned index = 0; index < 2; ++index) {
            sample_imu(index, now);
        }
    }

    void poll(uint32_t now) {
        poll_adc(now);
        const auto elapsed = now - conversion_ms;
        if (!temperature_read && elapsed >= 750) {
            const float candidate = temperature_requested ? temperatures.getTempC(temperature_address)
                                                          : DEVICE_DISCONNECTED_C;
            temperature_valid = std::isfinite(candidate) && candidate >= -55 && candidate <= 125;
            temperature = temperature_valid ? candidate : 0;
            temperature_ms = millis();
            temperature_read = true;
        }
        if (elapsed >= 1000) {
            start_temperature(now);
        }
    }

private:
    static constexpr uint8_t adc_address = 0x48;
    static constexpr uint8_t imu_addresses[2] = {0x68, 0x69};
    bool imu_configured[2]{};
    uint32_t last_imu_init[2] = {UINT32_MAX - 2000, UINT32_MAX - 2000};
    Adafruit_ADS1115 ads;
    OneWire one_wire{pins::ONE_WIRE};
    DallasTemperature temperatures{&one_wire};
    uint32_t conversion_ms = 0;
    bool temperature_read = false;
    bool temperature_requested = false;
    DeviceAddress temperature_address{};
    uint32_t adc_cycle_ms = UINT32_MAX - 50;
    uint32_t adc_started_ms = 0;
    int adc_channel = -1;
    float adc_input[3]{};

    bool write_register(uint8_t address, uint8_t reg, const uint8_t *bytes, size_t length) {
        Wire.beginTransmission(address);
        Wire.write(reg);
        Wire.write(bytes, length);
        if (Wire.endTransmission() == 0) {
            return true;
        }
        ++bus_errors;
        return false;
    }

    bool write_register(uint8_t address, uint8_t reg, uint8_t value) {
        return write_register(address, reg, &value, 1);
    }

    bool read_register(uint8_t address, uint8_t reg, uint8_t *output, size_t length) {
        Wire.beginTransmission(address);
        Wire.write(reg);
        if (Wire.endTransmission(false) != 0 || Wire.requestFrom(address, length, true) != length) {
            while (Wire.available()) {
                Wire.read();
            }
            ++bus_errors;
            return false;
        }
        for (size_t index = 0; index < length; ++index) {
            output[index] = Wire.read();
        }
        return true;
    }

    bool configure_imu(uint8_t address) {
        uint8_t identity;
        if (!read_register(address, MPU6050_WHO_AM_I, &identity, 1)) {
            return false;
        }
        if (identity != MPU6050_DEVICE_ID) {
            ++bus_errors;
            return false;
        }
        // DLPF enabled gives a 1 kHz base sample rate. Divide by ten.
        return write_register(address, MPU6050_PWR_MGMT_1, 0x01)
            && write_register(address, MPU6050_CONFIG, 3)
            && write_register(address, MPU6050_SMPLRT_DIV, 9)
            && write_register(address, MPU6050_ACCEL_CONFIG, vehicle_config::imu_acceleration_range << 3)
            && write_register(address, MPU6050_GYRO_CONFIG, vehicle_config::imu_gyro_range << 3);
    }

    static int read_signed_be(const uint8_t *bytes) {
        const int result = bytes[0] * 256 + bytes[1];
        return result >= 32768 ? result - 65536 : result;
    }

    void sample_imu(unsigned index, uint32_t now) {
        auto &sample = imu[index];
        const uint8_t address = imu_addresses[index];
        if (!imu_configured[index]) {
            if (now - last_imu_init[index] >= 2000) {
                last_imu_init[index] = now;
                imu_configured[index] = configure_imu(address);
            }
            return;
        }
        uint8_t data[14];
        const auto sample_us = micros();
        if (!read_register(address, MPU6050_ACCEL_OUT, data, sizeof(data))) {
            imu_configured[index] = false;
            sample = {};
            return;
        }
        sample.time_us = sample_us;
        sample.valid = true;
        sample.clipped = false;
        for (unsigned axis = 0; axis < 3; ++axis) {
            const int raw_accel = read_signed_be(data + 2 * axis);
            const int raw_gyro = read_signed_be(data + 8 + 2 * axis);
            sample.clipped |= std::abs(raw_accel) >= INT16_MAX || std::abs(raw_gyro) >= INT16_MAX;
            sample.accel_g[axis] =
                raw_accel / vehicle_config::acceleration_lsb_g
                - vehicle_config::imu_accel_offsets_g[index][axis];
            sample.gyro_deg_s[axis] =
                raw_gyro / vehicle_config::gyro_lsb_deg_s
                - vehicle_config::imu_gyro_offsets_deg_s[index][axis];
        }
    }

    bool start_adc(int channel, uint32_t now) {
        const uint16_t config = ADS1X15_REG_CONFIG_OS_SINGLE
                               | MUX_BY_CHANNEL[channel] | GAIN_ONE
                               | ADS1X15_REG_CONFIG_MODE_SINGLE
                               | RATE_ADS1115_475SPS | ADS1X15_REG_CONFIG_CQUE_NONE;
        const uint8_t bytes[] = {static_cast<uint8_t>(config >> 8), static_cast<uint8_t>(config)};
        if (!write_register(adc_address, ADS1X15_REG_POINTER_CONFIG, bytes, sizeof(bytes))) {
            invalidate_adc(now);
            return false;
        }
        adc_channel = channel;
        adc_started_ms = now;
        return true;
    }

    void invalidate_adc(uint32_t now) {
        adc_channel = -1;
        voltage_valid = false;
        current_valid = false;
        voltage = current = 0;
        energy.sample(now, false, 0, 0);
    }

    void poll_adc(uint32_t now) {
        if (adc_channel < 0) {
            if (now - adc_cycle_ms >= 20) {
                adc_cycle_ms = now;
                start_adc(0, now);
            }
            return;
        }
        if (now - adc_started_ms < 2) {
            return;
        }
        uint8_t bytes[2];
        if (!read_register(adc_address, ADS1X15_REG_POINTER_CONFIG, bytes, sizeof(bytes))) {
            invalidate_adc(now);
            return;
        }
        if (!(bytes[0] & 0x80)) {
            if (now - adc_started_ms > 8) {
                ++bus_errors;
                invalidate_adc(now);
            }
            return;
        }
        if (!read_register(adc_address, ADS1X15_REG_POINTER_CONVERT, bytes, sizeof(bytes))) {
            invalidate_adc(now);
            return;
        }
        adc_input[adc_channel] = ads.computeVolts(read_signed_be(bytes));
        if (adc_channel < 2) {
            start_adc(adc_channel + 1, now);
            return;
        }
        adc_channel = -1;
        adc_ms = millis();
        voltage = adc_input[0] / vehicle_config::voltage_divider * vehicle_config::voltage_gain
            + vehicle_config::voltage_offset;
        voltage_valid = adc_input[0] >= -0.01 && voltage >= 0 && voltage <= 20;
        const float reference = adc_input[2];
        const float output = adc_input[1] / vehicle_config::current_divider;
        current = (output - reference - vehicle_config::current_offset_v)
            / vehicle_config::current_sensitivity_v_a;
        current_valid = reference >= 2.0 && reference <= 3.0 && output >= 0.5 && output <= 4.5
            && std::abs(current) <= vehicle_config::max_abs_current_a;
        analog_range_error = !voltage_valid || !current_valid;
        if (!voltage_valid) {
            voltage = 0;
        }
        if (!current_valid) {
            current = 0;
        }
        energy.sample(adc_ms, voltage_valid && current_valid, voltage, current);
    }

    void start_temperature(uint32_t now) {
        temperature_requested = temperatures.getAddress(temperature_address, 0)
            && !temperatures.readPowerSupply(temperature_address)
            && temperatures.requestTemperaturesByAddress(temperature_address);
        conversion_ms = now;
        temperature_read = false;
    }
};

constexpr uint8_t Sensors::imu_addresses[2];

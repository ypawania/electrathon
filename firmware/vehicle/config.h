#pragma once

#include <cstdint>

namespace vehicle_config {
constexpr uint16_t vehicle_id = 1;
constexpr unsigned calibration_version = 1;
constexpr bool lem_calibrated = false;
constexpr double loaded_tire_m = 1.45;
constexpr unsigned magnets = 1;
constexpr double maximum_speed_m_s = 40;
constexpr double meters_per_pulse = loaded_tire_m / magnets;
constexpr uint32_t minimum_pulse_us = meters_per_pulse * 1000000 / maximum_speed_m_s;
constexpr double voltage_divider = 15.0 / 115.0;
constexpr double voltage_gain = 1.0;
constexpr double voltage_offset = 0.0;
constexpr double current_divider = 0.6;
constexpr double current_offset_v = 0.0;
constexpr double current_sensitivity_v_a = 0.005333;
constexpr double max_abs_current_a = 150.0;
constexpr int imu_acceleration_range = 1;  // ±4 g
constexpr int imu_gyro_range = 1;          // ±500 °/s
constexpr double acceleration_scales[] = {16384, 8192, 4096, 2048};
constexpr double gyro_scales[] = {131, 65.5, 32.8, 16.4};
constexpr double acceleration_lsb_g = acceleration_scales[imu_acceleration_range];
constexpr double gyro_lsb_deg_s = gyro_scales[imu_gyro_range];
// Subtract offsets in native sensor units, then orient sensors X forward,
// Y left and Z up by mounting them to agree with the body axes.
constexpr double imu_accel_offsets_g[2][3]{};
constexpr double imu_gyro_offsets_deg_s[2][3]{};
#ifndef TELEMETRY_PERIOD_MS
#define TELEMETRY_PERIOD_MS 1000
#endif
constexpr uint32_t telemetry_period_ms = TELEMETRY_PERIOD_MS;
static_assert(telemetry_period_ms == 500 || telemetry_period_ms == 1000 ||
              telemetry_period_ms == 2000, "Choose 0.5, 1 or 2 Hz");
}  // namespace vehicle_config

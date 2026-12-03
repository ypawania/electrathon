# Electrathon telemetry

![Electric race car 843 on the course](docs/images/electrathon-car.png)

A telemetry and race analysis system I built for my school's electric vehicle team. It brings wheel speed, battery measurements, motion data, and radio diagnostics into a pit dashboard so the team can follow the car's condition and energy use during an endurance race.

This repository is a reconstruction from memory after I lost access to the original source and hardware. It includes the embedded firmware, ground station, dashboard, and analysis tools. The bundled demo uses synthetic telemetry. The reconstructed electronics and firmware have not been tested on the car.

![Electric vehicle race lineup with spectators beside the course](docs/images/electrathon-race-cropped.png)

## The system

The vehicle records detailed measurements locally and sends a compact snapshot to the pits over LoRa. A second ESP32 forwards received packets to a laptop over USB. The ground service validates the packets, stores sessions, estimates battery usage, and streams updates to the dashboard.

```mermaid
flowchart LR
  sensors["Wheel Hall · dual IMUs · battery V/I · case temperature"] --> vehicle["Vehicle ESP32-S3"]
  vehicle --> sd["High-rate microSD log"]
  vehicle --> tx["SX1262 radio"]
  tx -- "LoRa snapshot" --> receiver["SX1262 + pit ESP32-S3"]
  receiver -- "USB serial" --> ground["Python ground station"]
  demo["Seeded demo / recorded replay"] --> ground
  ground --> database[(SQLite sessions)]
  ground --> models["Battery estimate + pace advisory"]
  ground --> dashboard["React dashboard"]
  models --> dashboard
```

- **Race control** shows speed, battery voltage, current, power, estimated charge and runtime, race timing, and pace advice. Manual pit marks record laps and driver stops.
- **Diagnostics** shows sensor validity, primary IMU motion, packet loss estimates, RSSI/SNR, and reboot events. An SD log viewer compares recorded axes from both IMUs.
- **Session review** provides recorded traces, confirmed lap timing and energy, session selection, and CSV export.
- **Firmware** samples the sensors, integrates charge and energy, buffers SD writes, and serializes fixed-size telemetry. The receiver adds radio metadata and forwards a framed USB record.

The electronics collect information and provide advisory outputs. Driving decisions remain with the driver and pit crew.

## Run locally

Requires Python 3.11+, Node.js 22.12+, and npm. Run commands from the repository root.

```sh
make setup
make demo
```

Open **http://127.0.0.1:8000**. The default source is a deterministic synthetic vehicle stream, labeled **SIMULATED / NOT ACTUAL RACE DATA**. Use the source selector to switch to the bundled replay, change playback speed, or pause it. Mark a lap and open Session review to inspect its timing and estimated energy.

The launcher builds the dashboard and serves it alongside the API. Vite is used when installed, with an esbuild fallback. The standard-library HTTP server supports REST polling if FastAPI is unavailable.

```sh
# Replay the included synthetic recording at twice normal speed
TELEMETRY_SOURCE=replay TELEMETRY_REPLAY_RATE=2 ./scripts/dev.sh

# Replay an exported capture
TELEMETRY_SOURCE=replay TELEMETRY_REPLAY=/path/to/capture.csv ./scripts/dev.sh

# Exercise packet loss, corruption, duplicates, sensor loss, and a reboot
TELEMETRY_FAULT_DEMO=1 ./scripts/dev.sh

# Use the dependency-light server
TELEMETRY_OFFLINE=1 ./scripts/dev.sh
```

On Windows, install the Python packages and frontend dependencies with the commands in the Makefile, then run:

```sh
npm --prefix frontend run build
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

## Engineering decisions

**Two recording rates.** IMUs target about 100 Hz and electrical samples about 50 Hz onboard. Radio snapshots start at 1 Hz. The SD log retains both complete IMU streams while the pit display gets a smaller summary. The SPI worker handles queued SD records independently of the sensor loop. A missing card is reported through health flags and diagnostic counters.

**Small, self-contained packets.** A 40-byte fixed-point payload keeps the wire format explicit and limits airtime. Each snapshot can restore the latest state after a dropout. Sequence numbers, boot IDs, and separate vehicle and receiver clocks help identify gaps, duplicates, reboots, and delayed packets.

**Independent validation.** Radio CRC and application CRC protect different parts of the path. The ground station also checks versions, reserved flags, timestamps, and plausible sensor ranges. Sensor validity stays visible, and stale readings are removed from the current metric cards.

**Measured energy before prediction.** Charge and energy are integrated from current, voltage, and actual elapsed time. Battery percentage, remaining runtime, and pace advice are estimates with configurable assumptions. The mathematical planner works with a lookup curve; the demo curve is synthetic.

## Hardware

| Subsystem | Component |
|---|---|
| Vehicle and receiver MCU | ESP32-S3-DevKitC-1-N8R8; WROOM-1-N8R8 module in the integrated schematic |
| Motion | Two Adafruit MPU6050 breakouts at I²C addresses 0x68 and 0x69 |
| Wheel speed | TI DRV5023BIQLPG Hall switch |
| Electrical measurements | ADS1115; AIN0 battery divider, AIN1 scaled LEM output, AIN2 scaled LEM reference |
| Battery current | External LEM HO 150-S-0100 around one insulated battery cable |
| Battery case temperature | DS18B20 with 4.7 kΩ pull-up |
| Radio | Waveshare Core1262-HF SX1262 on both ends |
| Local recording | SPI microSD carrier |
| Vehicle power design | Protected 12 V branch, LMR33630ADDA 5 V buck, TLV76733 3.3 V LDO |
| Pit power | USB-powered receiver DevKitC |

The [BOM](hardware/bom.csv) records parts and sourcing notes. The [pin profile](hardware/pinmap.yaml) and [connection manifest](hardware/connectivity.csv) are machine-readable. The current conductor passes through the external transducer aperture; traction current stays outside the telemetry PCB. The LEM secondary electronics share the telemetry ground. ESP32 GPIOs use 3.3 V logic.

Both IMUs use X forward, Y left, and Z up. AD0 selects their two addresses. Keep the shared I²C wiring short and account for parallel breakout pull-ups. The wheel circumference, magnet count, offsets, and gains are configurable in `firmware/vehicle/config.h`.

<details>
<summary>GPIO and physical header mapping</summary>

The table uses manufacturer DevKitC v1.1 header numbering. Check the actual board revision and printed labels. The pit receiver uses the same SPI and radio GPIOs.

<!-- PINMAP:BEGIN -->
| Signal | GPIO | DevKitC header position and silkscreen | WROOM-1 pad | Suggested color |
|---|---:|---|---:|---|
| SDA | 8 | J1-12, label `8` | 12 | blue |
| SCL | 9 | J1-15, label `9` | 17 | violet |
| WHEEL | 4 | J1-4, label `4` | 4 | white |
| ONE_WIRE | 5 | J1-5, label `5` | 5 | gray |
| IMU1_INT | 6 | J1-6, label `6` | 6 | yellow |
| IMU2_INT | 7 | J1-7, label `7` | 7 | orange |
| MOSI | 11 | J1-17, label `11` | 19 | green |
| SCK | 12 | J1-18, label `12` | 20 | blue |
| MISO | 13 | J1-19, label `13` | 21 | violet |
| RADIO_CS | 10 | J1-16, label `10` | 18 | white |
| RADIO_IRQ | 14 | J1-20, label `14` | 22 | gray |
| RADIO_BUSY | 15 | J1-8, label `15` | 8 | yellow |
| RADIO_RESET | 16 | J1-9, label `16` | 9 | orange |
| RADIO_TXEN | 17 | J1-10, label `17` | 10 | green |
| RADIO_RXEN | 18 | J1-11, label `18` | 11 | blue |
| SD_CS | 21 | J3-18, label `21` | 23 | violet |
| POWER_GOOD | 39 | J3-9, label `39` | 32 | white |
| STATUS_LED | 41 | J3-7, label `41` | 34 | gray |
| USB_DM | 19 | J3-20, label `19` | 13 | yellow |
| USB_DP | 20 | J3-19, label `20` | 14 | orange |
| UART_TX | 43 | J3-2, label `TX` | 37 | green |
| UART_RX | 44 | J3-3, label `RX` | 36 | blue |
<!-- PINMAP:END -->

</details>

### Schematic source and images

Open [ev_telemetry.kicad_pro](hardware/kicad/ev_telemetry.kicad_pro) in KiCad, then open its Schematic Editor. The [pit receiver schematic](hardware/kicad/ground_receiver/ground_receiver.kicad_sch) is separate. The checked-in SVGs under `docs/schematics/` are generated connectivity and placement views. A native schematic image will be added when available.

In KiCad's Schematic Editor, use **File → Plot**, select SVG or PDF, and plot the sheet. With KiCad CLI installed, the equivalent export is:

```sh
mkdir -p /tmp/electrathon-schematic
kicad-cli sch export svg -o /tmp/electrathon-schematic/ hardware/kicad/ev_telemetry.kicad_sch
```

EasyEDA Pro also supports KiCad import. Import the project, inspect the symbols, labels, and connections, then export the schematic as an image or PDF. Import compatibility and visual layout need checking with these generated files. [EasyEDA KiCad import](https://prodocs.easyeda.com/en/import-export/import-kicad/index.html) · [EasyEDA image export](https://docs.easyeda.com/en/Export/Export-Schematic/)

The native PCB file is an unrouted placement draft. The portfolio's hardware illustration is the schematic. Native KiCad parsing, electrical checks, footprint review, and electrical behavior remain unverified in this reconstruction. Radio transmission defaults to disabled pending configuration of the exact module, antenna, frequency, power, TCXO, and RF switch polarity.

## Firmware and transport

```sh
python firmware/shared/generate.py --check
python firmware/test/run.py
pio run -d firmware -e vehicle -e receiver
```

The two PlatformIO environments target the ESP32-S3 with QIO flash and octal PSRAM. Sensors use independent scheduled services. DS18B20 conversion is asynchronous, wheel pulses have noise rejection and a timeout, and signed charge and energy integration skips invalid samples and excessive gaps. Integration resets on boot.

The SD logger writes schema-versioned CSV fragments with both IMUs, sensor timestamps, calibration identifiers, health flags, and error counters. Retain complete newline-terminated rows after an interrupted recording. Actual storage size depends on sample values and rate; roughly 420,000 rows are produced at 100 Hz over 70 minutes.

The default RF configuration is disabled in both images. The configured PHY target is 125 kHz bandwidth, SF7, coding rate 4/5, a fixed 40-byte implicit payload, and PHY CRC. A snapshot has approximately 82 ms calculated airtime under those assumptions. Supported packet intervals are 500, 1000, and 2000 ms. This is a design calculation, with physical radio performance still unmeasured.

<details>
<summary>Packet v1 and USB framing</summary>

All multibyte fields are little-endian. Signed fields use two's complement.

| Offset | Field | Type | Physical meaning / scale |
|---:|---|---|---|
| 0 | `protocol_version` | `uint8` | 1 |
| 1 | `message_type` | `uint8` | 1 = telemetry; reserve other IDs |
| 2 | `vehicle_id` | `uint16` | configured vehicle identifier |
| 4 | `boot_id` | `uint16` | session identifier that changes on reboot; document collision/wrap limits |
| 6 | `sequence` | `uint16` | increment for each transmitted application packet, modulo 65536 |
| 8 | `uptime_ms` | `uint32` | monotonic ms since vehicle boot, modulo 2^32 |
| 12 | `speed_cm_s` | `uint16` | wheel speed, centimeters per second |
| 14 | `voltage_mV` | `uint16` | battery terminal voltage, millivolts |
| 16 | `current_dA` | `int16` | battery-side current, deciamperes; sign convention documented |
| 18 | `battery_temp_cC` | `int16` | battery temperature, centi-°C |
| 20 | `accel_long_mg` | `int16` | longitudinal acceleration, milligravity |
| 22 | `accel_lat_mg` | `int16` | lateral acceleration, milligravity |
| 24 | `yaw_rate_cdeg_s` | `int16` | yaw angular velocity, centidegrees/second |
| 26 | `energy_used_dWh` | `uint16` | cumulative deci-watt-hours since session start |
| 28 | `lap_count` | `uint16` | onboard estimate; allow unknown via status flag |
| 30 | `current_lap_ms` | `uint32` | current lap elapsed ms; may be unavailable |
| 34 | `status_flags` | `uint16` | documented sensor-validity and system-health bit mask |
| 36 | `crc32` | `uint32` | standard specified CRC32 across first 36 bytes |

CRC-32/ISO-HDLC covers bytes 0–35, with reflected polynomial `0xEDB88320` and initial/final XOR `0xFFFFFFFF`. The [golden vector](contracts/golden_vectors.json) includes signed axes and a sequence at the wrap boundary. Positive current means battery discharge. Missing readings use zero with the corresponding validity bit clear. Quantization clamps and flags overflow.

Flag bits 0–6 indicate wheel, voltage, current, temperature, primary IMU, onboard lap estimate, and logger validity. Bit 7 indicates saturation or an integration gap. Bit 8 indicates secondary IMU validity. Higher bits are reserved. Vehicle uptime wraps modulo 2³² ms, and sequence and random boot ID use 16 bits. Boot ID collisions remain possible.

USB uses COBS with a zero delimiter. A decoded record contains exactly 48 bytes: receiver uptime (`uint32` ms), RSSI (`int16` quarter-dBm), SNR (`int8` quarter-dB), PHY CRC-valid marker (`uint8`, must equal 1), and the raw 40-byte packet. The decoder buffers partial reads, bounds record length, and recovers after a delimiter.

</details>

## Ground service and API

Serial, demo, and replay share the same validation and ingestion path. Accepted packets update the battery estimator and are stored in SQLite alongside session metadata and manual timing events. Sequence tracking rejects duplicate and late packets from the live state. Delivery is estimated from forward gaps over recent accepted packets. Link age drives live, degraded, stale, and disconnected states.

The API uses SI units with explicit suffixes, Unix receive timestamps, and distinct device clocks. Unavailable readings are null. `/api/state` and `/ws` share a versioned snapshot containing measurement, battery, pace, source provenance, and link health. Full frontend field definitions are in [types.ts](frontend/src/types.ts).

| Route | Purpose |
|---|---|
| GET `/api/state`, `/api/health`, `/api/config` | Current snapshot, diagnostics, and configuration |
| GET `/api/sessions` | Recent sessions |
| GET `/api/sessions/{id}/history` | Bounded measurement history |
| GET `/api/sessions/{id}/laps` | Confirmed manual lap events |
| GET `/api/sessions/{id}/export` | CSV including raw packets and receive metadata |
| POST `/api/source` | Select demo, serial, replay, or idle; optional replay rate |
| POST `/api/replay/pause` | Pause or resume replay |
| POST `/api/events` | Record a lap or driver stop |
| WS `/ws` | Live snapshots on FastAPI |

Configure a USB receiver with `TELEMETRY_SERIAL_PORT`, such as `/dev/ttyACM0` or `COM5`. Other settings include `TELEMETRY_DB`, `TELEMETRY_VEHICLE_ID`, `TELEMETRY_PACKET_INTERVAL`, `TELEMETRY_RACE_SECONDS`, and `TELEMETRY_SEED`. Replay accepts CSV/JSONL fields `packet_hex`, `receiver_ms`, `rssi_dbm`, and `snr_db`, or binary COBS captures. Preserve source provenance when exporting or importing synthetic captures.

## Battery estimation and pace planning

The default battery profile is an Interstate MTX-35 AGM with nominal 12 V and 55 Ah. The estimator uses trapezoidal integration of adjacent valid samples:

```text
delta_Ah = mean(current_A) × elapsed_s / 3600
delta_Wh = mean(voltage_V × current_A) × elapsed_s / 3600
```

Remaining charge depends on configured starting state and effective capacity. Recent smoothed power drives runtime estimates. Optional Peukert correction and resistance/cutoff parameters model rate effects and voltage sag. Set `TELEMETRY_BATTERY_PROFILE` to a JSON file matching `BatteryProfile` in `simulation/model.py`. Its default status is `UNCALIBRATED`. Real calibration requires reference voltage/current measurements, load tests, temperature records, and known controller limits.

The planner searches combinations of three pace levels under energy, remaining race time, uncertainty, voltage, and two driver-stop constraints. It maximizes complete laps, then prefers an earlier projected finish. Synthetic demo curves are clearly labeled. For real telemetry, set `TELEMETRY_PACE_MODEL` to a lookup fitted from imported measured sessions. Manual lap marks define lap boundaries; vehicle speed alone does not establish a completed lap.

## Measured data and research

The deterministic simulator works without hardware. The optional Gymnasium environment and SB3 DQN/PPO harness provide a path for future policy experiments. No policy has been trained or saved in this reconstruction.

```sh
python -m simulation --seed 42
python -m simulation.evaluate_rl --seeds 42 365 2026
```

Session import requires an explicit manifest with source `real`, session ID, lineage, calibration ID/status, timestamp quality, gap tolerance, race duration, energy budget, cutoff, and stop duration. Samples use monotonic `timestamp_s`, `voltage_v`, `current_a`, and optional temperature, speed, and dual IMU SI axes. Timing CSV uses `timestamp_s,driver_id,kind,timing_source,pace`, with paired `lap_start` and `lap_end` events. See the validation rules in `simulation/dataset.py` and examples constructed by its tests.

```sh
python -m firmware.convert_sd_log capture.csv --output samples.csv
python -m simulation.scripts.import_session --metadata session.json --samples samples.csv --timing markers.csv --dataset data/real
python -m simulation.scripts.extract_lap_features --dataset data/real --output data/laps.csv
python -m simulation.scripts.fit_lap_model --dataset data/real --output data/pace-model.json
```

Fitting requires calibrated real sessions. The optional training entry point rejects missing real data and holds out entire sessions before fitting. Policy training requires separately collected data and an explicit decision to run the research workflow.

## Tests and repository layout

```sh
./scripts/test.sh
```

The runner checks frontend state handling, type checking, lint, production build, packet decoding, fault recovery, SQLite ingestion, replay, battery math, strategy, dataset validation, SD conversion, and generated pin/CAD consistency. The native C++ test compares firmware bytes and COBS framing with the Python implementation. It requires a C++ compiler. GitHub Actions also declares firmware builds.

The full software suite passed outside the filesystem/network sandbox: 9 ground tests including FastAPI REST/WebSocket integration, 17 simulation and dataset tests including the Gymnasium checker, 2 SD conversion tests, and 4 frontend tests. Type checking, lint, the production esbuild bundle, and generation checks also passed. The sandbox caused the earlier FastAPI test-client hang. GitHub Actions also passed the software suite, native C++ protocol test, Vite production build, and both PlatformIO firmware builds for the vehicle and receiver. [Verified CI run](https://github.com/ypawania/electrathon/actions/runs/47194275098). Native KiCad checks, browser demonstration, and physical hardware behavior remain unverified.

| Directory | Contents |
|---|---|
| `firmware/` | Vehicle/receiver code, shared protocol, SD log converter, native tests |
| `backend/` | Source adapters, decoder, link tracking, SQLite, REST and WebSocket |
| `frontend/` | React/TypeScript dashboard and charting |
| `simulation/` | Battery model, planner, race environment, measured-data tools |
| `hardware/` | Pin profile, BOM, CAD source and reproducible connection generator |
| `contracts/` | Cross-language packet golden vector |
| `examples/synthetic/` | Bundled demo recording |
| `scripts/` | Local launcher and verification runner |

Regenerate shared definitions with `python firmware/shared/generate.py` and CAD artifacts with `python hardware/build_cad.py`. The packet table and GPIO table in this README are checked against those sources. Keep manual CAD changes synchronized with the generator before regenerating.

MIT licensed. Original project context comes from my school-team build; the files and commits here document the present reconstruction.

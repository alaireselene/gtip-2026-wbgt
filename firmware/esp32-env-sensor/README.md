# ESP32 Environment Sensor Firmware

ESP-IDF firmware for an ESP32 (ESP32-S3 also supported) with an **SHT3x**
temperature + humidity sensor over I²C (default). DHT11/DHT22 single-wire
sensors are supported as a build-time alternative. The device joins Wi-Fi,
syncs time via SNTP, and POSTs JSON telemetry to the WBGT pilot API every
15 seconds (configurable):

```
POST {SERVER_URL}/sensors/env-telemetry
X-Device-Token: {INGEST_TOKEN}
Content-Type: application/json

{
  "device_id": "env-sensor-01",
  "temperature_c": 29.5,
  "relative_humidity_percent": 65.0,
  "observed_at": "2026-08-27T02:11:00Z"   // omitted until SNTP is synced
}
```

The API stamps `received_at` server-side when `observed_at` is absent, so the
device clock is never trusted for freshness decisions.

## Wiring (SHT3x, default)

| SHT3x pin | ESP32 |
| --------- | ----- |
| VIN       | 3V3 |
| GND       | GND |
| SDA       | GPIO8 (configurable, `ENV_SENSOR_SHT3X_SDA_GPIO`) |
| SCL       | GPIO9 (configurable, `ENV_SENSOR_SHT3X_SCL_GPIO`) |
| ADDR      | GND (I²C address 0x44) or VIN (0x45) |

The internal pull-ups are enabled; long or noisy wires may need external
4.7 kΩ pull-ups on SDA/SCL. On an original ESP32, avoid GPIOs that are
strapping pins for your board layout if possible.

Alternative DHT wiring (only when `ENV_SENSOR_TYPE_DHT11`/`DHT22` is
selected): DATA → GPIO4 (configurable), VCC → 3V3, GND → GND, with a
4.7 kΩ–10 kΩ pull-up between DATA and 3V3.

## Build & flash

Requires ESP-IDF v6.x (developed and build-verified against v6.1; the code
uses the new I2C master driver and builds JSON without cJSON, both of which
older v5.x tooling may lack). The VS Code ESP-IDF extension works too — open
this folder as the project.

```bash
cd firmware/esp32-env-sensor
idf.py set-target esp32s3      # or esp32
idf.py menuconfig              # "Environment Sensor Configuration" menu
idf.py -p /dev/tty.usbmodem* flash monitor   # esp32s3 USB-JTAG/serial port
```

Configure in `menuconfig`:

- `ENV_SENSOR_WIFI_SSID` / `ENV_SENSOR_WIFI_PASSWORD` — Wi-Fi to join
- `ENV_SENSOR_SERVER_URL` — API base URL reachable from the device, e.g.
  `http://192.168.49.29:8000` (the `LAN_IP` from the repo root `.env`; the
  dev API binds `0.0.0.0:8000`)
- `ENV_SENSOR_DEVICE_ID` — must match `ENV_SENSOR_DEVICE_ID` on the API
- `ENV_SENSOR_INGEST_TOKEN` — must match `ENV_SENSOR_INGEST_TOKEN` on the API
- `Temperature/humidity sensor type` — SHT3x (default) or DHT11/DHT22
- SHT3x: `SDA GPIO`, `SCL GPIO`, `I2C address` (0x44 default, 0x45 if ADDR
  pin is tied high)
- DHT only: data GPIO
- `ENV_SENSOR_INTERVAL_SECONDS` — posting interval (default 15)

## Verifying the connection

1. In the serial monitor you should see:
   `env-sensor: telemetry accepted: 29.5 C, 65.0 % RH (HTTP 200)`
2. From the host:

```bash
# raw telemetry as received by the API (login session required)
curl -s -b /tmp/wbgt-cookies.txt http://127.0.0.1:8000/sensors/env-telemetry

# heat screening now derived from the device instead of emulated data
curl -s -b /tmp/wbgt-cookies.txt http://127.0.0.1:8000/heat | python3 -m json.tool
```

`/heat` should return `status: "available"`, `estimate: true`,
`model_version: "env-sensor-stull-wetbulb-v1"`, and a `measurement` block
whose `dry_bulb_c` / `relative_humidity_percent` match the sensor reading.

## Notes

- If telemetry stops arriving for longer than `ENV_SENSOR_MAX_AGE_MINUTES`
  (default 5), `/heat` degrades to `status: "unknown"` with reason
  `env_sensor_unavailable_or_stale` — it never silently falls back to
  emulated or remote weather data.
- Wet-bulb temperature is estimated from temperature + humidity (Stull 2011)
  and the globe temperature is assumed to equal air temperature, which is only
  valid for shaded/indoor deployments without radiant heat sources. The SHT3x
  readings feed this estimate directly; its ±0.2 °C / ±2 % RH accuracy is a
  meaningful upgrade over DHT-class sensors.

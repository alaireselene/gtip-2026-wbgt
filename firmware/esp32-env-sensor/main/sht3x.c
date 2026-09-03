// Minimal single-shot driver for Sensirion SHT3x temperature/humidity sensors
// over I2C (datasheet section 4.13: 0x2C06 = high repeatability, clock
// stretching enabled).

#include "sht3x.h"

#include <stdint.h>

#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define SHT3X_TAG "sht3x"

#define SHT3X_I2C_FREQ_HZ 100000
#define SHT3X_CMD_MEASURE_MSB 0x2C
#define SHT3X_CMD_MEASURE_LSB 0x06
// High-repeatability single-shot conversions take up to 15.5 ms.
#define SHT3X_MEASURE_DELAY_MS 20
#define SHT3X_TIMEOUT_MS 100

static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_device;

esp_err_t sht3x_init(int sda_gpio, int scl_gpio)
{
    i2c_master_bus_config_t bus_config = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = sda_gpio,
        .scl_io_num = scl_gpio,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    esp_err_t result = i2c_new_master_bus(&bus_config, &s_bus);
    if (result != ESP_OK) {
        return result;
    }

    i2c_device_config_t device_config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = CONFIG_ENV_SENSOR_SHT3X_I2C_ADDR,
        .scl_speed_hz = SHT3X_I2C_FREQ_HZ,
    };
    result = i2c_master_bus_add_device(s_bus, &device_config, &s_device);
    if (result != ESP_OK) {
        i2c_del_master_bus(s_bus);
    }
    return result;
}

// CRC-8 with polynomial 0x31 and init 0xFF, as specified by Sensirion.
static uint8_t crc8(const uint8_t *data, size_t length)
{
    uint8_t crc = 0xFF;
    for (size_t index = 0; index < length; index++) {
        crc ^= data[index];
        for (int bit = 0; bit < 8; bit++) {
            crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x31) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

esp_err_t sht3x_measure(sht3x_reading_t *out, uint8_t address)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    if (address != CONFIG_ENV_SENSOR_SHT3X_I2C_ADDR) {
        return ESP_ERR_INVALID_ARG;
    }

    uint8_t command[2] = {SHT3X_CMD_MEASURE_MSB, SHT3X_CMD_MEASURE_LSB};
    esp_err_t result = i2c_master_transmit(s_device, command, sizeof(command), SHT3X_TIMEOUT_MS);
    if (result != ESP_OK) {
        ESP_LOGW(SHT3X_TAG, "measurement command rejected: %s", esp_err_to_name(result));
        return result;
    }
    vTaskDelay(pdMS_TO_TICKS(SHT3X_MEASURE_DELAY_MS));

    uint8_t frame[6] = {0};
    result = i2c_master_receive(s_device, frame, sizeof(frame), SHT3X_TIMEOUT_MS);
    if (result != ESP_OK) {
        ESP_LOGW(SHT3X_TAG, "reading measurement failed: %s", esp_err_to_name(result));
        return result;
    }

    if (crc8(frame, 2) != frame[2] || crc8(frame + 3, 2) != frame[5]) {
        ESP_LOGW(SHT3X_TAG, "CRC mismatch on measurement frame");
        return ESP_ERR_INVALID_CRC;
    }

    uint16_t raw_temperature = (uint16_t)((frame[0] << 8) | frame[1]);
    uint16_t raw_humidity = (uint16_t)((frame[3] << 8) | frame[4]);
    out->temperature_c = -45.0f + 175.0f * (float)raw_temperature / 65535.0f;
    out->relative_humidity_percent = 100.0f * (float)raw_humidity / 65535.0f;

    if (out->relative_humidity_percent < 0.0f || out->relative_humidity_percent > 100.0f ||
        out->temperature_c < -40.0f || out->temperature_c > 80.0f) {
        ESP_LOGW(SHT3X_TAG, "reading outside plausible range: %.1f C %.1f %%",
                 (double)out->temperature_c, (double)out->relative_humidity_percent);
        return ESP_ERR_INVALID_RESPONSE;
    }
    return ESP_OK;
}

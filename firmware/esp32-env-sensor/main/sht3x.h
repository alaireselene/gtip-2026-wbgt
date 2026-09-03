#pragma once

#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    float temperature_c;
    float relative_humidity_percent;
} sht3x_reading_t;

/**
 * Configure the I2C master bus used to talk to the SHT3x.
 */
esp_err_t sht3x_init(int sda_gpio, int scl_gpio);

/**
 * Run one single-shot high-repeatability measurement (clock stretching
 * enabled) and convert the raw counts to Celsius / percent RH.
 */
esp_err_t sht3x_measure(sht3x_reading_t *out, uint8_t address);

#ifdef __cplusplus
}
#endif

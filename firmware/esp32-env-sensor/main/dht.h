#pragma once

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    DHT_TYPE_DHT11,
    DHT_TYPE_DHT22,
} dht_type_t;

typedef struct {
    float temperature_c;
    float relative_humidity_percent;
} dht_reading_t;

/**
 * Configure the single-wire DHT data pin (open-drain with internal pull-up).
 */
esp_err_t dht_init(int gpio_num, dht_type_t type);

/**
 * Perform one full read cycle (start pulse + 40-bit frame + checksum).
 * Returns ESP_OK on a valid reading; ESP_ERR_TIMEOUT on bus errors and
 * ESP_ERR_INVALID_CRC on checksum mismatch.
 */
esp_err_t dht_read(dht_reading_t *out);

#ifdef __cplusplus
}
#endif

// Bit-banged single-wire reader for DHT11/DHT22 family sensors.
//
// Protocol: the host pulls the data line low for >= 18 ms, releases it, and
// the sensor answers with an 80 us low + 80 us high handshake followed by a
// 40-bit frame. Each bit is a 50 us low followed by a high pulse whose width
// encodes the value (~27 us = 0, ~70 us = 1).

#include "dht.h"

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define DHT_TAG "dht"

#define DHT_START_PULL_MS 20
#define DHT_WAIT_TIMEOUT_US 150
// High pulses longer than this are data-1 bits (0-bits are ~27 us, 1-bits ~70 us).
#define DHT_BIT_ONE_THRESHOLD_US 40

static int s_gpio = -1;
static dht_type_t s_type = DHT_TYPE_DHT22;

esp_err_t dht_init(int gpio_num, dht_type_t type)
{
    s_gpio = gpio_num;
    s_type = type;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << gpio_num,
        .mode = GPIO_MODE_INPUT_OUTPUT_OD,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    return gpio_config(&io);
}

static bool wait_level(int level, uint32_t *elapsed_us)
{
    int64_t start = esp_timer_get_time();
    while (gpio_get_level(s_gpio) != level) {
        int64_t elapsed = esp_timer_get_time() - start;
        if (elapsed > DHT_WAIT_TIMEOUT_US) {
            return false;
        }
    }
    if (elapsed_us != NULL) {
        *elapsed_us = (uint32_t)(esp_timer_get_time() - start);
    }
    return true;
}

esp_err_t dht_read(dht_reading_t *out)
{
    if (s_gpio < 0 || out == NULL) {
        return ESP_ERR_INVALID_STATE;
    }

    // Start signal: hold the line low, then release it.
    gpio_set_level(s_gpio, 0);
    vTaskDelay(pdMS_TO_TICKS(DHT_START_PULL_MS));

    uint8_t data[5] = {0};
    portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
    taskENTER_CRITICAL(&mux);

    gpio_set_level(s_gpio, 1);

    esp_err_t result = ESP_OK;
    // Sensor response: ~80 us low, ~80 us high, then 40 data bits.
    if (!wait_level(0, NULL) || !wait_level(1, NULL) || !wait_level(0, NULL)) {
        result = ESP_ERR_TIMEOUT;
    }

    for (int bit = 0; bit < 40 && result == ESP_OK; bit++) {
        if (!wait_level(1, NULL)) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        uint32_t high_us = 0;
        if (!wait_level(0, &high_us)) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        if (high_us > DHT_BIT_ONE_THRESHOLD_US) {
            data[bit / 8] |= 1 << (7 - bit % 8);
        }
    }

    taskEXIT_CRITICAL(&mux);

    if (result != ESP_OK) {
        ESP_LOGW(DHT_TAG, "read failed: no response or bus timeout");
        return result;
    }

    uint8_t checksum = (uint8_t)(data[0] + data[1] + data[2] + data[3]);
    if (checksum != data[4]) {
        ESP_LOGW(DHT_TAG, "checksum mismatch: got %u expected %u", data[4], checksum);
        return ESP_ERR_INVALID_CRC;
    }

    if (s_type == DHT_TYPE_DHT11) {
        out->relative_humidity_percent = (float)data[0];
        out->temperature_c = (float)data[2];
    } else {
        out->relative_humidity_percent = (float)((data[0] << 8) | data[1]) / 10.0f;
        int16_t raw_temperature = (int16_t)(((data[2] & 0x7F) << 8) | data[3]);
        out->temperature_c = (float)raw_temperature / 10.0f;
        if (data[2] & 0x80) {
            out->temperature_c = -out->temperature_c;
        }
    }

    if (out->relative_humidity_percent < 0.0f || out->relative_humidity_percent > 100.0f ||
        out->temperature_c < -40.0f || out->temperature_c > 80.0f) {
        ESP_LOGW(DHT_TAG, "reading outside plausible range: %.1f C %.1f %%",
                 (double)out->temperature_c, (double)out->relative_humidity_percent);
        return ESP_ERR_INVALID_RESPONSE;
    }
    return ESP_OK;
}

// ESP32 environment sensor: reads an SHT3x (I2C) or DHT11/DHT22 (single-wire)
// and POSTs JSON telemetry to the WBGT pilot API at /sensors/env-telemetry.

#include <stdio.h>
#include <string.h>
#include <time.h>

#include "dht.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_sntp.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "sht3x.h"

#define TAG "env-sensor"

#define WIFI_CONNECTED_BIT BIT0
#define WIFI_MAX_RETRIES 10
#define SENSOR_READ_ATTEMPTS 3
#define TELEMETRY_PATH "/sensors/env-telemetry"

typedef struct {
    float temperature_c;
    float relative_humidity_percent;
} sensor_reading_t;

static EventGroupHandle_t s_wifi_events;
static int s_wifi_retry_count;

static void wifi_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_wifi_events, WIFI_CONNECTED_BIT);
        if (s_wifi_retry_count < WIFI_MAX_RETRIES) {
            s_wifi_retry_count++;
            esp_wifi_connect();
            ESP_LOGW(TAG, "Wi-Fi disconnected, reconnect attempt %d", s_wifi_retry_count);
        } else {
            ESP_LOGE(TAG, "Wi-Fi reconnect attempts exhausted; restarting");
            esp_restart();
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *event = (ip_event_got_ip_t *)data;
        ESP_LOGI(TAG, "connected, ip: " IPSTR, IP2STR(&event->ip_info.ip));
        s_wifi_retry_count = 0;
        xEventGroupSetBits(s_wifi_events, WIFI_CONNECTED_BIT);
    }
}

static void wifi_init_sta(void)
{
    s_wifi_events = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&config));

    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event_handler, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event_handler, NULL, NULL));

    wifi_config_t wifi_config = {
        .sta = {
            .ssid = CONFIG_ENV_SENSOR_WIFI_SSID,
            .password = CONFIG_ENV_SENSOR_WIFI_PASSWORD,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "connecting to Wi-Fi \"%s\"", CONFIG_ENV_SENSOR_WIFI_SSID);
}

static void sntp_init_time(void)
{
    esp_sntp_setoperatingmode(SNTP_OPMODE_POLL);
    esp_sntp_setservername(0, "pool.ntp.org");
    esp_sntp_init();
}

static bool time_is_synchronized(void)
{
    return sntp_get_sync_status() == SNTP_SYNC_STATUS_COMPLETED;
}

static esp_err_t sensor_init(void)
{
#if CONFIG_ENV_SENSOR_TYPE_SHT3X
    esp_err_t result = sht3x_init(CONFIG_ENV_SENSOR_SHT3X_SDA_GPIO, CONFIG_ENV_SENSOR_SHT3X_SCL_GPIO);
    if (result == ESP_OK) {
        ESP_LOGI(TAG, "SHT3x ready on I2C (SDA GPIO %d, SCL GPIO %d)",
                 CONFIG_ENV_SENSOR_SHT3X_SDA_GPIO, CONFIG_ENV_SENSOR_SHT3X_SCL_GPIO);
    }
    return result;
#else
    dht_type_t type = DHT_TYPE_DHT22;
#if CONFIG_ENV_SENSOR_TYPE_DHT11
    type = DHT_TYPE_DHT11;
#endif
    esp_err_t result = dht_init(CONFIG_ENV_SENSOR_DHT_GPIO, type);
    if (result == ESP_OK) {
        ESP_LOGI(TAG, "DHT sensor ready on GPIO %d", CONFIG_ENV_SENSOR_DHT_GPIO);
    }
    return result;
#endif
}

static esp_err_t sensor_read(sensor_reading_t *reading)
{
#if CONFIG_ENV_SENSOR_TYPE_SHT3X
    sht3x_reading_t sample;
    esp_err_t result = sht3x_measure(&sample, CONFIG_ENV_SENSOR_SHT3X_I2C_ADDR);
    if (result == ESP_OK) {
        reading->temperature_c = sample.temperature_c;
        reading->relative_humidity_percent = sample.relative_humidity_percent;
    }
    return result;
#else
    dht_reading_t sample;
    esp_err_t result = dht_read(&sample);
    if (result == ESP_OK) {
        reading->temperature_c = sample.temperature_c;
        reading->relative_humidity_percent = sample.relative_humidity_percent;
    }
    return result;
#endif
}

static bool read_sensor_with_retries(sensor_reading_t *reading)
{
    for (int attempt = 1; attempt <= SENSOR_READ_ATTEMPTS; attempt++) {
        esp_err_t result = sensor_read(reading);
        if (result == ESP_OK) {
            return true;
        }
        ESP_LOGW(TAG, "sensor read attempt %d failed: %s", attempt, esp_err_to_name(result));
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    return false;
}

static void post_telemetry(const sensor_reading_t *reading)
{
    char url[192];
    snprintf(url, sizeof(url), "%s%s", CONFIG_ENV_SENSOR_SERVER_URL, TELEMETRY_PATH);

    // ESP-IDF v6 no longer bundles cJSON; the payload is flat, so build it directly.
    char body[320];
    if (time_is_synchronized()) {
        time_t now = time(NULL);
        struct tm utc;
        gmtime_r(&now, &utc);
        char timestamp[32];
        strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ", &utc);
        snprintf(body, sizeof(body),
                 "{\"device_id\":\"%s\",\"temperature_c\":%.2f,"
                 "\"relative_humidity_percent\":%.2f,\"observed_at\":\"%s\"}",
                 CONFIG_ENV_SENSOR_DEVICE_ID,
                 (double)reading->temperature_c,
                 (double)reading->relative_humidity_percent,
                 timestamp);
    } else {
        snprintf(body, sizeof(body),
                 "{\"device_id\":\"%s\",\"temperature_c\":%.2f,"
                 "\"relative_humidity_percent\":%.2f}",
                 CONFIG_ENV_SENSOR_DEVICE_ID,
                 (double)reading->temperature_c,
                 (double)reading->relative_humidity_percent);
    }

    esp_http_client_config_t client_config = {
        .url = url,
        .method = HTTP_METHOD_POST,
        .timeout_ms = 10000,
    };
    esp_http_client_handle_t client = esp_http_client_init(&client_config);
    if (client == NULL) {
        ESP_LOGE(TAG, "failed to create HTTP client");
        return;
    }

    esp_http_client_set_header(client, "Content-Type", "application/json");
    esp_http_client_set_header(client, "X-Device-Token", CONFIG_ENV_SENSOR_INGEST_TOKEN);
    esp_http_client_set_post_field(client, body, strlen(body));

    esp_err_t result = esp_http_client_perform(client);
    int status_code = esp_http_client_get_status_code(client);
    if (result == ESP_OK && status_code >= 200 && status_code < 300) {
        ESP_LOGI(TAG, "telemetry accepted: %.1f C, %.1f %% RH (HTTP %d)",
                 (double)reading->temperature_c,
                 (double)reading->relative_humidity_percent, status_code);
    } else {
        ESP_LOGE(TAG, "telemetry POST failed: %s (HTTP %d)",
                 esp_err_to_name(result), status_code);
    }

    esp_http_client_cleanup(client);
}

void app_main(void)
{
    esp_err_t result = nvs_flash_init();
    if (result == ESP_ERR_NVS_NO_FREE_PAGES || result == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    }

    ESP_ERROR_CHECK(sensor_init());

    wifi_init_sta();
    sntp_init_time();

    xEventGroupWaitBits(s_wifi_events, WIFI_CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);

    while (1) {
        sensor_reading_t reading;
        if (read_sensor_with_retries(&reading)) {
            post_telemetry(&reading);
        } else {
            ESP_LOGE(TAG, "skipping telemetry cycle: sensor unreadable");
        }
        vTaskDelay(pdMS_TO_TICKS(CONFIG_ENV_SENSOR_INTERVAL_SECONDS * 1000));
    }
}

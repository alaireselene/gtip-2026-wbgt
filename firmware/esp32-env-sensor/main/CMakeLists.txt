idf_component_register(
    SRCS "sht3x.c" "main.c" "dht.c"
    INCLUDE_DIRS "."
    REQUIRES esp_driver_gpio esp_driver_i2c esp_wifi esp_event esp_netif
             esp_http_client nvs_flash esp_timer esp_common
)

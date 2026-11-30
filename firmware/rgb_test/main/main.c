// Prueba del LED RGB D3 (WS2812B) en IO48 de la s3-proto.
// Hace un ciclo rojo -> verde -> azul -> blanco, 500 ms cada color.
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "led_strip.h"

#define RGB_GPIO      48
#define BRILLO        40   // 0-255; bajo a propósito (D3 va a 3V3)

static const char *TAG = "rgb_test";

void app_main(void)
{
    led_strip_config_t strip_cfg = {
        .strip_gpio_num = RGB_GPIO,
        .max_leds = 1,
        .led_model = LED_MODEL_WS2812,
        .color_component_format = LED_STRIP_COLOR_COMPONENT_FMT_GRB,
    };
    led_strip_rmt_config_t rmt_cfg = {
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .resolution_hz = 10 * 1000 * 1000,
    };
    led_strip_handle_t led;
    ESP_ERROR_CHECK(led_strip_new_rmt_device(&strip_cfg, &rmt_cfg, &led));

    const uint8_t colores[][3] = {
        {255, 192, 203}, {255, 182, 193}, {255, 181, 192}, {255, 20, 147}, {255, 105, 180}
    };
    const char *nombres[] = {"Rosado", "Rosado gei", "Rosado paster", "Rosado profundo", "Rosado caliente"};

    for (int i = 0;; i = (i + 1) % 5) {
        ESP_LOGI(TAG, "%s", nombres[i]);
        ESP_ERROR_CHECK(led_strip_set_pixel(led, 0, colores[i][0], colores[i][1], colores[i][2]));
        ESP_ERROR_CHECK(led_strip_refresh(led));
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

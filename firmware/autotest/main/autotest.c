// Autodiagnóstico de la s3-proto (issue #1).
//
// Paso 1, SIN cables: busca pines pegados a GND/3V3 y cortos entre pines.
// Paso 2, CON el jig de 13 cables (docs/autotest-jig.png): busca juntas abiertas.
// Además revisa flash, PSRAM, USB y el botón BOOT. Al final el LED queda
// verde (todo bien) o rojo (hay fallas), así se puede usar sin PC.
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "soc/gpio_reg.h"
#include "esp_rom_sys.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#if CONFIG_SPIRAM
#include "esp_psram.h"
#endif
#include "led_strip.h"

#define VERSION        "v1.0"
#define BOOT_GPIO      0      // botón BOOT (SW2), pull-up externo R2
#define RGB_GPIO       48     // D3, WS2812B
#define BRILLO         40
#define T_ASENTAR_US   50     // tiempo para que el pin se estabilice antes de leer

// Pines de los headers (0, 3, 45, 46 y 48 incluidos): paso 1.
// Nunca entran GPIO19/20 (USB) ni GPIO35-37 (PSRAM octal).
#define MASCARA_CORTOS 0x0001FFC00027FFFFULL
// Los mismos sin strapping (0, 3, 45, 46) ni el LED (48): paso 2.
#define MASCARA_JIG    0x00009FC00027FFF6ULL

#define FLASH_ESPERADA (16u * 1024 * 1024)
#define PSRAM_ESPERADA (8u * 1024 * 1024)

// ---------------------------------------------------------------- jig
typedef struct {
    uint8_t a, b;
} par_t;

// Mismo orden que los cables de docs/autotest-jig.png
static const par_t PARES[] = {
    {4, 5},   {6, 7},   {15, 16}, {17, 18}, {8, 9},   {10, 11},   // J2
    {1, 2},   {43, 44}, {42, 41}, {40, 39}, {47, 21}, {14, 13},   // J3
    {12, 38},                                                     // cable largo
};
#define N_PARES (sizeof(PARES) / sizeof(PARES[0]))

// Ubicación de cada GPIO en los headers de la s3-proto
static const char *header_de(int gpio)
{
    switch (gpio) {
    case 4:  return "J2-3";   case 5:  return "J2-4";
    case 6:  return "J2-5";   case 7:  return "J2-6";
    case 15: return "J2-7";   case 16: return "J2-8";
    case 17: return "J2-9";   case 18: return "J2-10";
    case 8:  return "J2-11";  case 3:  return "J2-12";
    case 46: return "J2-13";  case 9:  return "J2-14";
    case 10: return "J2-15";  case 11: return "J2-16";
    case 12: return "J2-17";
    case 1:  return "J3-1";   case 2:  return "J3-2";
    case 43: return "J3-3";   case 44: return "J3-4";
    case 42: return "J3-5";   case 41: return "J3-6";
    case 40: return "J3-7";   case 39: return "J3-8";
    case 38: return "J3-9";   case 0:  return "J3-10";
    case 45: return "J3-11";  case 48: return "J3-12";
    case 47: return "J3-13";  case 21: return "J3-14";
    case 14: return "J3-15";  case 13: return "J3-16";
    default: return "?";
    }
}

// ---------------------------------------------------------------- fallas
typedef enum {
    F_PEGADO_GND,   // con pull-up lee 0
    F_PEGADO_3V3,   // con pull-down lee 1
    F_NO_BAJA,      // como salida en bajo, se lee en alto
    F_CORTO,        // a y b se mueven juntos sin cable
    F_ABIERTO,      // el cable del jig no pasa la señal
    F_CRUCE,        // con el jig, se movió un pin que no es la pareja
    F_MEMORIA,
} tipo_falla_t;

typedef struct {
    tipo_falla_t tipo;
    int a, b;
    char detalle[48];
} falla_t;

#define MAX_FALLAS 64
static falla_t fallas[MAX_FALLAS];
static int n_fallas;

static void registrar(tipo_falla_t tipo, int a, int b, const char *detalle)
{
    // un corto se ve dos veces (a->b y b->a): se guarda una sola
    for (int i = 0; i < n_fallas; i++) {
        falla_t *f = &fallas[i];
        if (f->tipo == tipo && ((f->a == a && f->b == b) || (f->a == b && f->b == a))) {
            return;
        }
    }
    if (n_fallas < MAX_FALLAS) {
        fallas[n_fallas] = (falla_t){.tipo = tipo, .a = a, .b = b};
        snprintf(fallas[n_fallas].detalle, sizeof(fallas[0].detalle), "%s", detalle ? detalle : "");
        n_fallas++;
    }
}

static int contar(tipo_falla_t tipo)
{
    int n = 0;
    for (int i = 0; i < n_fallas; i++) {
        n += fallas[i].tipo == tipo;
    }
    return n;
}

// ---------------------------------------------------------------- GPIO
// Nivel de los GPIO 0-53 en un solo número
static uint64_t read_all(void)
{
    return ((uint64_t)REG_READ(GPIO_IN1_REG) << 32) | REG_READ(GPIO_IN_REG);
}

// Todos los pines de la máscara como entrada con pull-up o pull-down
static void put_all(uint64_t mascara, bool pull_up)
{
    gpio_config_t cfg = {
        .pin_bit_mask = mascara,
        .mode         = GPIO_MODE_INPUT,
        .pull_up_en   = pull_up ? GPIO_PULLUP_ENABLE : GPIO_PULLUP_DISABLE,
        .pull_down_en = pull_up ? GPIO_PULLDOWN_DISABLE : GPIO_PULLDOWN_ENABLE,
        .intr_type    = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&cfg));
}

// Un pin como salida (con la entrada habilitada, para poder leerse a sí mismo)
static void drive(int gpio, int nivel)
{
    gpio_set_level(gpio, nivel);   // primero el nivel: evita un glitch al pasar a salida
    gpio_set_direction(gpio, GPIO_MODE_INPUT_OUTPUT);
    gpio_set_level(gpio, nivel);
}

static uint64_t leer_asentado(void)
{
    esp_rom_delay_us(T_ASENTAR_US);
    return read_all();
}

// ---------------------------------------------------------------- paso 1
static bool es_par_del_jig(int a, int b)
{
    for (size_t i = 0; i < N_PARES; i++) {
        if ((PARES[i].a == a && PARES[i].b == b) || (PARES[i].a == b && PARES[i].b == a)) {
            return true;
        }
    }
    return false;
}

static void paso_cortos(void)
{
    const uint64_t M = MASCARA_CORTOS;

    // Línea base con pull-up: todo debe leer 1
    put_all(M, true);
    uint64_t bajos = ~leer_asentado() & M;
    for (uint64_t m = bajos; m; m &= m - 1) {           // recorre los bits en 1
        registrar(F_PEGADO_GND, __builtin_ctzll(m), -1, NULL);
    }

    // Línea base con pull-down: todo debe leer 0.
    // GPIO0 tiene un pull-up externo de 10k (R2) que gana: se excluye.
    put_all(M, false);
    uint64_t altos = leer_asentado() & M & ~BIT64(BOOT_GPIO);
    for (uint64_t m = altos; m; m &= m - 1) {
        registrar(F_PEGADO_3V3, __builtin_ctzll(m), -1, NULL);
    }

    // Cada pin en bajo, uno por uno, con todos los demás en pull-up.
    // (En bajo y no en alto, para que GPIO0 y su pull-up externo no estorben.)
    const uint64_t sanos = M & ~bajos & ~altos;
    for (uint64_t m = sanos; m; m &= m - 1) {
        const int p = __builtin_ctzll(m);
        put_all(M, true);
        drive(p, 0);
        uint64_t l = leer_asentado();
        if (l & BIT64(p)) {
            registrar(F_NO_BAJA, p, -1, NULL);
        }
        uint64_t siguieron = ~l & sanos & ~BIT64(p);
        for (uint64_t n = siguieron; n; n &= n - 1) {
            const int q = __builtin_ctzll(n);
            registrar(F_CORTO, p, q, es_par_del_jig(p, q) ? "¿cable del jig puesto?" : NULL);
        }
    }
    put_all(M, true);
}

// ---------------------------------------------------------------- paso 2
// `sal` en `nivel`, todo lo demás con la resistencia contraria. Devuelve los
// pines (aparte de `sal`) que quedaron en `nivel`: idealmente solo `ent`.
static uint64_t probar_sentido(int sal, int nivel)
{
    const uint64_t M = MASCARA_JIG;
    put_all(M, nivel == 0);       // nivel 1 -> pull-down; nivel 0 -> pull-up
    drive(sal, nivel);
    uint64_t l = leer_asentado();
    uint64_t en_nivel = nivel ? l : ~l;
    return en_nivel & M & ~BIT64(sal);
}

static void paso_abiertos(void)
{
    // pines con falla del paso 1: no se puede concluir nada de ellos aquí
    uint64_t malos = 0;
    for (int i = 0; i < n_fallas; i++) {
        if (fallas[i].a >= 0) malos |= BIT64(fallas[i].a);
        if (fallas[i].b >= 0) malos |= BIT64(fallas[i].b);
    }

    int sin_senal = 0;
    for (size_t i = 0; i < N_PARES; i++) {
        const int a = PARES[i].a, b = PARES[i].b;
        if (malos & (BIT64(a) | BIT64(b))) {
            continue;
        }
        const struct { int sal, ent, nivel; } pruebas[] = {
            {a, b, 1}, {a, b, 0}, {b, a, 1}, {b, a, 0},
        };
        int fallos = 0;
        char sentidos[40] = "";
        for (size_t k = 0; k < 4; k++) {
            uint64_t movidos = probar_sentido(pruebas[k].sal, pruebas[k].nivel);
            if (!(movidos & BIT64(pruebas[k].ent))) {
                fallos++;
                char s[12];
                snprintf(s, sizeof(s), " %d%s%d", pruebas[k].sal, pruebas[k].nivel ? "↑" : "↓", pruebas[k].ent);
                strncat(sentidos, s, sizeof(sentidos) - strlen(sentidos) - 1);
            }
            uint64_t extra = movidos & ~BIT64(pruebas[k].ent) & ~malos;
            for (uint64_t m = extra; m; m &= m - 1) {
                registrar(F_CRUCE, pruebas[k].sal, __builtin_ctzll(m), NULL);
            }
        }
        if (fallos == 4) {
            registrar(F_ABIERTO, a, b, NULL);
            sin_senal++;
        } else if (fallos) {
            registrar(F_ABIERTO, a, b, sentidos);   // falla solo en algún sentido: raro, se muestra cuál
        }
    }
    put_all(MASCARA_JIG, true);
    if (sin_senal == (int)N_PARES) {
        printf("\n  ** Ningún par pasó la señal: ¿pusiste los cables del jig?\n");
    }
}

// ---------------------------------------------------------------- BOOT y LED
static led_strip_handle_t led;

static void led_color(uint8_t r, uint8_t g, uint8_t b)
{
    if (led) {
        led_strip_set_pixel(led, 0, r, g, b);
        led_strip_refresh(led);
    }
}

static void led_iniciar(void)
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
    if (led_strip_new_rmt_device(&strip_cfg, &rmt_cfg, &led) != ESP_OK) {
        led = NULL;
        printf("  ** No se pudo iniciar el LED RGB\n");
    }
}

// Espera una pulsación de BOOT (estable 20 ms), con el LED azul parpadeando.
// Devuelve true si se mantuvo más de 1 s (el LED se pone blanco para avisar).
static bool esperar_boot(void)
{
    gpio_config_t cfg = {
        .pin_bit_mask = BIT64(BOOT_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&cfg));

    int estable = 0;
    for (int t = 0; estable < 2; t++) {
        estable = gpio_get_level(BOOT_GPIO) == 0 ? estable + 1 : 0;
        led_color(0, 0, (t / 25) % 2 ? BRILLO : 0);
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    led_color(0, 0, 0);
    const int64_t t0 = esp_timer_get_time();
    bool largo = false;
    while (gpio_get_level(BOOT_GPIO) == 0) {
        if (!largo && esp_timer_get_time() - t0 > 1000000) {
            largo = true;
            led_color(BRILLO, BRILLO, BRILLO);
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    led_color(0, 0, 0);
    return largo;
}

// ---------------------------------------------------------------- modo sonda
// Escanea todo el tiempo y muestra en vivo qué pines están unidos, para probar
// pad por pad con un jumper o unas pinzas. No vuelve: se sale con EN.
// Pines: los del paso 1 menos GPIO48, que ya es del LED.
#define MASCARA_SONDA  (MASCARA_CORTOS & ~BIT64(RGB_GPIO))
#define SONDA_ESTABLE  3      // escaneos iguales seguidos antes de reportar (~30 ms)

typedef struct {
    uint64_t gnd;             // pines que leen 0 con pull-up
    uint64_t v33;             // pines que leen 1 con pull-down
    uint64_t vecinos[64];     // vecinos[p]: pines que bajan cuando p se pone en bajo
} sonda_t;

static void sonda_escanear(sonda_t *s)
{
    const uint64_t M = MASCARA_SONDA;
    memset(s, 0, sizeof(*s));

    put_all(M, false);
    s->v33 = leer_asentado() & M & ~BIT64(BOOT_GPIO);   // GPIO0: pull-up externo
    put_all(M, true);
    s->gnd = ~leer_asentado() & M;

    // Un pin unido a 3V3 no se maneja en bajo: sería un corto contra el riel
    const uint64_t a_probar = M & ~s->gnd & ~s->v33;
    for (uint64_t m = a_probar; m; m &= m - 1) {
        const int p = __builtin_ctzll(m);
        drive(p, 0);
        s->vecinos[p] = ~leer_asentado() & a_probar & ~BIT64(p);
        gpio_set_direction(p, GPIO_MODE_INPUT);         // suelta el pin; el pull-up sigue
    }
}

static int indice_par(int a, int b)
{
    for (size_t i = 0; i < N_PARES; i++) {
        if ((PARES[i].a == a && PARES[i].b == b) || (PARES[i].a == b && PARES[i].b == a)) {
            return i;
        }
    }
    return -1;
}

static void imprimir_grupo(uint64_t g)
{
    printf("   ");
    bool primero = true;
    for (uint64_t m = g; m; m &= m - 1) {
        const int p = __builtin_ctzll(m);
        printf("%s%s GPIO%d", primero ? " " : "  <->  ", header_de(p), p);
        primero = false;
    }
}

static void modo_sonda(void)
{
    printf("\nMODO SONDA · une dos pads con un jumper o unas pinzas\n");
    printf("  LED verde: par del jig · rojo: unión que no es del jig · amarillo: pin a GND/3V3\n");
    printf("  Pulsa EN para salir.\n\n");

    static sonda_t actual, candidato, reportado;   // static: 1.5 kB cada uno, mejor fuera de la pila
    uint32_t probados = 0;                         // bit i: el par PARES[i] ya se vio bien
    int iguales = 0;
    bool primera = true, completo = false;

    for (;;) {
        sonda_escanear(&actual);
        if (memcmp(&actual, &candidato, sizeof(actual)) != 0) {
            candidato = actual;
            iguales = 0;
        } else if (iguales < SONDA_ESTABLE) {
            iguales++;
        }

        if (iguales == SONDA_ESTABLE &&
            (primera || memcmp(&candidato, &reportado, sizeof(candidato)) != 0)) {
            reportado = candidato;
            primera = false;
            bool hay_malo = false, hay_bueno = false, hay_riel = false;

            // Agrupa los pines unidos; la unión se toma en los dos sentidos
            uint64_t vistos = 0;
            for (uint64_t m = MASCARA_SONDA; m; m &= m - 1) {
                const int p = __builtin_ctzll(m);
                if (vistos & BIT64(p)) continue;
                uint64_t g = BIT64(p) | reportado.vecinos[p];
                for (uint64_t n = MASCARA_SONDA & ~BIT64(p); n; n &= n - 1) {
                    const int q = __builtin_ctzll(n);
                    if (reportado.vecinos[q] & BIT64(p)) g |= BIT64(q);
                }
                vistos |= g;
                if (__builtin_popcountll(g) < 2) continue;

                int par = -1;
                if (__builtin_popcountll(g) == 2) {
                    const int a = __builtin_ctzll(g);
                    const int b = 63 - __builtin_clzll(g);
                    par = indice_par(a, b);
                }
                imprimir_grupo(g);
                if (par >= 0) {
                    probados |= 1u << par;
                    hay_bueno = true;
                    printf("   ✓ par del jig  [%d/%d]\n", __builtin_popcount(probados), (int)N_PARES);
                } else {
                    hay_malo = true;
                    printf("   ✗ no es par del jig\n");
                }
            }
            for (uint64_t m = reportado.gnd; m; m &= m - 1) {
                const int p = __builtin_ctzll(m);
                printf("    %s GPIO%d  a GND%s\n", header_de(p), p, p == BOOT_GPIO ? " (¿BOOT pulsado?)" : "");
                hay_riel = true;
            }
            for (uint64_t m = reportado.v33; m; m &= m - 1) {
                const int p = __builtin_ctzll(m);
                printf("    %s GPIO%d  a 3V3\n", header_de(p), p);
                hay_riel = true;
            }
            if (!hay_malo && !hay_bueno && !hay_riel) {
                printf("    · nada unido\n");
            }
            if (!completo && probados == (1u << N_PARES) - 1) {
                completo = true;
                printf("\n  ** Los %d pares del jig pasaron la señal **\n\n", (int)N_PARES);
            }

            if (hay_malo)       led_color(BRILLO, 0, 0);
            else if (hay_riel)  led_color(BRILLO, BRILLO, 0);
            else if (hay_bueno || completo) led_color(0, BRILLO, 0);
            else                led_color(0, 0, BRILLO / 8);
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

// ---------------------------------------------------------------- memorias
static void linea(const char *que, const char *valor, bool ok)
{
    char s[64];
    snprintf(s, sizeof(s), "  %-8s %s ", que, valor);
    printf("%s", s);
    for (int i = strlen(s); i < 44; i++) putchar('.');
    printf(" %s\n", ok ? "OK" : "FALLA");
}

static void revisar_memorias(void)
{
    char v[40];
    uint32_t flash = 0, id = 0;
    esp_flash_get_physical_size(NULL, &flash);
    esp_flash_read_id(NULL, &id);
    snprintf(v, sizeof(v), "%lu MB  id 0x%06lX", (unsigned long)(flash >> 20), (unsigned long)id);
    linea("flash", v, flash == FLASH_ESPERADA);
    if (flash != FLASH_ESPERADA) registrar(F_MEMORIA, -1, -1, "flash de tamaño inesperado");

#if CONFIG_SPIRAM
    size_t psram = esp_psram_is_initialized() ? esp_psram_get_size() : 0;
    bool psram_ok = psram == PSRAM_ESPERADA;
    if (psram_ok) {
        // escribe y lee 1 MB con un patrón que cambia en cada palabra
        const size_t n = (1024 * 1024) / sizeof(uint32_t);
        uint32_t *buf = heap_caps_malloc(n * sizeof(uint32_t), MALLOC_CAP_SPIRAM);
        psram_ok = buf != NULL;
        for (size_t i = 0; psram_ok && i < n; i++) buf[i] = i * 2654435761u;
        for (size_t i = 0; psram_ok && i < n; i++) psram_ok = buf[i] == i * 2654435761u;
        heap_caps_free(buf);
    }
    snprintf(v, sizeof(v), "%u MB  r/w 1 MB", (unsigned)(psram >> 20));
    linea("psram", v, psram_ok);
    if (!psram_ok) registrar(F_MEMORIA, -1, -1, "PSRAM ausente o con errores");
#endif

    bool usb = usb_serial_jtag_is_connected();
    linea("usb", usb ? "enumerado" : "sin host", usb);   // sin host no es falla: puede ir con cargador
}

// ---------------------------------------------------------------- reporte
static void imprimir_fallas(tipo_falla_t desde, tipo_falla_t hasta)
{
    for (int i = 0; i < n_fallas; i++) {
        falla_t *f = &fallas[i];
        if (f->tipo < desde || f->tipo > hasta) continue;
        switch (f->tipo) {
        case F_PEGADO_GND:
            printf("    %-6s GPIO%-2d  pegado a GND\n", header_de(f->a), f->a); break;
        case F_PEGADO_3V3:
            printf("    %-6s GPIO%-2d  pegado a 3V3\n", header_de(f->a), f->a); break;
        case F_NO_BAJA:
            printf("    %-6s GPIO%-2d  no baja como salida (¿corto a 3V3?)\n", header_de(f->a), f->a); break;
        case F_CORTO:
            printf("    CORTO    %-6s GPIO%-2d <-> %-6s GPIO%-2d  %s\n",
                   header_de(f->a), f->a, header_de(f->b), f->b, f->detalle); break;
        case F_ABIERTO:
            printf("    ABIERTO  %-6s GPIO%-2d <-> %-6s GPIO%-2d  %s\n",
                   header_de(f->a), f->a, header_de(f->b), f->b,
                   f->detalle[0] ? f->detalle : "(junta abierta en uno de los dos)"); break;
        case F_CRUCE:
            printf("    CRUCE    al mover GPIO%d (%s) se movió GPIO%d (%s): cable mal puesto o corto\n",
                   f->a, header_de(f->a), f->b, header_de(f->b)); break;
        default: break;
        }
    }
}

static void resumen(const char *nombre, int n)
{
    printf("  %s ", nombre);
    for (int i = strlen(nombre); i < 41; i++) putchar('.');
    printf(" %s\n", n ? "FALLA" : "OK");
}

// ---------------------------------------------------------------- main
void app_main(void)
{
    // Espera a la consola USB hasta 3 s; sin PC sigue igual y el LED cuenta el resultado
    for (int i = 0; i < 30 && !usb_serial_jtag_is_connected(); i++) {
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    vTaskDelay(pdMS_TO_TICKS(500));

    printf("\n=============================================\n");
    printf(" s3-proto autotest %s\n", VERSION);
    printf("=============================================\n");
    revisar_memorias();

    // Paso 1 antes de iniciar el LED: el driver RMT se queda con GPIO48
    printf("\nPASO 1 · sin cables, buscando cortos\n");
    int64_t t0 = esp_timer_get_time();
    paso_cortos();
    int f1 = n_fallas - contar(F_MEMORIA);
    resumen("pines pegados y cortos", f1);
    imprimir_fallas(F_PEGADO_GND, F_CORTO);
    printf("  (%d pines en %lld us)\n", __builtin_popcountll(MASCARA_CORTOS),
           (long long)(esp_timer_get_time() - t0));

    led_iniciar();
    printf("\nPon los 13 cables del jig (docs/autotest-jig.png) y pulsa BOOT...\n");
    printf("(o mantén BOOT 1 s, hasta que el LED se ponga blanco, para el modo sonda)\n");
    const bool sonda = esperar_boot();
    linea("boot", "GPIO0 / SW2", true);
    if (sonda) {
        modo_sonda();   // no vuelve
    }

    printf("\nPASO 2 · con jig, buscando juntas abiertas\n");
    int antes = n_fallas;
    paso_abiertos();
    resumen("juntas y cables del jig", n_fallas - antes);
    imprimir_fallas(F_ABIERTO, F_CRUCE);

    printf("\n---------------------------------------------\n");
    if (n_fallas == 0) {
        printf(" RESULTADO: todo OK\n");
        led_color(0, BRILLO, 0);
    } else {
        printf(" RESULTADO: %d falla%s\n", n_fallas, n_fallas == 1 ? "" : "s");
        for (int i = 0; i < n_fallas; i++) {
            if (fallas[i].tipo == F_MEMORIA) printf("    %s\n", fallas[i].detalle);
        }
        led_color(BRILLO, 0, 0);
    }
    printf("---------------------------------------------\n");
    printf("Pulsa EN para repetir.\n");
}

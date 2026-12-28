# Cómo contribuir a s3-proto

¡Gracias por el interés! Este proyecto acepta aportes en hardware, firmware, herramientas y documentación. Si es tu primera vez, busca los issues marcados como [`good first issue`](https://github.com/jusanchez6/s3-proto/labels/good%20first%20issue).

> **English speakers:** issues and pull requests in English are welcome. This guide is in Spanish, but code and commit conventions are the same.

---

## Antes de empezar

1. **Busca o abre un issue.** Si el cambio no es trivial (una función nueva o un cambio de hardware), coméntalo primero en un issue para ponernos de acuerdo en el enfoque. Así nadie pierde tiempo en un PR que no encaja.
2. **Asígnate el issue.** Comenta "lo tomo" para que no haya dos personas haciendo lo mismo.
3. **Un PR = un cambio.** Es más fácil revisar tres PRs pequeños que uno gigante.

## Preparar el entorno

```bash
git clone --recursive https://github.com/<tu-usuario>/s3-proto.git
cd s3-proto
git checkout -b feat/autodiagnostico      # rama con tipo/descripción-corta
```

| Para trabajar en | Necesitas |
|---|---|
| Hardware | [KiCad 10](https://www.kicad.org/download/) |
| Firmware | [ESP-IDF 6.0](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/get-started/) |
| Herramientas | Python ≥ 3.10 y [uv](https://docs.astral.sh/uv/) (opcional) |

No necesitas una s3-proto física para la mayoría de los aportes de firmware, porque el CI compila cada PR. Si tu cambio necesita probarse en la placa, dilo en el PR y lo probamos nosotros.

---

## Commits

Los mensajes de commit siguen la convención de ASIMOV, **en español**:

```
type[scope]: descripción corta en minúscula y en presente

Cuerpo opcional que explique el porqué del cambio, no el qué
(el qué ya está en el diff).
```

| `type` | Cuándo |
|---|---|
| `feat` | Función nueva |
| `fix` | Corrección de un error |
| `docs` | Solo documentación |
| `build` | Dependencias, submódulos, paquete de fabricación |
| `ci` | GitHub Actions |
| `refactor` | Cambio de código que no altera el comportamiento |
| `test` | Pruebas |

Scopes habituales: `[sch]`, `[pcb]`, `[lib]`, `[<nombre-del-firmware>]` (por ejemplo `[rgb_test]`), `[tools]`, `[pinout]`, `[docs]`, `[hardware]`, `[firmware]`.

```
feat[autotest]: detecta cortos entre GPIO vecinos
fix[pcb]: aumenta separación del par USB al conector
build[pcb]: actualiza asimov-kicad-lib
```

---

## Hardware

### Reglas

- **El CI tiene que pasar.** En cada PR corre el ERC y el DRC con paridad contra el esquemático. Puedes revisarlo localmente antes de subir:
  ```bash
  kicad-cli sch erc --severity-error --exit-code-violations hardware/s3-proto.kicad_sch
  kicad-cli pcb drc --schematic-parity --severity-error --exit-code-violations hardware/s3-proto.kicad_pcb
  ```
- **No ignores violaciones del DRC para hacerlo pasar.** Si una regla no aplica a un caso concreto, la excepción va en [`hardware/s3-proto.kicad_dru`](hardware/s3-proto.kicad_dru), con un comentario que explique por qué.
- **Partes nuevas:** salen de [`asimov-kicad-lib`](https://github.com/jusanchez6/asimov-kicad-lib) y siguen [sus reglas](https://github.com/jusanchez6/asimov-kicad-lib/blob/main/CONTRIBUTING.md). Las partes no se editan en el esquemático. Si falta una, se agrega primero a la librería con un PR en ese repo.
- **Señales críticas:** si tocas el par USB o algo de alta velocidad, verifica la impedancia y pega el resultado en el PR:
  ```bash
  uv run tools/impedancia.py analizar hardware/s3-proto.kicad_pcb --objetivo 90
  ```

### Revisiones de la placa

Una revisión que ya se fabricó **no se modifica**. Los cambios de hardware van a la siguiente revisión:

1. Sube la versión en la serigrafía de la cara inferior (`v1.0` → `v1.1`).
2. Documenta los cambios en el PR. Ese texto se usa después para las notas del release.
3. Cuando se fabrique, el release se crea con `tools/fabricar.sh vX.Y`.

### En el PR incluye

- Captura del esquemático y/o PCB antes y después.
- Si cambian la forma o los componentes de la placa, los renders actualizados (`docs/img/`).
- Si cambia algo de un pin, el pinout regenerado: `python3 tools/pinout/gen_pinout.py`.

---

## Firmware

### Estructura

Cada firmware es un proyecto ESP-IDF independiente en `firmware/<nombre>/`:

```
firmware/<nombre>/
├── CMakeLists.txt
├── sdkconfig.defaults      # solo lo que difiere del default; el sdkconfig no se versiona
└── main/
    ├── CMakeLists.txt
    ├── idf_component.yml   # dependencias del Component Registry, con versión
    └── main.c
```

El CI lo encuentra solo y lo compila **solo cuando cambia**: cualquier carpeta `firmware/<app>/` con `CMakeLists.txt` entra en [`.github/workflows/firmware.yml`](.github/workflows/firmware.yml). Para compilar todas, lanza el workflow a mano desde la pestaña Actions.

### Reglas

- **Compila sin warnings** con ESP-IDF 6.0.
- **Nada de pines mágicos.** Usa `#define` con el nombre de la señal y el pin del header en un comentario:
  ```c
  #define RGB_GPIO  48   // D3, WS2812B en la placa
  #define I2C_SDA   8    // J2-11
  ```
- **Respeta los pines especiales** (ver el [pinout](docs/pinout.svg)):
  - Strapping (GPIO0, 3, 45 y 46): que el firmware no los fuerce a un nivel durante el arranque.
  - GPIO19 y 20 son el USB. GPIO35, 36 y 37 los usa la PSRAM.
- **Errores:** `ESP_ERROR_CHECK` solo en la inicialización. En el lazo principal, maneja el error y regístralo con `ESP_LOGE`.
- **Logs** con `ESP_LOG*` y un `TAG` por archivo. La consola va por USB-Serial-JTAG, salvo que el firmware necesite otra cosa y lo explique.
- **Comentarios en español**, explicando el porqué. Los nombres de funciones y variables pueden ir en español o en inglés, pero sin mezclar dentro del mismo archivo.

### En el PR incluye

- Qué probaste y cómo. Si lo corriste en la placa, pega la salida del monitor o una foto o video.
- Si el firmware necesita conexiones externas (sensores, jumpers), un diagrama o una tabla de conexiones en su README.

---

## Documentación

- El README principal está en español y [`README.en.md`](README.en.md) es su traducción. **Si cambias uno, actualiza el otro** en el mismo PR. Si no te sientes cómodo con el inglés, dilo en el PR y lo traducimos nosotros.
- No edites a mano `docs/pinout.svg` ni `docs/pinout.png`: son generados. Cambia [`tools/pinout/gen_pinout.py`](tools/pinout/gen_pinout.py) y vuelve a correrlo.

---

## Reportar un bug

Abre un issue con la plantilla **Bug** e incluye:

- **Revisión de la placa**: está impresa en la serigrafía de la cara inferior.
- **Qué esperabas y qué pasó.**
- **Mediciones**: voltajes en los test points `3V3` y `5V`, y la salida de `dmesg` o del monitor si es del USB.
- **Fotos de cerca** de las soldaduras si sospechas del ensamble. La mitad de los "bugs de hardware" son soldaduras.

---

## Pull requests

1. Haz fork del repo y crea una rama desde `main`.
2. Haz commits siguiendo la convención de arriba.
3. Abre el PR contra `main` y llena la plantilla.
4. Espera a que el CI pase y responde los comentarios de la revisión.

Al contribuir, aceptas que tu aporte se publique bajo las licencias del proyecto: [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt) para el hardware y [MIT](LICENSES/MIT.txt) para todo lo demás.

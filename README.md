<div align="center">

# s3-proto

**Placa de desarrollo ESP32-S3 de 4 capas, diseñada desde cero en KiCad.**
USB-C nativo, 16 MB de flash, 8 MB de PSRAM octal, LED RGB y 40 pines en formato protoboard.

[![hardware](https://github.com/jusanchez6/s3-proto/actions/workflows/hardware.yml/badge.svg)](https://github.com/jusanchez6/s3-proto/actions/workflows/hardware.yml)
[![firmware](https://github.com/jusanchez6/s3-proto/actions/workflows/firmware.yml/badge.svg)](https://github.com/jusanchez6/s3-proto/actions/workflows/firmware.yml)
![KiCad 10](https://img.shields.io/badge/KiCad-10-314cb0?logo=kicad&logoColor=white)
![ESP-IDF 6.0](https://img.shields.io/badge/ESP--IDF-6.0-e7352c?logo=espressif&logoColor=white)
[![Hardware: CERN-OHL-P-2.0](https://img.shields.io/badge/hardware-CERN--OHL--P--2.0-blue)](LICENSES/CERN-OHL-P-2.0.txt)
[![Software: MIT](https://img.shields.io/badge/software-MIT-green)](LICENSES/MIT.txt)

**Español** · [English](README.en.md)

<img src="docs/img/render-iso.png" alt="Render 3D de la s3-proto" width="640">

[![Instalar en el navegador](https://img.shields.io/badge/Instalar%20en%20el%20navegador-Chrome%20%2F%20Edge-e7352c?style=for-the-badge&logo=espressif&logoColor=white)](https://jusanchez6.github.io/s3-proto/)

</div>

---

## Características

| | |
|---|---|
| **MCU** | ESP32-S3-WROOM-1-**N16R8**: 2× Xtensa LX7 a 240 MHz, Wi-Fi 4 + Bluetooth LE 5 |
| **Memoria** | 16 MB flash QSPI · 8 MB PSRAM octal |
| **USB** | USB-C con el USB-Serial-JTAG nativo del S3 (flasheo, consola y depuración JTAG sin chip puente) |
| **Alimentación** | 5 V por USB-C o por el pin `5V` → diodo Schottky SS34 (protección de retorno) → LDO AMS1117-3.3 |
| **I/O** | 2 × 20 pines a 2.54 mm, 31 GPIO disponibles, separación entre filas de 22.86 mm (0.9″), compatible con protoboard |
| **A bordo** | LED RGB WS2812B (GPIO48) · botones `EN` y `BOOT` · LED de power · 4 test points (`3V3`, `5V`, `GND`, `EN`) |
| **PCB** | 4 capas, 1.6 mm, 27 × 52.3 mm, stackup JLC04161H-7628 |

## Pinout

<img src="docs/pinout.svg" alt="Pinout de la s3-proto" width="100%">

Lo genera [`tools/pinout/gen_pinout.py`](tools/pinout/gen_pinout.py) a partir de la geometría real del PCB. Además de los nombres de los pines, muestra canales ADC y touch, buses por defecto (I2C, SPI, UART), pines RTC para deep sleep, strapping y JTAG.

## Diseño del hardware

<p align="center">
  <img src="docs/img/render-top.png" alt="Cara superior" height="420">
  &nbsp;&nbsp;&nbsp;
  <img src="docs/img/render-bottom.png" alt="Cara inferior" height="420">
</p>

**Esquemático:** [`hardware/s3-proto.pdf`](hardware/s3-proto.pdf)

### Stackup

| Capa | Uso |
|---|---|
| `F.Cu` | Señales + vertido de GND |
| `In1.Cu` (GND) | Plano de tierra sólido: referencia de todas las señales de la cara superior |
| `In2.Cu` (PWR) | Plano de 3V3 |
| `B.Cu` | Señales + vertido de GND |

JLCPCB JLC04161H-7628: 1.6 mm, cobre de 1 oz en las capas externas y 0.5 oz en las internas, prepreg de 0.21 mm entre `F.Cu` e `In1.Cu`.

### USB 2.0: par diferencial controlado

El par D+/D− va por `F.Cu`, referenciado al plano de GND de `In1.Cu`, sin vías y con net class dedicada (w 0.25 mm, s 0.15 mm). Estas medidas salen de [`tools/impedancia.py`](tools/impedancia.py), que resuelve el corte transversal con el stackup y el ruteo reales:

| Métrica | Valor | Objetivo USB 2.0 |
|---|---|---|
| Impedancia diferencial | **85.1 Ω** | 90 Ω ±15 % |
| Longitud D+ / D− | 40.51 / 40.60 mm | — |
| Desfase entre líneas | 0.10 mm ≈ **0.5 ps** | < 100 ps |
| Tramo acoplado | 89 % | — |

### Alimentación

- El **SS34** entre VBUS y el riel de 5 V permite alimentar la placa por el pin `5V` sin devolver tensión al puerto USB del PC.
- El **AMS1117** disipa unos 0.85 W a 500 mA. Por eso sus pads se conectan al cobre sin alivio térmico: el plano funciona como disipador. Hay una regla de DRC propia que lo garantiza.
- Desacople: 10 µF + 100 nF en la entrada, y 22 µF + 10 µF + 3 × 100 nF en 3V3, cerca del módulo.

### Reglas de diseño

En [`hardware/s3-proto.kicad_dru`](hardware/s3-proto.kicad_dru):

- Mínimos: pista y separación de 0.15 mm, vía de 0.5/0.3 mm y 0.5 mm de cobre al borde.
- La antena del módulo sobresale del borde de la placa, de modo que no queda cobre debajo de ella.
- Las vías térmicas del pad central del ESP32-S3 están agrandadas a 0.3 mm.
- Las reglas identifican las piezas **por footprint, no por referencia**, así que siguen funcionando si se reanota el esquemático.

En cada push, el CI corre **ERC** y **DRC con paridad contra el esquemático** en KiCad 10.

## Estructura

```
s3-proto/
├── hardware/          proyecto KiCad 10 (esquemático, PCB, reglas DRC)
│   └── lib/           submódulo: asimov-kicad-lib (símbolos, footprints, modelos 3D)
├── firmware/          proyectos ESP-IDF
│   ├── autotest/      autodiagnóstico: cortos, soldaduras abiertas y modo sonda
│   └── rgb_test/      prueba del LED RGB WS2812B (GPIO48)
├── web/               flasheo desde el navegador (GitHub Pages)
├── tools/
│   ├── fabricar.sh        paquete de fabricación (gerbers, BOM, CPL, STEP, PDF)
│   ├── impedancia.py      solver 2D de impedancia de pistas y pares diferenciales
│   └── pinout/            generador del diagrama de pinout
├── docs/              pinout y renders
└── .github/workflows/ CI: ERC/DRC, compilación del firmware y Pages
```

## Primeros pasos

### Clonar

```bash
git clone --recursive https://github.com/jusanchez6/s3-proto.git
# si ya lo clonaste sin --recursive:
git submodule update --init
```

### Abrir el hardware

Abre `hardware/s3-proto.kicad_pro` con **KiCad 10**. Los símbolos, footprints y modelos 3D se cargan desde el submódulo `hardware/lib`, así que no hace falta configurar librerías.

### Flashear desde el navegador

Sin instalar nada: abre **[la página de flasheo](https://jusanchez6.github.io/s3-proto/)** en Chrome o Edge, elige el firmware (`autotest` o `rgb_test`), conecta la placa por USB-C y pulsa **Connect**. Después de grabar, en **Logs & Console** ves la salida del autotest. Firefox y Safari no tienen Web Serial, así que no sirven para esto.

### Compilar y flashear el firmware

Necesitas [ESP-IDF 6.0](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/get-started/). Conecta la placa por USB-C:

```bash
cd firmware/rgb_test
idf.py set-target esp32s3
idf.py -p /dev/ttyACM0 flash monitor
```

El S3 aparece como `/dev/ttyACM0` (USB-Serial-JTAG, `303a:1001`). Si no aparece, ponlo en **modo descarga**: mantén `BOOT`, pulsa `EN` y suelta `BOOT`.

<details>
<summary><b>Plan B: flashear por UART0</b></summary>

Usa un adaptador USB-serial de **3.3 V** conectado a J3:

| Adaptador | s3-proto |
|---|---|
| TX | J3-4 (`RXD0` / GPIO44) |
| RX | J3-3 (`TXD0` / GPIO43) |
| GND | J3-20 |

```bash
idf.py -p /dev/ttyUSB0 flash
```

Los firmwares de este repo envían la consola por USB-Serial-JTAG. Para ver los logs por UART0, cámbialo en `idf.py menuconfig` → *Component config → ESP System Settings → Channel for console output*.
</details>

## Fabricación

Cada [release](https://github.com/jusanchez6/s3-proto/releases) incluye el paquete listo para pedir a JLCPCB: gerbers + taladros, BOM con códigos LCSC, CPL (posiciones), STEP y esquemático en PDF.

Para generarlo desde los fuentes:

```bash
tools/fabricar.sh v1.0        # -> out/s3-proto-v1.0/ y out/s3-proto-v1.0-gerbers.zip
```

Todos los componentes de la [BOM](https://github.com/jusanchez6/s3-proto/releases/latest) tienen su código LCSC, por eso se puede pedir ensamblada o comprar las partes para soldarla a mano. Un stencil ayuda mucho con los pads del módulo.

## Bring-up: lecciones aprendidas

> **3.9 V en el riel de 3V3.** Al primer encendido, el LDO entregaba 3.9 V, por encima del máximo absoluto del S3 (3.6 V). La causa era una **soldadura fría en el pin GND del AMS1117**. Un regulador fijo toma su referencia de ese pin: si queda flotando, la salida sube hasta Vin − dropout (≈ 5 − 0.4 − 1.1 V). Después de resoldar dio 3.23 V.
>
> **Cómo diagnosticarlo:** con la placa encendida, mide el voltaje **sobre la pata** del pin GND del regulador (no sobre el pad) contra la tierra del conector. Cualquier valor por encima de unos pocos mV indica una mala unión. La prueba de continuidad con la placa apagada engaña, porque al presionar con la punta la pata hace contacto.

## Contribuir

¿Ideas, bugs o ganas de meterle mano? Mira los [issues abiertos](https://github.com/jusanchez6/s3-proto/issues) y la [guía de contribución](CONTRIBUTING.md). Los marcados como [`good first issue`](https://github.com/jusanchez6/s3-proto/labels/good%20first%20issue) son un buen punto de partida.

## Licencia

- **Hardware** (`hardware/`): [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)
- **Firmware, herramientas y documentación**: [MIT](LICENSES/MIT.txt)

Puedes usarlo, modificarlo y fabricarlo, incluso con fines comerciales, siempre que des crédito.

---

<div align="center">
Diseñada por <a href="https://github.com/jusanchez6">Julian Sanchez</a>
</div>

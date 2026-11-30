#!/usr/bin/env python3
"""Genera docs/pinout.svg (y docs/pinout.png si hay rsvg-convert).

Las posiciones de la placa, headers y componentes salen de
hardware/s3-proto.kicad_pcb (mm). Si cambia el PCB, actualiza las
constantes de la sección GEOMETRÍA y vuelve a correr:

    python3 tools/pinout/gen_pinout.py
"""
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT_SVG = ROOT / "docs" / "pinout.svg"
OUT_PNG = ROOT / "docs" / "pinout.png"

# ---------------------------------------------------------------- GEOMETRÍA (mm, coordenadas KiCad)
EDGE = (99.5, 51.0, 126.5, 103.34)          # x0, y0, x1, y1 del Edge.Cuts
J2_X, J3_X = 101.57, 124.43                  # headers izquierdo / derecho
PIN1_Y, PITCH = 52.0, 2.54                   # pin 1 arriba (lado antena)
MODULE = (104.0, 44.6, 122.0, 70.1)          # WROOM-1 18 x 25.5 mm (sobresale arriba)
ANTENNA_H = 6.4
USB = (112.952, 100.2072, 8.94, 7.3)         # centro x, y, ancho, alto
RGB = (108.75, 75.75)                        # WS2812 5x5
SW_EN = (117.73, 75.63)
SW_BOOT = (117.73, 80.68)
LDO = (108.64, 83.68)
D2 = (113.43, 91.76)
PWR_LED = (105.28, 99.73)

# ---------------------------------------------------------------- PINES
# (nombre, adc, touch, función, categoría de la función)
GPIO = {
    1: ("ADC1_CH0", "TOUCH1", None), 2: ("ADC1_CH1", "TOUCH2", None),
    3: ("ADC1_CH2", "TOUCH3", ("Strapping · JTAG sel", "strap")),
    4: ("ADC1_CH3", "TOUCH4", None), 5: ("ADC1_CH4", "TOUCH5", None),
    6: ("ADC1_CH5", "TOUCH6", None), 7: ("ADC1_CH6", "TOUCH7", None),
    8: ("ADC1_CH7", "TOUCH8", None), 9: ("ADC1_CH8", "TOUCH9", None),
    10: ("ADC1_CH9", "TOUCH10", None), 11: ("ADC2_CH0", "TOUCH11", None),
    12: ("ADC2_CH1", "TOUCH12", None), 13: ("ADC2_CH2", "TOUCH13", None),
    14: ("ADC2_CH3", "TOUCH14", None),
    15: ("ADC2_CH4", None, ("XTAL_32K_P", "xtal")),
    16: ("ADC2_CH5", None, ("XTAL_32K_N", "xtal")),
    17: ("ADC2_CH6", None, None),
    18: ("ADC2_CH7", None, None),
    21: (None, None, None), 38: (None, None, None),
    39: (None, None, ("MTCK", "jtag")), 40: (None, None, ("MTDO", "jtag")),
    41: (None, None, ("MTDI", "jtag")), 42: (None, None, ("MTMS", "jtag")),
    43: (None, None, ("Consola · flasheo", "uart")),
    44: (None, None, ("Consola · flasheo", "uart")),
    45: (None, None, ("Strapping · VDD_SPI", "strap")),
    46: (None, None, ("Strapping · modo boot", "strap")),
    47: (None, None, None),
    48: (None, None, ("LED RGB WS2812", "onboard")),
    0: (None, None, ("Botón BOOT · strapping", "strap")),
}

J2 = ["3V3", "EN", 4, 5, 6, 7, 15, 16, 17, 18, 8, 3, 46, 9, 10, 11, 12, "GND", "5V", "GND"]
J3 = [1, 2, 43, 44, 42, 41, 40, 39, 38, 0, 45, 48, 47, 21, 14, 13, "GND", "3V3", "5V", "GND"]

# ---------------------------------------------------------------- ESTILO
FONT = "Inter, 'Helvetica Neue', Arial, 'DejaVu Sans', sans-serif"
MONO = "'JetBrains Mono', 'DejaVu Sans Mono', monospace"
COL = {
    "gpio": ("#7bc96f", "#0d2b10"),
    "power": ("#d7263d", "#ffffff"),
    "gnd": ("#1d1d1f", "#ffffff"),
    "sys": ("#5c6bc0", "#ffffff"),
    "adc": ("#ffd54f", "#3b2c00"),
    "touch": ("#80deea", "#00363a"),
    "uart": ("#ba68c8", "#ffffff"),
    "jtag": ("#ff9f43", "#3a1d00"),
    "strap": ("#ef5350", "#ffffff"),
    "xtal": ("#a1887f", "#ffffff"),
    "onboard": ("#f06292", "#ffffff"),
    "i2c": ("#26a69a", "#ffffff"),
    "spi": ("#42a5f5", "#ffffff"),
    "rtc": ("#e0e0e0", "#37474f"),
    "pwm": ("#ffffff", "#2e7d32"),
}
K = 14.0                     # px por mm
ROW_H = 26                   # alto de las cajitas
COLS = [("num", 30), ("name", 70), ("rtc", 42), ("adc", 92), ("touch", 82), ("bus", 92), ("func", 176)]

# Pines por defecto (Arduino-ESP32 y pines IOMUX de SPI2/FSPI). Con la GPIO
# matrix cualquier periférico se puede mover a cualquier GPIO.
BUS = {
    8: ("I2C SDA", "i2c"), 9: ("I2C SCL", "i2c"),
    10: ("SPI CS", "spi"), 11: ("SPI MOSI", "spi"),
    12: ("SPI SCK", "spi"), 13: ("SPI MISO", "spi"),
    17: ("UART1 TX", "uart"), 18: ("UART1 RX", "uart"),
    43: ("UART0 TX", "uart"), 44: ("UART0 RX", "uart"),
}
RTC_GPIO = set(range(0, 22))   # GPIO0–21: dominio RTC (deep sleep / ULP)
GAP = 5
LEAD = 26                    # separación borde de placa → primera columna

W_SIDE = sum(w for _, w in COLS) + GAP * (len(COLS) - 1)
BOARD_W = (EDGE[2] - EDGE[0]) * K
MARGIN = 40
CANVAS_W = int(MARGIN * 2 + W_SIDE * 2 + LEAD * 2 + BOARD_W)
TOP = 150                    # espacio del título
OX = MARGIN + W_SIDE + LEAD - EDGE[0] * K
OY = TOP - MODULE[1] * K


def X(mm):
    return OX + mm * K


def Y(mm):
    return OY + mm * K


out = []


def add(s):
    out.append(s)


def rect(x, y, w, h, fill, rx=0, extra=""):
    add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" {extra}/>')


def text(x, y, s, size=13, fill="#111", weight=600, anchor="middle", family=FONT, extra=""):
    s = s.replace("&", "&amp;").replace("<", "&lt;")
    add(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}" dominant-baseline="central" {extra}>{s}</text>')


def chip(x, y, w, label, cat, size=12.5):
    bg, fg = COL[cat]
    rect(x, y - ROW_H / 2, w, ROW_H, bg, rx=5)
    text(x + w / 2, y, label, size=size, fill=fg)


# ---------------------------------------------------------------- PLACA
def draw_board():
    x0, y0, x1, y1 = EDGE
    # sombra + PCB
    rect(X(x0) + 6, Y(y0) + 8, (x1 - x0) * K, (y1 - y0) * K, "#000", rx=18, extra='opacity="0.18"')
    rect(X(x0), Y(y0), (x1 - x0) * K, (y1 - y0) * K, "#1f6b45", rx=18, extra='stroke="#14492f" stroke-width="2"')
    # headers
    for hx in (J2_X, J3_X):
        for i in range(20):
            cy = Y(PIN1_Y + i * PITCH)
            sq = i == 0
            if sq:
                rect(X(hx) - 11, cy - 11, 22, 22, "#d9b25f", rx=3)
            else:
                add(f'<circle cx="{X(hx):.1f}" cy="{cy:.1f}" r="11" fill="#d9b25f"/>')
            add(f'<circle cx="{X(hx):.1f}" cy="{cy:.1f}" r="5.5" fill="#0e2e1f"/>')
    # módulo
    mx0, my0, mx1, my1 = MODULE
    rect(X(mx0), Y(my0), (mx1 - mx0) * K, (my1 - my0) * K, "#222", rx=4)
    # antena (meandro)
    ay = Y(my0) + 10
    pts = []
    xs = [X(mx0) + 20 + i * 26 for i in range(9)]
    for i, xx in enumerate(xs):
        top, bot = ay, ay + ANTENNA_H * K - 26
        pts += [(xx, top), (xx, bot)] if i % 2 == 0 else [(xx, bot), (xx, top)]
    add('<polyline points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) +
        '" fill="none" stroke="#c9a54a" stroke-width="3" stroke-linejoin="round"/>')
    # blindaje metálico
    sx0, sy0 = X(mx0) + 10, Y(my0) + ANTENNA_H * K
    sw, sh = (mx1 - mx0) * K - 20, (my1 - my0 - ANTENNA_H) * K - 12
    add('<defs><linearGradient id="can" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#e9e9ec"/><stop offset="1" stop-color="#b9bbc2"/></linearGradient></defs>')
    rect(sx0, sy0, sw, sh, "url(#can)", rx=4, extra='stroke="#8d9099" stroke-width="1.5"')
    cx = sx0 + sw / 2
    text(cx, sy0 + sh * 0.36, "ESP32-S3", size=26, fill="#3a3d45", weight=800)
    text(cx, sy0 + sh * 0.36 + 30, "WROOM-1", size=17, fill="#3a3d45", weight=700)
    text(cx, sy0 + sh * 0.36 + 56, "N16R8", size=14, fill="#5a5e68", weight=600, family=MONO)
    # castellations
    for i in range(14):
        py = Y(51.6 + i * 1.27)
        rect(X(mx0) - 3, py - 3.5, 8, 7, "#d9b25f", rx=1)
        rect(X(mx1) - 5, py - 3.5, 8, 7, "#d9b25f", rx=1)
    for i in range(12):
        px = X(106.02 + i * 1.27)
        rect(px - 3.5, Y(my1) - 5, 7, 8, "#d9b25f", rx=1)

    # LED RGB
    rx_, ry_ = RGB
    rect(X(rx_) - 2.5 * K, Y(ry_) - 2.5 * K, 5 * K, 5 * K, "#f4f4f2", rx=4, extra='stroke="#bbb"')
    add(f'<circle cx="{X(rx_):.1f}" cy="{Y(ry_):.1f}" r="{1.9 * K:.1f}" fill="#efe3c8"/>')
    add(f'<circle cx="{X(rx_):.1f}" cy="{Y(ry_):.1f}" r="5" fill="#ff4d8d"/>'
        f'<circle cx="{X(rx_) - 9:.1f}" cy="{Y(ry_) + 5:.1f}" r="4" fill="#4dd27b"/>'
        f'<circle cx="{X(rx_) + 9:.1f}" cy="{Y(ry_) + 5:.1f}" r="4" fill="#4d8dff"/>')
    text(X(rx_), Y(ry_) + 3.3 * K, "RGB · IO48", size=11, fill="#e8f5ec", weight=700)

    # botones
    for (bx, by), lab in ((SW_EN, "EN"), (SW_BOOT, "BOOT")):
        rect(X(bx) - 2.2 * K, Y(by) - 1.7 * K, 4.4 * K, 3.4 * K, "#e8e2d4", rx=3, extra='stroke="#b9b09a"')
        add(f'<circle cx="{X(bx):.1f}" cy="{Y(by):.1f}" r="{1.1 * K:.1f}" fill="#fafafa" stroke="#ccc"/>')
        text(X(bx) + 3.1 * K, Y(by), lab, size=11, fill="#e8f5ec", weight=800, anchor="start")

    # LDO (SOT-223 girado)
    lx, ly = LDO
    rect(X(lx) - 1.8 * K, Y(ly) - 3.3 * K, 3.6 * K, 6.6 * K, "#1a1a1a", rx=2)
    text(X(lx), Y(ly), "3V3", size=11, fill="#9a9a9a", weight=700)
    # diodo
    dx, dy = D2
    rect(X(dx) - 2.2 * K, Y(dy) - 1.3 * K, 4.4 * K, 2.6 * K, "#1a1a1a", rx=2)
    rect(X(dx) - 2.2 * K, Y(dy) - 1.3 * K, 0.6 * K, 2.6 * K, "#9a9a9a")
    # LED power
    px, py = PWR_LED
    rect(X(px) - 0.7 * K, Y(py) - 1.1 * K, 1.4 * K, 2.2 * K, "#ff5a5a", rx=2)
    text(X(px) + 1.3 * K, Y(py) - 2.0 * K, "PWR", size=10, fill="#e8f5ec", weight=800, anchor="start")

    # USB-C
    ux, uy, uw, uh = USB
    add('<defs><linearGradient id="usb" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#d8dadf"/><stop offset="1" stop-color="#9ea2ab"/></linearGradient></defs>')
    rect(X(ux - uw / 2), Y(uy - uh / 2), uw * K, uh * K, "url(#usb)", rx=6, extra='stroke="#7c808a" stroke-width="1.5"')
    rect(X(ux - uw / 2) + 22, Y(uy + uh / 2) - 22, uw * K - 44, 14, "#2b2d31", rx=7)
    text(X(ux), Y(uy) - 8, "USB-C", size=13, fill="#3a3d45", weight=800)
    text(X(ux), Y(uy) + 10, "D− IO19 · D+ IO20", size=10, fill="#3a3d45", weight=600)

    # etiquetas de headers
    text(X(J2_X) + 18, Y(PIN1_Y + 19 * PITCH), "J2", size=12, fill="#e8f5ec", weight=800, anchor="start")
    text(X(J3_X) - 18, Y(PIN1_Y + 19 * PITCH), "J3", size=12, fill="#e8f5ec", weight=800, anchor="end")


# ---------------------------------------------------------------- ETIQUETAS
def draw_side(pins, hx, side):
    """side = -1 izquierda, +1 derecha."""
    edge_x = X(EDGE[0]) if side < 0 else X(EDGE[2])
    start = edge_x + side * LEAD
    for i, p in enumerate(pins):
        y = Y(PIN1_Y + i * PITCH)
        num = i + 1
        add(f'<line x1="{X(hx):.1f}" y1="{y:.1f}" x2="{start:.1f}" y2="{y:.1f}" stroke="#9aa0a6" stroke-width="1.5"/>')
        # columnas, empezando junto a la placa y hacia afuera
        cells = {"num": (str(num), None)}
        if isinstance(p, str):
            cat = {"3V3": "power", "5V": "power", "GND": "gnd", "EN": "sys"}[p]
            cells["name"] = (p, cat)
            if p == "EN":
                cells["func"] = ("Reset · botón EN (CHIP_PU)", "sys")
            elif p == "5V":
                cells["func"] = ("VBUS − diodo (≈4.6 V)", "power")
            elif p == "3V3":
                cells["func"] = ("Salida LDO AMS1117", "power")
        else:
            adc, touch, func = GPIO[p]
            cells["name"] = (f"GPIO{p}", "gpio")
            if adc:
                cells["adc"] = (adc, "adc")
            if touch:
                cells["touch"] = (touch, "touch")
            if p in BUS:
                cells["bus"] = BUS[p]
            if p in RTC_GPIO:
                cells["rtc"] = ("RTC", "rtc")
            if func:
                cells["func"] = func
        x = start
        for key, w in COLS:
            cx0 = x if side > 0 else x - w
            if key in cells:
                lab, cat = cells[key]
                if key == "num":
                    add(f'<circle cx="{cx0 + w / 2:.1f}" cy="{y:.1f}" r="12" fill="#ffffff" stroke="#5f6368" stroke-width="1.5"/>')
                    text(cx0 + w / 2, y, lab, size=11.5, fill="#202124", weight=700, family=MONO)
                else:
                    chip(cx0, y, w, lab, cat, size={"func": 12, "rtc": 10.5}.get(key, 12.5))
            x += side * (w + GAP)


def draw_header():
    text(MARGIN, 52, "s3-proto", size=40, fill="#111", weight=800, anchor="start")
    text(MARGIN, 92, "Pinout · ESP32-S3-WROOM-1-N16R8 · vista superior", size=17, fill="#5f6368",
         weight=500, anchor="start")
    # leyenda
    items = [("Alimentación", "power"), ("GND", "gnd"), ("GPIO", "gpio"), ("Sistema", "sys"),
             ("ADC", "adc"), ("Touch", "touch"), ("UART", "uart"), ("JTAG", "jtag"),
             ("I2C", "i2c"), ("SPI", "spi"), ("RTC · deep sleep", "rtc"),
             ("Strapping", "strap"), ("XTAL 32 kHz", "xtal"), ("En la placa", "onboard"),
             ("PWM en todos los GPIO", "pwm")]
    lx = CANVAS_W - MARGIN
    row_y = [44, 80]
    per_row = 8
    for r in range(2):
        chunk = items[r * per_row:(r + 1) * per_row]
        x = lx
        for lab, cat in reversed(chunk):
            w = len(lab) * 7.6 + 26
            x -= w
            chip(x, row_y[r], w, lab, cat, size=12)
            if cat == "pwm":
                rect(x, row_y[r] - ROW_H / 2, w, ROW_H, "none", rx=5, extra='stroke="#2e7d32" stroke-width="1.5"')
            x -= 8


def draw_notes(y):
    notes = [
        "Todos los GPIO son de 3.3 V: no toleran 5 V.",
        "PWM (LEDC, 8 canales · MCPWM): sale por cualquier GPIO de salida.",
        "I2C, SPI y UART por defecto son los de Arduino-ESP32; por la GPIO matrix cualquier periférico va a cualquier GPIO.",
        "SPI en GPIO10–13 va por IOMUX (FSPI) y llega a 80 MHz; por la GPIO matrix el máximo es menor.",
        "RTC (GPIO0–21): pueden despertar al chip del deep sleep y los usa el coprocesador ULP.",
        "ADC2 (GPIO11–18) no se puede usar mientras el Wi-Fi está activo.",
        "Strapping (GPIO0, 3, 45, 46): no forzarlos a un nivel durante el arranque.",
        "GPIO35–37 los usa la PSRAM octal (N16R8) y no salen a los headers.",
        "Modo descarga: mantener BOOT, pulsar EN y soltar BOOT.",
    ]
    text(MARGIN, y, "Notas", size=16, fill="#111", weight=800, anchor="start")
    for i, n in enumerate(notes):
        cy = y + 30 + i * 24
        add(f'<circle cx="{MARGIN + 6}" cy="{cy}" r="3.5" fill="#5f6368"/>')
        text(MARGIN + 20, cy, n, size=14, fill="#3c4043", weight=500, anchor="start")
    return y + 30 + len(notes) * 24


def main():
    draw_board()
    draw_side(J2, J2_X, -1)
    draw_side(J3, J3_X, +1)
    draw_header()
    end = draw_notes(Y(EDGE[3]) + 60)
    h = int(end + 30)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}" height="{h}" '
           f'viewBox="0 0 {CANVAS_W} {h}">\n'
           f'<rect width="100%" height="100%" fill="#ffffff"/>\n' + "\n".join(out) + "\n</svg>\n")
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(svg, encoding="utf-8")
    print("SVG:", OUT_SVG)
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-z", "2", "-o", str(OUT_PNG), str(OUT_SVG)], check=True)
        print("PNG:", OUT_PNG)


if __name__ == "__main__":
    main()

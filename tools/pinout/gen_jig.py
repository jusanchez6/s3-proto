#!/usr/bin/env python3
"""Genera docs/autotest-jig.svg (y .png): cómo cablear la s3-proto para el
autodiagnóstico (issue #1). Reutiliza el dibujo de la placa de gen_pinout.py.

    python3 tools/pinout/gen_jig.py
"""
import shutil
import subprocess

import gen_pinout as g

OUT_SVG = g.ROOT / "docs" / "autotest-jig.svg"
OUT_PNG = g.ROOT / "docs" / "autotest-jig.png"

J2, J3 = g.J2, g.J3

# Pares del jig: (header, pin_a, pin_b). Los pines van en orden físico.
PARES = [
    ("J2", 3, 4), ("J2", 5, 6), ("J2", 7, 8), ("J2", 9, 10), ("J2", 11, 14), ("J2", 15, 16),
    ("J3", 1, 2), ("J3", 3, 4), ("J3", 5, 6), ("J3", 7, 8), ("J3", 13, 14), ("J3", 15, 16),
]
CRUZADO = (("J2", 17), ("J3", 9))   # GPIO12 <-> GPIO38, cable largo
COLORES = ["#e53935", "#fb8c00", "#fdd835", "#43a047", "#00acc1", "#1e88e5",
           "#8e24aa", "#d81b60", "#6d4c41", "#00897b", "#3949ab", "#7cb342"]
CRUZ_COLOR = "#f57c00"

# Pines que NO llevan cable y por qué
EXCLUIDOS = {
    "3V3": "alimentación", "5V": "alimentación", "GND": "tierra", "EN": "reset",
    0: "strapping · se prueba con BOOT", 3: "strapping · solo paso 1",
    45: "strapping · solo paso 1", 46: "strapping · solo paso 1",
    48: "LED RGB · prueba visual",
}
NOTAS_PAR = {("J3", 3): "UART0 TX↔RX: prueba también la UART", ("J2", 11): "I2C SDA↔SCL"}

# ---------------------------------------------------------------- layout
NUM_W, NAME_W, BR_W, DESC_W = 30, 84, 46, 250
SIDE_W = NUM_W + NAME_W + BR_W + DESC_W + 3 * g.GAP
g.MARGIN = 40
g.LEAD = 26
g.CANVAS_W = int(g.MARGIN * 2 + SIDE_W * 2 + g.LEAD * 2 + g.BOARD_W)
g.TOP = 170
g.OX = g.MARGIN + SIDE_W + g.LEAD - g.EDGE[0] * g.K
g.OY = g.TOP - g.MODULE[1] * g.K
X, Y, add, text, rect = g.X, g.Y, g.add, g.text, g.rect


def nombre(p):
    return p if isinstance(p, str) else f"GPIO{p}"


def pin_y(n):
    return Y(g.PIN1_Y + (n - 1) * g.PITCH)


def side_info(hdr):
    if hdr == "J2":
        return J2, g.J2_X, -1, X(g.EDGE[0])
    return J3, g.J3_X, +1, X(g.EDGE[2])


def col_x(edge, side, offset, w):
    """x izquierda de una columna a `offset` px del borde de la placa."""
    return edge + offset if side > 0 else edge - offset - w


def draw_labels(hdr, color_de):
    pins, hx, side, edge = side_info(hdr)
    for i, p in enumerate(pins):
        n = i + 1
        y = pin_y(n)
        x_num = col_x(edge, side, g.LEAD, NUM_W)
        x_name = col_x(edge, side, g.LEAD + NUM_W + g.GAP, NAME_W)
        x_desc = col_x(edge, side, g.LEAD + NUM_W + NAME_W + BR_W + 3 * g.GAP, DESC_W)
        add(f'<line x1="{X(hx):.1f}" y1="{y:.1f}" x2="{x_num + (NUM_W if side < 0 else 0):.1f}" '
            f'y2="{y:.1f}" stroke="#9aa0a6" stroke-width="1.5"/>')
        add(f'<circle cx="{x_num + NUM_W / 2:.1f}" cy="{y:.1f}" r="12" fill="#fff" stroke="#5f6368" stroke-width="1.5"/>')
        text(x_num + NUM_W / 2, y, str(n), size=11.5, fill="#202124", weight=700, family=g.MONO)
        excl = EXCLUIDOS.get(p)
        if excl:
            rect(x_name, y - g.ROW_H / 2, NAME_W, g.ROW_H, "#eceff1", rx=5, extra='stroke="#cfd8dc"')
            text(x_name + NAME_W / 2, y, nombre(p), size=12, fill="#90a4ae")
            anchor = "start" if side > 0 else "end"
            tx = x_desc if side > 0 else x_desc + DESC_W
            text(tx, y, "✕ " + excl if side > 0 else excl + " ✕", size=12, fill="#90a4ae",
                 weight=500, anchor=anchor)
        else:
            c = color_de.get((hdr, n), "#7bc96f")
            rect(x_name, y - g.ROW_H / 2, NAME_W, g.ROW_H, c, rx=5)
            text(x_name + NAME_W / 2, y, nombre(p), size=12.5, fill="#fff",
                 extra='stroke="#00000033" stroke-width="0.6" paint-order="stroke"')


def draw_bracket(hdr, a, b, color, idx):
    pins, hx, side, edge = side_info(hdr)
    x_in = col_x(edge, side, g.LEAD + NUM_W + NAME_W + 2 * g.GAP, 0)
    depth = 20 if b - a == 1 else 36
    x_out = x_in + side * depth
    ya, yb = pin_y(a), pin_y(b)
    r = 8
    d = (f"M{x_in:.1f},{ya:.1f} H{x_out - side * r:.1f} "
         f"Q{x_out:.1f},{ya:.1f} {x_out:.1f},{ya + r:.1f} V{yb - r:.1f} "
         f"Q{x_out:.1f},{yb:.1f} {x_out - side * r:.1f},{yb:.1f} H{x_in:.1f}")
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>')
    for yy in (ya, yb):
        add(f'<circle cx="{x_in:.1f}" cy="{yy:.1f}" r="4.5" fill="{color}"/>')
    # descripción del par
    x_desc = col_x(edge, side, g.LEAD + NUM_W + NAME_W + BR_W + 3 * g.GAP, DESC_W)
    ym = (ya + yb) / 2 if b - a == 1 else (ya + yb) / 2
    desc = f"{nombre(pins[a - 1])} ↔ {nombre(pins[b - 1])}"
    extra = NOTAS_PAR.get((hdr, a))
    anchor = "start" if side > 0 else "end"
    tx = x_desc if side > 0 else x_desc + DESC_W
    if b - a == 1:
        text(tx, ym, f"Cable {idx}: {desc}", size=12.5, fill="#202124", weight=700, anchor=anchor)
    else:
        # rango 12-13 ocupado por excluidos: la etiqueta va en la fila del primer pin
        pass
    if extra and b - a == 1:
        text(tx, ym + 17, extra, size=11, fill="#5f6368", weight=500, anchor=anchor)
    return desc


def draw_cross():
    (h1, n1), (h2, n2) = CRUZADO
    x1, y1 = X(g.J2_X), pin_y(n1)
    x2, y2 = X(g.J3_X), pin_y(n2)
    add(f'<path d="M{x1:.1f},{y1:.1f} C{x1 + 120:.1f},{y1 + 40:.1f} {x2 - 120:.1f},{y2 - 120:.1f} {x2:.1f},{y2:.1f}" '
        f'fill="none" stroke="#00000055" stroke-width="9" stroke-linecap="round"/>')
    add(f'<path d="M{x1:.1f},{y1:.1f} C{x1 + 120:.1f},{y1 + 40:.1f} {x2 - 120:.1f},{y2 - 120:.1f} {x2:.1f},{y2:.1f}" '
        f'fill="none" stroke="{CRUZ_COLOR}" stroke-width="5" stroke-linecap="round"/>')
    for x, y in ((x1, y1), (x2, y2)):
        add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{CRUZ_COLOR}" stroke="#fff" stroke-width="2"/>')
    for hdr, n, otro in ((h1, n1, f"J3-{n2} GPIO38"), (h2, n2, f"J2-{n1} GPIO12")):
        pins, hx, side, edge = side_info(hdr)
        x_desc = col_x(edge, side, g.LEAD + NUM_W + NAME_W + BR_W + 3 * g.GAP, DESC_W)
        anchor = "start" if side > 0 else "end"
        tx = x_desc if side > 0 else x_desc + DESC_W
        text(tx, pin_y(n), f"Cable 13: largo, a {otro}", size=12.5, fill="#202124", weight=700, anchor=anchor)


def draw_header():
    text(g.MARGIN, 52, "s3-proto · jig de autodiagnóstico", size=36, fill="#111", weight=800, anchor="start")
    text(g.MARGIN, 92, "Cómo cablear los headers para el firmware autotest (issue #1) · vista superior",
         size=17, fill="#5f6368", weight=500, anchor="start")
    text(g.MARGIN, 124, "13 cables dupont macho-macho en la protoboard. Alimenta solo por USB-C; "
         "no conectes nada a 3V3, 5V, GND ni EN.", size=15, fill="#3c4043", weight=600, anchor="start")


def draw_steps(y):
    w = (g.CANVAS_W - 2 * g.MARGIN - 30) / 2
    pasos = [
        ("1", "Sin cables → busca CORTOS", "#1e88e5", [
            "Placa sola en la protoboard, sin ningún cable.",
            "El firmware pone cada GPIO en alto, uno por uno,",
            "y revisa que ningún otro pin lo siga.",
            "Si GPIO5 sube junto con GPIO4: puente de soldadura.",
            "Incluye strapping (GPIO3, 45, 46) y GPIO48: ya arrancó.",
        ]),
        ("2", "Con cables → busca ABIERTOS", "#43a047", [
            "Pon los 13 cables y pulsa BOOT para seguir.",
            "Cada pin de un par empuja al otro, en los dos sentidos.",
            "Si la pareja no responde: junta abierta en uno de los",
            "dos (header o castellation del módulo).",
            "GPIO0 se prueba aparte: te pide pulsar BOOT.",
        ]),
    ]
    for i, (num, titulo, c, lineas) in enumerate(pasos):
        x = g.MARGIN + i * (w + 30)
        h = 40 + 26 * len(lineas) + 20
        rect(x, y, w, h, "#f8f9fa", rx=12, extra=f'stroke="{c}" stroke-width="2"')
        add(f'<circle cx="{x + 30}" cy="{y + 32}" r="16" fill="{c}"/>')
        text(x + 30, y + 32, num, size=17, fill="#fff", weight=800)
        text(x + 56, y + 32, titulo, size=18, fill="#111", weight=800, anchor="start")
        for j, l in enumerate(lineas):
            text(x + 24, y + 70 + j * 26, l, size=14, fill="#3c4043", weight=500, anchor="start")
    y2 = y + 40 + 26 * 5 + 20 + 34
    text(g.MARGIN, y2, "¿Por qué dos pasos?", size=15, fill="#111", weight=800, anchor="start")
    text(g.MARGIN, y2 + 26, "Con el cable puesto, un puente de soldadura entre los dos pines del par se ve igual que el cable. "
         "Por eso los cortos se buscan antes, sin cables. Además, los headers siguen el orden de los", size=14, fill="#3c4043", weight=500, anchor="start")
    text(g.MARGIN, y2 + 48, "castellations del módulo: los vecinos en el header son justo los pines más propensos a puentearse.", size=14, fill="#3c4043", weight=500, anchor="start")
    return y2 + 70


def main():
    color_de = {}
    for i, (hdr, a, b) in enumerate(PARES):
        color_de[(hdr, a)] = color_de[(hdr, b)] = COLORES[i]
    for hdr, n in CRUZADO:
        color_de[(hdr, n)] = CRUZ_COLOR

    g.draw_board()
    draw_header()
    draw_labels("J2", color_de)
    draw_labels("J3", color_de)
    idx = 1
    for i, (hdr, a, b) in enumerate(PARES):
        draw_bracket(hdr, a, b, COLORES[i], idx)
        if b - a > 1:
            # par que salta los strapping: etiqueta en la fila del primer pin, debajo del nombre
            pins, hx, side, edge = side_info(hdr)
            x_desc = col_x(edge, side, g.LEAD + NUM_W + NAME_W + BR_W + 3 * g.GAP, DESC_W)
            anchor = "start" if side > 0 else "end"
            tx = x_desc if side > 0 else x_desc + DESC_W
            text(tx, pin_y(a), f"Cable {idx}: {nombre(J2[a - 1])} ↔ {nombre(J2[b - 1])} (salta 12-13)",
                 size=12.5, fill="#202124", weight=700, anchor=anchor)
            text(tx, pin_y(b), NOTAS_PAR.get((hdr, a), ""), size=11, fill="#5f6368", weight=500, anchor=anchor)
        idx += 1
    draw_cross()
    end = draw_steps(Y(g.EDGE[3]) + 50)
    h = int(end + 20)
    W = g.CANVAS_W
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}">\n'
           f'<rect width="100%" height="100%" fill="#ffffff"/>\n' + "\n".join(g.out) + "\n</svg>\n")
    OUT_SVG.write_text(svg, encoding="utf-8")
    print("SVG:", OUT_SVG)
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-z", "2", "-o", str(OUT_PNG), str(OUT_SVG)], check=True)
        print("PNG:", OUT_PNG)


if __name__ == "__main__":
    main()

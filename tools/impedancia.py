#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "shapely"]
# ///
"""Impedancia de pistas y pares diferenciales a partir de un proyecto KiCad.

Lee el apilado (stackup) y el ruteo del .kicad_pcb, las net classes del .kicad_pro, y
resuelve el corte transversal con un solver 2D cuasi-estatico (Laplace por volumenes
finitos). Dos resoluciones por caso, con dielectricos (C) y en aire (C0):

    Z = 1 / (c * sqrt(C * C0))      er_eff = C / C0      tpd = sqrt(er_eff) / c

Par: modo impar (+1/-1 V) -> Zdiff = 2*Zodd; modo par (+1/+1 V) -> Zcm = Zeven/2.

Uso (con uv no hace falta instalar nada; si no, pip install numpy scipy shapely):

    uv run tools/impedancia.py analizar hardware/s3-proto.kicad_pcb [--objetivo 90]
    uv run tools/impedancia.py tabla    hardware/s3-proto.kicad_pcb [--md]
    uv run tools/impedancia.py calc     hardware/s3-proto.kicad_pcb --capa F.Cu --w 0.2 --s 0.2
    uv run tools/impedancia.py validar

Limites: cuasi-estatico (sin perdidas, efecto pelicular ni dispersion), pistas de seccion
rectangular, er nominal del apilado. Vale para USB 2.0, Ethernet, CAN, LVDS lentos; para
varios GHz usar un solver de onda completa o pedir control de impedancia al fabricante.
"""
import argparse
import fnmatch
import functools
import json
import math
import pathlib
import re
import sys
from collections import Counter
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from scipy.optimize import brentq
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from shapely.validation import make_valid

C0 = 299_792_458.0
E0 = 8.854187817e-12


# ---------------------------------------------------------------------------
# Lectura de ficheros KiCad (s-expresiones)
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse_sexpr(text):
    stack = [[]]
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        if tok == "(":
            stack.append([])
        elif tok == ")":
            node = stack.pop()
            stack[-1].append(node)
        elif tok[0] == '"':
            stack[-1].append(tok[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(tok)
    return stack[0][0]


def children(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def child(node, key):
    found = children(node, key)
    return found[0] if found else None


def value(node, key, default=None):
    c = child(node, key)
    return c[1] if c and len(c) > 1 else default


@dataclass
class Capa:
    nombre: str
    tipo: str            # copper | dielectric | mask
    espesor: float       # mm
    er: float = 1.0
    material: str = ""


def leer_stackup(pcb):
    """Capas ordenadas de arriba (F) a abajo (B): mascaras, cobres y dielectricos."""
    setup = child(pcb, "setup")
    stack = child(setup, "stackup") if setup else None
    if stack is None:
        sys.exit("El .kicad_pcb no tiene stackup definido (Board Setup -> Physical Stackup).")
    capas = []
    for c in children(stack, "layer"):
        nombre, tipo = c[1], (value(c, "type") or "").lower()
        espesor = float(value(c, "thickness", 0) or 0)
        er = float(value(c, "epsilon_r", 1) or 1)
        material = value(c, "material", "") or ""
        if tipo == "copper":
            capas.append(Capa(nombre, "copper", espesor))
        elif tipo in ("core", "prepreg") or nombre.startswith("dielectric"):
            capas.append(Capa(nombre, "dielectric", espesor, er, f"{tipo} {material}".strip()))
        elif "solder mask" in tipo:
            capas.append(Capa(nombre, "mask", espesor, er, material))
    return capas


@dataclass
class Placa:
    stackup: list
    segmentos: dict      # net -> list[(capa, LineString, ancho)]
    vias: dict           # net -> list[(x, y, diametro)]
    zonas: dict          # (net, capa) -> geometria rellena


def leer_placa(ruta):
    pcb = parse_sexpr(pathlib.Path(ruta).read_text(encoding="utf-8"))
    # KiCad <= 9 referencia las nets por numero; KiCad 10 por nombre
    numeros = {c[1]: c[2] for c in children(pcb, "net") if len(c) > 2}

    def net_de(node):
        n = child(node, "net")
        if n is None:
            return None
        nombre = n[-1] if len(n) > 2 else n[1]
        return numeros.get(nombre, nombre) if len(n) == 2 else nombre

    segmentos, vias, zonas = {}, {}, {}
    for s in children(pcb, "segment") + children(pcb, "arc"):
        net = net_de(s)
        a = tuple(map(float, child(s, "start")[1:3]))
        b = tuple(map(float, child(s, "end")[1:3]))
        mid = child(s, "mid")
        pts = [a, tuple(map(float, mid[1:3])), b] if mid else [a, b]
        segmentos.setdefault(net, []).append(
            (value(s, "layer"), LineString(pts), float(value(s, "width"))))
    for v in children(pcb, "via"):
        at = child(v, "at")
        vias.setdefault(net_de(v), []).append(
            (float(at[1]), float(at[2]), float(value(v, "size", 0))))
    for z in children(pcb, "zone"):
        net = value(z, "net_name") or net_de(z)
        for fp in children(z, "filled_polygon"):
            pts = [(float(p[1]), float(p[2])) for p in child(fp, "pts")[1:] if p[0] == "xy"]
            if len(pts) > 2:
                g = make_valid(Polygon(pts))
                clave = (net, value(fp, "layer"))
                zonas[clave] = unary_union([zonas[clave], g]) if clave in zonas else g
    return Placa(leer_stackup(pcb), segmentos, vias, zonas)


def leer_netclasses(ruta_pcb):
    pro = pathlib.Path(ruta_pcb).with_suffix(".kicad_pro")
    if not pro.exists():
        return {}, []
    ns = json.loads(pro.read_text(encoding="utf-8")).get("net_settings", {})
    clases = {c["name"]: c for c in ns.get("classes", [])}
    patrones = [(p["pattern"], p["netclass"]) for p in ns.get("netclass_patterns") or []]
    patrones += list((ns.get("netclass_assignments") or {}).items())
    return clases, patrones


def netclass_de(net, clases, patrones):
    for patron, clase in patrones:
        if fnmatch.fnmatchcase(net, patron) or fnmatch.fnmatchcase(net.split("/")[-1], patron):
            return clases.get(clase, {"name": clase})
    return clases.get("Default", {"name": "Default"})


# ---------------------------------------------------------------------------
# Corte transversal y solver 2D
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Seccion:
    """Corte con y=0 en la cara del plano de referencia inferior, eje y hacia la pista."""
    bandas: tuple        # ((y0, y1, er), ...) dielectricos fuera de la banda de la pista
    yb: float            # cara inferior de la pista
    t: float             # espesor de cobre
    er_relleno: float    # er alrededor de la pista (prepreg en internas, aire en externas)
    mascara: tuple       # (espesor, er) conformal en capa externa, o ()
    ytop: float          # plano superior (stripline) o techo de aire
    plano_arriba: bool
    descripcion: str


def seccion_para(stackup, capa, abajo, arriba):
    """Corte para una pista en `capa` con planos en las capas `abajo`/`arriba` (o None).

    `abajo`/`arriba` son relativos al orden del stackup (abajo = hacia B.Cu). Las capas de
    cobre intermedias que no son plano se tratan como dielectrico del vecino.
    """
    idx = {c.nombre: i for i, c in enumerate(stackup)}
    i = idx[capa]
    if abajo is None and arriba is None:
        raise ValueError(f"{capa}: sin plano de referencia")
    # orientamos para que y=0 sea un plano: si no hay plano abajo, se invierte el stackup
    if abajo is None:
        stackup = stackup[::-1]
        idx = {c.nombre: k for k, c in enumerate(stackup)}
        i, abajo, arriba = idx[capa], arriba, None
    j = idx[abajo]
    t = stackup[i].espesor

    def er_vecino(k, paso):
        while 0 <= k < len(stackup) and stackup[k].tipo != "dielectric":
            k += paso
        return stackup[k].er if 0 <= k < len(stackup) else 1.0

    bandas, y = [], 0.0
    for k in range(j - 1, i, -1):                       # del plano hacia la pista
        c = stackup[k]
        er = c.er if c.tipo == "dielectric" else er_vecino(k - 1, -1)
        bandas.append((y, y + c.espesor, er))
        y += c.espesor
    yb = y
    externa = all(c.tipo != "copper" for c in stackup[:i])
    if externa:
        m = stackup[i - 1] if i > 0 and stackup[i - 1].tipo == "mask" else None
        mascara = (m.espesor, m.er) if m else ()
        er_relleno = 1.0
        ytop = yb + t + max(2.0, 10 * yb)
        plano_arriba = False
    else:
        mascara = ()
        vecinos = [c for c in (stackup[i - 1], stackup[i + 1]) if c.tipo == "dielectric"]
        prepreg = [c for c in vecinos if "prepreg" in c.material]
        er_relleno = (prepreg or vecinos)[0].er
        y = yb + t
        fin = idx[arriba] if arriba else -1
        for k in range(i - 1, fin, -1):
            c = stackup[k]
            if c.tipo == "mask":
                bandas.append((y, y + c.espesor, c.er))
            else:
                er = c.er if c.tipo == "dielectric" else er_vecino(k - 1, -1)
                bandas.append((y, y + c.espesor, er))
            y += c.espesor
        plano_arriba = arriba is not None
        ytop = y if plano_arriba else y + max(2.0, 10 * yb)
    desc = f"{capa} sobre {abajo}" + (f" y bajo {arriba}" if arriba else "") + \
        f", h={yb:.4f} mm, t={t * 1000:.1f} um"
    return Seccion(tuple(bandas), yb, t, er_relleno, mascara, ytop, plano_arriba, desc)


def _malla(a, b, claves, fino, maximo):
    claves = sorted({k for k in claves if a <= k <= b} | {a, b})
    pts = [a]
    while pts[-1] < b - 1e-12:
        x = pts[-1]
        d = min(abs(x - k) for k in claves)
        siguiente = min(k for k in claves if k > x + 1e-12)
        pts.append(min(x + min(maximo, fino + 0.3 * d), siguiente))
    return np.array(pts)


def _pistas_x(w, s, n):
    return [(-w / 2, w / 2)] if n == 1 else [(-s / 2 - w, -s / 2), (s / 2, s / 2 + w)]


@functools.lru_cache(maxsize=512)
def capacidades(sec, w, s, g, n, con_dielectrico, fino=0.004):
    """Matriz de capacidades de Maxwell (F/m) de n=1 o 2 pistas. g = GND coplanar o None."""
    trazas = _pistas_x(w, s, n)
    izq, der = trazas[0][0], trazas[-1][1]
    yb, t = sec.yb, sec.t
    tm = sec.mascara[0] if sec.mascara else 0.0
    fino = min(fino, t / 3)
    ancho = max(2.0, 10 * max(yb, sec.ytop - yb - t)) + (der - izq) / 2
    if g:
        ancho = min(ancho, max(2.0, 4 * yb) + g + (der - izq) / 2)
    bordes = [x for a, b in trazas for x in (a, b)]
    xk = bordes + [x + d for x in bordes for d in (-tm, tm) if tm]
    if g:
        xk += [izq - g, der + g] + ([izq - g + tm, der + g - tm] if tm else [])
    yk = [0, yb, yb + t, sec.ytop] + [b for y0, y1, _ in sec.bandas for b in (y0, y1)]
    if tm:
        yk += [yb + tm, yb + t + tm]
    x = _malla(-ancho, ancho, xk, fino, 0.1)
    y = _malla(0, sec.ytop, yk, fino, 0.1)
    nx, ny = len(x), len(y)

    X, Y = np.meshgrid((x[:-1] + x[1:]) / 2, (y[:-1] + y[1:]) / 2, indexing="ij")
    eps = np.ones((nx - 1, ny - 1))
    if con_dielectrico:
        for y0, y1, er in sec.bandas:
            eps[(Y > y0) & (Y < y1)] = er
        eps[(Y > yb) & (Y < yb + t)] = sec.er_relleno
        if tm:
            m = (Y > yb) & (Y < yb + tm)
            for a, b in trazas:
                m |= (X > a - tm) & (X < b + tm) & (Y > yb) & (Y < yb + t + tm)
            if g:
                m |= ((X < izq - g + tm) | (X > der + g - tm)) & (Y > yb) & (Y < yb + t + tm)
            eps[m] = sec.mascara[1]

    XN, YN = np.meshgrid(x, y, indexing="ij")
    tol = 1e-9
    cond = np.zeros((nx, ny), int)
    cobre = (YN >= yb - tol) & (YN <= yb + t + tol)
    for k, (a, b) in enumerate(trazas, start=1):
        cond[(XN >= a - tol) & (XN <= b + tol) & cobre] = k
    if g:
        cond[((XN <= izq - g + tol) | (XN >= der + g - tol)) & cobre] = -1
    cond[:, 0] = cond[:, -1] = cond[0, :] = cond[-1, :] = -1

    # volumenes finitos: conductancia de cada arista de la malla
    dx, dy = np.diff(x), np.diff(y)
    ep_y = np.pad(eps, ((0, 0), (1, 1)), constant_values=1.0)
    dyp = np.pad(dy, (1, 1))
    I, J = np.meshgrid(np.arange(nx - 1), np.arange(ny), indexing="ij")
    gx = (ep_y[I, J] * dyp[J] + ep_y[I, J + 1] * dyp[J + 1]) / 2 / dx[I]
    ep_x = np.pad(eps, ((1, 1), (0, 0)), constant_values=1.0)
    dxp = np.pad(dx, (1, 1))
    I2, J2 = np.meshgrid(np.arange(nx), np.arange(ny - 1), indexing="ij")
    gy = (ep_x[I2, J2] * dxp[I2] + ep_x[I2 + 1, J2] * dxp[I2 + 1]) / 2 / dy[J2]
    a = np.concatenate([(I * ny + J).ravel(), (I2 * ny + J2).ravel()])
    b = np.concatenate([((I + 1) * ny + J).ravel(), (I2 * ny + J2 + 1).ravel()])
    gg = np.concatenate([gx.ravel(), gy.ravel()])
    N = nx * ny
    K = sp.coo_matrix((np.concatenate([gg, gg, -gg, -gg]),
                       (np.concatenate([a, b, a, b]), np.concatenate([a, b, b, a]))),
                      shape=(N, N)).tocsr()
    c = cond.ravel()
    libre, fijo = np.where(c == 0)[0], np.where(c != 0)[0]
    lu = spl.splu(K[libre][:, libre].tocsc())
    Kfx = K[libre][:, fijo]
    C = np.zeros((n, n))
    for k in range(1, n + 1):
        v = np.zeros(N)
        v[c == k] = 1.0
        v[libre] = lu.solve(-(Kfx @ v[fijo]))
        q = K @ v
        for m in range(1, n + 1):
            C[m - 1, k - 1] = q[c == m].sum() * E0
    return C


def z_simple(sec, w, g=None):
    C = capacidades(sec, w, 0.0, g, 1, True)[0, 0]
    Ca = capacidades(sec, w, 0.0, g, 1, False)[0, 0]
    ef = C / Ca
    return dict(Z0=1 / (C0 * math.sqrt(C * Ca)), er_eff=ef, tpd=math.sqrt(ef) / C0 * 1e9)


def z_par(sec, w, s, g=None):
    C = capacidades(sec, w, s, g, 2, True)
    Ca = capacidades(sec, w, s, g, 2, False)
    Co, Coa = C[0, 0] - C[0, 1], Ca[0, 0] - Ca[0, 1]
    Ce, Cea = C[0, 0] + C[0, 1], Ca[0, 0] + Ca[0, 1]
    zo, ze = 1 / (C0 * math.sqrt(Co * Coa)), 1 / (C0 * math.sqrt(Ce * Cea))
    return dict(Zdiff=2 * zo, Zcm=ze / 2, Zodd=zo, Zeven=ze, er_eff=Co / Coa,
                tpd=math.sqrt(Co / Coa) / C0 * 1e9)


def ancho_para(objetivo, f, wmin=0.05, wmax=3.0):
    """Ancho que da `objetivo` ohm (Z decrece con w). None si no se alcanza en el rango."""
    try:
        return brentq(lambda w: f(w) - objetivo, wmin, wmax, xtol=0.002)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Analisis del ruteo
# ---------------------------------------------------------------------------

def pares_diferenciales(nets):
    """Mismo criterio que KiCad: sufijos +/- o P/N con el mismo nombre base."""
    pares = []
    for n in sorted(nets):
        for pos, neg in (("+", "-"), ("P", "N")):
            if n.endswith(pos) and n[:-1] + neg in nets:
                pares.append((n, n[:-1] + neg))
    return pares


def cobertura(placa, capa, corredor):
    """(net, fraccion) de la zona que mejor cubre el corredor en `capa`."""
    mejor = (None, 0.0)
    for (net, c), geo in placa.zonas.items():
        if c == capa:
            f = corredor.intersection(geo).area / corredor.area
            if f > mejor[1]:
                mejor = (net, f)
    return mejor


def buscar_planos(placa, capa, corredor, minimo=0.5):
    """Primer cobre hacia abajo y hacia arriba con zona que cubra >= `minimo` del corredor."""
    cobres = [c.nombre for c in placa.stackup if c.tipo == "copper"]
    i = cobres.index(capa)
    res = {}
    for lado, rango in (("abajo", cobres[i + 1:]), ("arriba", cobres[:i][::-1])):
        res[lado] = None
        for c in rango:
            net, f = cobertura(placa, c, corredor)
            if f >= minimo:
                res[lado] = (c, net, f)
                break
    return res


def _muestras(linea, paso=0.05):
    return [linea.interpolate(d) for d in np.arange(0, linea.length + 1e-9, paso)]


def analizar_par(placa, p, n, clases, patrones, objetivo):
    nc = netclass_de(p, clases, patrones)
    print(f"\n== Par {p} / {n}   (net class {nc['name']}: "
          f"w {nc.get('diff_pair_width', '?')} s {nc.get('diff_pair_gap', '?')})")
    largo = {}
    for net in (p, n):
        segs = placa.segmentos.get(net, [])
        union = unary_union([ls for _, ls, _ in segs]) if segs else LineString()
        suma = sum(ls.length for _, ls, _ in segs)
        largo[net] = union.length
        nvias = len(placa.vias.get(net, []))
        dup = f"  ** {suma - union.length:.2f} mm de pista solapada/duplicada" \
            if suma - union.length > 0.01 else ""
        print(f"   {net}: {union.length:.2f} mm, {nvias} vias{dup}")
    capas = sorted({c for net in (p, n) for c, _, _ in placa.segmentos.get(net, [])})
    for capa in capas:
        sp_ = [(ls, w) for c, ls, w in placa.segmentos.get(p, []) if c == capa]
        sn_ = [(ls, w) for c, ls, w in placa.segmentos.get(n, []) if c == capa]
        if not sp_ or not sn_:
            continue
        anchos = Counter()
        for ls, w in sp_ + sn_:
            anchos[w] += ls.length
        w = anchos.most_common(1)[0][0]
        rp, rn = unary_union([ls for ls, _ in sp_]), unary_union([ls for ls, _ in sn_])
        gaps = np.array([pt.distance(rn) - w for pt in _muestras(rp)])
        acop = gaps[gaps <= max(3 * w, 0.5)]
        if not len(acop):
            continue
        s = float(np.round(np.median(acop), 3))
        frac = len(acop) / len(gaps)
        ruta = unary_union([rp, rn])
        corredor = ruta.buffer(w / 2 + 3 * w)
        planos = buscar_planos(placa, capa, corredor)
        print(f"   [{capa}] medido: w {w:.3f} mm, s {s:.3f} mm "
              f"({frac:.0%} de la longitud acoplada)")
        for lado in ("abajo", "arriba"):
            pl = planos[lado]
            if pl:
                print(f"      referencia {lado}: {pl[0]} ({pl[1]}) cubre {pl[2]:.1%} del corredor")
        if not planos["abajo"] and not planos["arriba"]:
            print("      ** sin plano de referencia: no se puede calcular")
            continue
        sec = seccion_para(placa.stackup, capa,
                           planos["abajo"][0] if planos["abajo"] else None,
                           planos["arriba"][0] if planos["arriba"] else None)
        # GND en la misma capa (coplanar): mediana de la distancia del borde de pista a la zona
        mismas = [g for (net, c), g in placa.zonas.items() if c == capa and net not in (p, n)]
        g = None
        if mismas:
            cop = unary_union(mismas)
            d = np.median([pt.distance(cop) - w / 2 for pt in _muestras(ruta, 0.2)])
            g = float(np.round(d, 3)) if d < 5 * sec.yb else None
        print(f"      corte: {sec.descripcion}; GND coplanar: "
              + (f"a {g:.3f} mm" if g else "no (o lejos)"))
        r = z_par(sec, w, s, g)
        print(f"      Zdiff {r['Zdiff']:.1f} ohm   Zcm {r['Zcm']:.1f} ohm   "
              f"Zodd {r['Zodd']:.1f}   Zeven {r['Zeven']:.1f}   "
              f"er_eff {r['er_eff']:.2f}   tpd {r['tpd']:.2f} ps/mm")
        skew = abs(largo[p] - largo[n])
        print(f"      desfase de longitud {skew:.2f} mm = {skew * r['tpd']:.1f} ps")
        # huecos del plano bajo el corredor
        ref = planos["abajo"] or planos["arriba"]
        geo = placa.zonas[(ref[1], ref[0])]
        huecos = corredor.difference(geo)
        for h in getattr(huecos, "geoms", [huecos]):
            if h.area > 0.01:
                c = h.centroid
                via = min(((math.dist((c.x, c.y), (vx, vy)), net, vx, vy)
                           for net, vs in placa.vias.items() for vx, vy, _ in vs),
                          default=None)
                causa = f" (via {via[1]} en {via[2]:.2f},{via[3]:.2f})" \
                    if via and via[0] < 1.5 else ""
                print(f"      ** hueco en {ref[0]} cerca de ({c.x:.2f}, {c.y:.2f}), "
                      f"{h.area:.2f} mm2{causa}")
        if objetivo:
            wo = ancho_para(objetivo, lambda x: z_par(sec, x, s, g)["Zdiff"])
            print(f"      para {objetivo:g} ohm con s {s:.3f}: w = "
                  + (f"{wo:.3f} mm" if wo else "fuera de rango"))


def cmd_analizar(args):
    placa = leer_placa(args.pcb)
    clases, patrones = leer_netclasses(args.pcb)
    pares = pares_diferenciales(set(placa.segmentos))
    if not pares:
        print("No hay pares diferenciales ruteados (nets con sufijo +/- o P/N).")
    for p, n in pares:
        analizar_par(placa, p, n, clases, patrones, args.objetivo)


# ---------------------------------------------------------------------------
# Tabla de referencia del apilado y calculo manual
# ---------------------------------------------------------------------------

def secciones_por_capa(stackup, solo=None):
    """Para cada cobre, el corte suponiendo planos en los cobres adyacentes.

    Externa: microstrip sobre la interna vecina. Interna: stripline entre sus dos vecinas.
    """
    cobres = [c.nombre for c in stackup if c.tipo == "copper"]
    res = []
    for i, c in enumerate(cobres):
        if solo and c not in solo:
            continue
        abajo = cobres[i + 1] if i + 1 < len(cobres) else None
        arriba = cobres[i - 1] if i > 0 else None
        res.append((c, seccion_para(stackup, c, abajo, arriba)))
    return res


def cmd_tabla(args):
    stackup = leer_placa(args.pcb).stackup
    print("Apilado:")
    for c in stackup:
        extra = f"  er {c.er:g}  {c.material}" if c.tipo != "copper" else ""
        print(f"   {c.nombre:14s} {c.tipo:10s} {c.espesor:.4f} mm{extra}")
    vistas = {}
    filas = []
    for capa, sec in secciones_por_capa(stackup, args.capas):
        clave = (sec.bandas, sec.yb, sec.t, sec.er_relleno, sec.mascara, sec.ytop)
        if clave in vistas:
            filas.append((capa, f"igual que {vistas[clave]}", "", "", ""))
            continue
        vistas[clave] = capa
        for z in args.se:
            w = ancho_para(z, lambda x: z_simple(sec, x)["Z0"])
            filas.append((capa, f"{z:g} ohm simple", "-", f"{w:.3f}" if w else "-",
                          f"{z_simple(sec, w)['tpd']:.2f}" if w else "-"))
        for z in args.diff:
            for s in args.gaps:
                w = ancho_para(z, lambda x: z_par(sec, x, s)["Zdiff"])
                filas.append((capa, f"{z:g} ohm diferencial", f"{s:.3f}",
                              f"{w:.3f}" if w else "-",
                              f"{z_par(sec, w, s)['tpd']:.2f}" if w else "-"))
        print(f"\n{capa}: {sec.descripcion}")
    print("\nSin GND coplanar (a >= 2h de la pista su efecto es < 1 ohm). Con mascara en capas"
          " externas.\n")
    print("| Capa | Objetivo | s (mm) | w (mm) | tpd (ps/mm) |")
    print("|---|---|---|---|---|")
    for f in filas:
        print("| " + " | ".join(f) + " |")


def cmd_calc(args):
    placa = leer_placa(args.pcb)
    secs = dict(secciones_por_capa(placa.stackup))
    if args.capa not in secs:
        sys.exit(f"Capa {args.capa} no esta en el stackup: {', '.join(secs)}")
    sec = secs[args.capa]
    if args.sin_mascara:
        sec = Seccion(sec.bandas, sec.yb, sec.t, sec.er_relleno, (), sec.ytop,
                      sec.plano_arriba, sec.descripcion + ", sin mascara")
    print(sec.descripcion)
    if args.s is None:
        r = z_simple(sec, args.w, args.g)
        print(f"w {args.w} mm -> Z0 {r['Z0']:.1f} ohm, er_eff {r['er_eff']:.2f}, "
              f"tpd {r['tpd']:.2f} ps/mm")
    else:
        r = z_par(sec, args.w, args.s, args.g)
        print(f"w {args.w} s {args.s} mm -> Zdiff {r['Zdiff']:.1f} ohm, Zcm {r['Zcm']:.1f} ohm, "
              f"Zodd {r['Zodd']:.1f}, Zeven {r['Zeven']:.1f}, er_eff {r['er_eff']:.2f}, "
              f"tpd {r['tpd']:.2f} ps/mm")


def hammerstad_jensen(w, h, t, er):
    dw = t / math.pi * (1 + math.log(4 * math.e / (t / h / math.tanh(math.sqrt(6.517 * w / h)) ** 2)))
    u = (w + dw * (1 + 1 / math.cosh(math.sqrt(er - 1))) / 2) / h
    f = 6 + (2 * math.pi - 6) * math.exp(-(30.666 / u) ** 0.7528)
    z_aire = 60 * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 \
        + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    ef = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    return z_aire / math.sqrt(ef)


def cmd_validar(_args):
    """Microstrip aislada, sin mascara: solver frente a Hammerstad-Jensen (error ~1 %)."""
    h, t, er = 0.2104, 0.035, 4.4
    sec = Seccion(((0.0, h, er),), h, t, 1.0, (), h + t + 2.5, False, "validacion")
    peor = 0.0
    for w in (0.15, 0.25, 0.35, 0.5, 0.8):
        zs, zh = z_simple(sec, w)["Z0"], hammerstad_jensen(w, h, t, er)
        peor = max(peor, abs(zs - zh) / zh)
        print(f"w {w:.2f} mm: solver {zs:6.2f} ohm   Hammerstad-Jensen {zh:6.2f} ohm   "
              f"({(zs - zh) / zh:+.1%})")
    print("OK" if peor < 0.02 else "** discrepancia > 2 %")
    return 0 if peor < 0.02 else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analizar", help="impedancia de los pares diferenciales ruteados")
    a.add_argument("pcb")
    a.add_argument("--objetivo", type=float, help="Zdiff objetivo; propone el ancho")
    t = sub.add_parser("tabla", help="anchos para 50 ohm / 90 / 100 ohm diferencial")
    t.add_argument("pcb")
    t.add_argument("--capas", nargs="*", help="limitar a estas capas (por defecto todas)")
    t.add_argument("--se", type=float, nargs="*", default=[50.0])
    t.add_argument("--diff", type=float, nargs="*", default=[90.0, 100.0])
    t.add_argument("--gaps", type=float, nargs="*", default=[0.15, 0.2, 0.25])
    c = sub.add_parser("calc", help="una geometria concreta")
    c.add_argument("pcb")
    c.add_argument("--capa", required=True)
    c.add_argument("--w", type=float, required=True, help="ancho de pista (mm)")
    c.add_argument("--s", type=float, help="separacion del par (mm); sin ella, pista simple")
    c.add_argument("--g", type=float, help="distancia a GND coplanar (mm)")
    c.add_argument("--sin-mascara", action="store_true")
    sub.add_parser("validar", help="compara el solver con Hammerstad-Jensen")
    args = ap.parse_args()
    return {"analizar": cmd_analizar, "tabla": cmd_tabla, "calc": cmd_calc,
            "validar": cmd_validar}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())

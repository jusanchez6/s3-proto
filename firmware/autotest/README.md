# autotest

Autodiagnóstico de la s3-proto: encuentra soldaduras abiertas, cortos entre pines y pines pegados a GND o 3V3, y revisa la flash, la PSRAM, el USB y el botón BOOT. Diseño en el issue #1.

## Uso

```bash
idf.py -p /dev/ttyACM0 flash monitor
```

1. **Paso 1, sin cables.** La placa va sola en la protoboard. Arranca sola y busca cortos.
2. **Paso 2, con el jig.** Pon los 13 cables de [`docs/autotest-jig.png`](../../docs/autotest-jig.png) y pulsa **BOOT**. Mientras espera, el LED parpadea en azul.
3. **Resultado.** El reporte sale por la consola y el LED queda **verde** si todo pasó o **rojo** si hubo fallas. Sin PC, por ejemplo con un cargador, el LED basta. Pulsa **EN** para repetir.

```
PASO 1 · sin cables, buscando cortos
  pines pegados y cortos .................. FALLA
    CORTO    J2-3   GPIO4  <-> J2-4   GPIO5
PASO 2 · con jig, buscando juntas abiertas
  juntas y cables del jig ................. FALLA
    ABIERTO  J2-7   GPIO15 <-> J2-8   GPIO16  (junta abierta en uno de los dos)
```

## Modo sonda

Sirve para probar pad por pad, sin jig y sin pines soldados. Cuando el LED parpadea en azul pidiendo el paso 2, **mantén BOOT 1 s** hasta que se ponga blanco y suéltalo. Desde ahí, la placa escanea todo el tiempo y muestra en vivo qué se une con qué:

```
MODO SONDA · une dos pads con un jumper o unas pinzas
    · nada unido
    J3-1 GPIO1  <->  J3-2 GPIO2   ✓ par del jig  [1/13]
    · nada unido
    J3-1 GPIO1  <->  J3-3 GPIO43   ✗ no es par del jig
    J3-1 GPIO1  a GND
```

LED: **verde** si es un par del jig, **rojo** si la unión no es de ningún par, **amarillo** si un pin toca GND o 3V3 y **azul tenue** si no hay nada unido. Cuenta los pares que ya pasaron y, cuando están los 13, avisa y el LED se queda en **verde**. Se sale con **EN**.

## Cómo funciona

- Lee los 54 GPIO de una vez desde `GPIO_IN_REG`/`GPIO_IN1_REG`. Cada prueba es una comparación de máscaras de 64 bits.
- **Paso 1:** lectura base con pull-up (detecta pines pegados a GND) y con pull-down (detecta pines pegados a 3V3). Después pone cada pin en **bajo**, uno por uno, con el resto en pull-up: cualquier otro pin que baje está en corto con él. Se usa el nivel bajo porque GPIO0 tiene un pull-up externo (R2) que dominaría al pull-down interno.
- **Paso 2:** cada par se prueba 4 veces: en los dos sentidos, en alto con pull-down y en bajo con pull-up. Si además se mueve un pin que no es la pareja, lo reporta como **CRUCE** (cable mal puesto).
- Nunca toca GPIO19/20 (USB) ni GPIO35–37 (PSRAM). Los pines de strapping y GPIO48 solo entran en el paso 1, cuando el chip ya arrancó. El LED se inicia después del paso 1 porque el driver RMT se queda con GPIO48.

## Para comprobar que la prueba sirve

- Quita un cable del jig → debe salir `ABIERTO` en ese par.
- Corre el paso 1 con un cable puesto → debe salir `CORTO ... ¿cable del jig puesto?`.
- Cruza dos cables → debe salir `CRUCE`.

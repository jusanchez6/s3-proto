#!/usr/bin/env bash
# Genera el paquete de fabricación de la s3-proto desde los fuentes de KiCad:
# gerbers + taladros (JLCPCB), BOM, posiciones (CPL), STEP y esquemático en PDF.
#
#   tools/fabricar.sh [version]      ->  out/s3-proto-<version>/ y out/s3-proto-<version>-gerbers.zip
#
# Requiere kicad-cli (KiCad 10) y python3.
set -euo pipefail

cd "$(dirname "$0")/.."
VER="${1:-v1.0}"
PCB=hardware/s3-proto.kicad_pcb
SCH=hardware/s3-proto.kicad_sch
OUT="out/s3-proto-$VER"
GBR="$OUT/gerbers"

rm -rf "$OUT" && mkdir -p "$GBR"

echo "==> Gerbers"
kicad-cli pcb export gerbers -o "$GBR/" \
  --layers F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts \
  --subtract-soldermask "$PCB" >/dev/null

echo "==> Taladros"
kicad-cli pcb export drill -o "$GBR/" --excellon-separate-th \
  --generate-map --map-format gerberx2 "$PCB" >/dev/null

echo "==> BOM (formato JLCPCB)"
kicad-cli sch export bom -o "$OUT/s3-proto-bom.csv" \
  --fields 'Value,Reference,Footprint,LCSC Part,MPN,Manufacturer,${QUANTITY}' \
  --labels 'Comment,Designator,Footprint,LCSC Part #,MPN,Manufacturer,Qty' \
  --group-by 'Value,Footprint,LCSC Part' --exclude-dnp "$SCH" >/dev/null

echo "==> Posiciones (CPL)"
kicad-cli pcb export pos -o "$OUT/s3-proto-cpl.csv" --format csv --units mm \
  --side both --exclude-dnp "$PCB" >/dev/null
# Encabezados que espera JLCPCB
sed -i '1s/.*/Designator,Val,Package,Mid X,Mid Y,Rotation,Layer/' "$OUT/s3-proto-cpl.csv"

echo "==> STEP"
kicad-cli pcb export step -o "$OUT/s3-proto.step" --subst-models --force "$PCB" >/dev/null

echo "==> Esquemático PDF"
kicad-cli sch export pdf -o "$OUT/s3-proto-esquematico.pdf" "$SCH" >/dev/null

(cd "$OUT/gerbers" && python3 -m zipfile -c "../../s3-proto-$VER-gerbers.zip" ./*)
echo "Listo: $OUT  y  out/s3-proto-$VER-gerbers.zip"

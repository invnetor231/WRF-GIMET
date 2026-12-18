#!/usr/bin/env bash
# Run an already configured WRF cycle on the compute machine, then publish products.
# ICON → WPS is an upstream preparation step: met_em.d01.* must already exist.
set -Eeuo pipefail

: "${WRF_RUN_DIR:?Defina WRF_RUN_DIR apontando para WRF/run}"
REPO_DIR="${WRF_GIMET_REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
WRF_RUN_DIR="$(cd "$WRF_RUN_DIR" && pwd)"
REAL_LAUNCHER="${REAL_LAUNCHER:-./real.exe}"
WRF_LAUNCHER="${WRF_LAUNCHER:-./wrf.exe}"
MAX_HOURS="${MAX_HOURS:-48}"
DIAGNOSTIC_STRIDE="${DIAGNOSTIC_STRIDE:-8}"
SOUNDING_STRIDE="${SOUNDING_STRIDE:-3}"

cd "$WRF_RUN_DIR"
[[ -f namelist.input ]] || { echo "ERRO: namelist.input não encontrado em $WRF_RUN_DIR" >&2; exit 2; }
compgen -G 'met_em.d01.*' >/dev/null || { echo "ERRO: met_em.d01.* ausente. Execute WPS com os GRIBs ICON antes do ciclo." >&2; exit 2; }
[[ -x ./real.exe ]] || { echo "ERRO: real.exe não existe/não é executável em $WRF_RUN_DIR" >&2; exit 2; }
[[ -x ./wrf.exe ]] || { echo "ERRO: wrf.exe não existe/não é executável em $WRF_RUN_DIR" >&2; exit 2; }

read -r -a real_cmd <<< "$REAL_LAUNCHER"
read -r -a wrf_cmd <<< "$WRF_LAUNCHER"
echo "[1/3] Executando real.exe…"
"${real_cmd[@]}" 2>&1 | tee real_gimet.log
[[ -f wrfinput_d01 ]] || { echo "ERRO: real.exe terminou sem criar wrfinput_d01." >&2; exit 3; }
echo "[2/3] Executando WRF até o fim configurado no namelist.input…"
"${wrf_cmd[@]}" 2>&1 | tee wrf_gimet.log
compgen -G 'wrfout_d01_*' >/dev/null || { echo "ERRO: wrf.exe terminou sem gerar wrfout_d01_*" >&2; exit 4; }
echo "[3/3] Gerando mapas, manifesto e perfis Skew-T…"
python "$REPO_DIR/scripts/process_wrf.py" \
  --input "$WRF_RUN_DIR" \
  --max-hours "$MAX_HOURS" \
  --diagnostic-stride "$DIAGNOSTIC_STRIDE" \
  --sounding-stride "$SOUNDING_STRIDE" \
  --clean
python "$REPO_DIR/scripts/validate_package.py"
echo "Ciclo processado. Publique manifest.json, maps/latest/ e soundings/latest/ no destino do Render."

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
# Publicação automática no GitHub: o Render detecta o novo commit e faz redeploy.
# Configure GH_TOKEN (PAT com Contents: Read and write) na máquina de cálculo.
if [[ "${PUBLISH_TO_GITHUB:-1}" == "1" ]]; then
  command -v git >/dev/null || { echo "ERRO: git não está instalado; não foi possível publicar." >&2; exit 5; }
  [[ -n "${GH_TOKEN:-}" ]] || { echo "ERRO: defina GH_TOKEN com permissão Contents: Read and write no GitHub." >&2; exit 5; }
  cd "$REPO_DIR"
  git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "ERRO: $REPO_DIR não é um clone Git." >&2; exit 5; }
  BRANCH="${GITHUB_BRANCH:-main}"
  git config user.name "WRF GIMET Bot"
  git config user.email "wrf-gimet-bot@users.noreply.github.com"
  # Adiciona explicitamente os produtos ignorados pelo .gitignore.
  git add manifest.json
  git add -f maps/latest/*.png soundings/latest/*.npz
  if git diff --cached --quiet; then
    echo "Nenhuma alteração nos produtos; nada para publicar."
  else
    git commit -m "Publish WRF GIMET forecast $(date -u +%Y%m%dT%H%MZ)"
    # Token somente no header HTTP da operação; não altera a URL remota salva.
    BASIC_TOKEN="$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')"
    git -c http.extraheader="AUTHORIZATION: basic $BASIC_TOKEN" push origin "HEAD:$BRANCH"
    unset BASIC_TOKEN
    echo "Rodada publicada em $BRANCH. O Render fará redeploy ao detectar o commit."
  fi
else
  echo "Ciclo processado, mas publicação GitHub desativada (PUBLISH_TO_GITHUB=0)."
fi

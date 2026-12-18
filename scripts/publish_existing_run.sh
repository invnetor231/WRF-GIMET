#!/usr/bin/env bash
# Publica mapas/manifesto/perfis de uma rodada já processada no GitHub.
set -Eeuo pipefail
REPO_DIR="${WRF_GIMET_REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
: "${GH_TOKEN:?Defina GH_TOKEN com permissão Contents: Read and write no GitHub}"
BRANCH="${GITHUB_BRANCH:-main}"
cd "$REPO_DIR"
[[ -s manifest.json ]] || { echo 'manifest.json ausente ou vazio' >&2; exit 2; }
compgen -G 'maps/latest/*.png' >/dev/null || { echo 'Nenhum mapa PNG encontrado em maps/latest' >&2; exit 2; }
git config user.name 'WRF GIMET Bot'
git config user.email 'wrf-gimet-bot@users.noreply.github.com'
git add manifest.json
git add -f maps/latest/*.png
if compgen -G 'soundings/latest/*.npz' >/dev/null; then git add -f soundings/latest/*.npz; fi
if git diff --cached --quiet; then echo 'Nada novo para publicar.'; exit 0; fi
git commit -m "Publish WRF GIMET forecast $(date -u +%Y%m%dT%H%MZ)"
BASIC_TOKEN="$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')"
git -c http.extraheader="AUTHORIZATION: basic $BASIC_TOKEN" push origin "HEAD:$BRANCH"
unset BASIC_TOKEN
echo "Publicado em $BRANCH. Aguarde o redeploy do Render."

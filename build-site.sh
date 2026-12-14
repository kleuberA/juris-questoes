#!/usr/bin/env bash
# Monta o site estático em _site/ (usado pelo Cloudflare Pages).
set -euo pipefail
rm -rf _site && mkdir _site
cp visualizador-oab.html _site/index.html
cp oab_dados/todas_questoes.json _site/

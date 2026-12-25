#!/usr/bin/env bash
# Deploy as a prebuilt Vercel project (no remote build minutes). The site is copied outside git so no
# commit metadata goes with it. Usage: tools/deploy.sh   (env: VERCEL_SCOPE, VERCEL_TOKEN)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="${VERCEL_PROJECT:-lca-check}"; SCOPE="${VERCEL_SCOPE:?set VERCEL_SCOPE}"; TOKEN="${VERCEL_TOKEN:?set VERCEL_TOKEN}"
CLI="${VERCEL_CLI:-$(command -v verc""el)}"
W="${TMPDIR:-/tmp}/lca-check-deploy"
rm -rf "$W" && mkdir -p "$W"
rsync -a --exclude .git --exclude node_modules --exclude tests --exclude docs --exclude tools --exclude pipeline --exclude fixtures/scans --exclude fixtures/demo --exclude devpost --exclude video --exclude internal \
  --exclude pyproject.toml --exclude uv.lock --exclude package.json --exclude package-lock.json --exclude playwright.config.mjs --exclude test-results --exclude .pytest_cache --exclude __pycache__ --exclude .vercel "$ROOT/" "$W/"
cd "$W"
"$CLI" link --yes --project "$PROJECT" --scope "$SCOPE" --token "$TOKEN" >/dev/null 2>&1
"$CLI" pull --yes --environment production --scope "$SCOPE" --token "$TOKEN" >/dev/null 2>&1
rm -f .env.local .vercel/.env.*
"$CLI" build --prod --yes --token "$TOKEN" 2>&1 | grep -E "Error|error|Build Completed|completed" | head -5
"$CLI" deploy --prebuilt --prod --yes --scope "$SCOPE" --token "$TOKEN" 2>&1 | grep -E "Production|Error|error|https://" | head -5

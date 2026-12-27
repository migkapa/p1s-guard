#!/bin/bash
# Starts the guard and its web page together. Ctrl+C stops both.
cd "$(dirname "$0")" || exit 1
mkdir -p state
# Build the page if it was never built or its code changed since.
if [ ! -f web/.next/BUILD_ID ] || [ -n "$(find web/app web/lib web/proxy.ts web/next.config.ts web/package.json -newer web/.next/BUILD_ID | head -1)" ]; then
  echo "Building the web page..."
  (cd web && { [ -d node_modules ] || npm install --no-fund --no-audit; } && npm run build) > state/web.log 2>&1 ||
    echo "The web page could not be built (see state/web.log). The guard starts anyway."
fi
(cd web && exec node node_modules/next/dist/bin/next start -H 0.0.0.0 -p 3100) >> state/web.log 2>&1 &
web=$!
trap 'kill $web 2>/dev/null' EXIT
echo "Web page: http://$(scutil --get LocalHostName).local:3100 or http://$(ipconfig getifaddr en0 || echo localhost):3100"
caffeinate -i uv run python guard.py run

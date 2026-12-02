#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v python >/dev/null 2>&1; then
  echo "Python 3 נדרש להפעלה." >&2
  exit 1
fi
python - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("נדרשת Python 3.11 ומעלה")
PY
python -m pip install -e .
export GEMINI_WEB_HOST="${GEMINI_WEB_HOST:-0.0.0.0}"
export GEMINI_WEB_PORT="${GEMINI_WEB_PORT:-8001}"
export PORT="${PORT:-$GEMINI_WEB_PORT}"
if [ -z "${GEMINI_WEB_ACCESS_KEY:-}" ]; then
  export GEMINI_WEB_ACCESS_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
fi
echo
echo "Gemini Web עולה על http://0.0.0.0:$PORT"
echo "פתח ב-Azure Cloud Shell את Ports ובחר Open port 8001."
echo "Access key (הדבק בממשק; אל תשתף):"
echo "$GEMINI_WEB_ACCESS_KEY"
echo
exec python -m gemini_cli.web

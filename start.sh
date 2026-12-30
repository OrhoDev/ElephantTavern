#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for py in python3 python python3.13 python3.12 python3.11 python3.10; do
  if "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    exec "$py" scripts/start.py "$@"
  fi
done
echo "ElephantTavern needs Python 3.10 or newer: https://www.python.org/downloads/" >&2
exit 1

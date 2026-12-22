#!/bin/sh
# Usage: ./run.sh [install|check|web|agent|watch]
cd "$(dirname "$0")" || exit 1
PY=.venv/bin/python
[ -n "$JOB_HUNTER_DOCKER" ] || [ ! -x "$PY" ] && PY=python3
case "${1:-web}" in
  install)  python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt && .venv/bin/python -m jobhunter.onboarding
            echo "Now run ./run.sh web and open http://127.0.0.1:8765" ;;
  check)    exec "$PY" -m jobhunter.onboarding ;;
  watch)    exec "$PY" -m jobhunter.watcher ;;
  web)      exec "$PY" -m jobhunter.web ;;
  agent)    exec "$PY" -m jobhunter.agent ${2:+"$2"} ;;
  *)        echo "Usage: ./run.sh [install|check|web|agent [status|loop]|watch]"; exit 1 ;;
esac

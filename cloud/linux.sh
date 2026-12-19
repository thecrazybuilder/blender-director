#!/usr/bin/env bash
# Run a trusted program using Blender in a private, temporary virtual display.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
export BLENDER_BIN="${BLENDER_BIN:-$root/.runtime/blender-5.2.2-linux-x64/blender}"
[[ -x "$BLENDER_BIN" ]] || { echo "First run bash cloud/setup-linux.sh --system-packages" >&2; exit 2; }
export LIBGL_ALWAYS_SOFTWARE="${LIBGL_ALWAYS_SOFTWARE:-1}"
export PYTHONUNBUFFERED=1
if [[ "$#" == 0 ]]; then echo "Pass a program and arguments." >&2; exit 2; fi
if [[ -z "${DISPLAY:-}" ]]; then
  exec xvfb-run -a -s "-screen 0 1280x720x24 -nolisten tcp" "$@"
fi
exec "$@"

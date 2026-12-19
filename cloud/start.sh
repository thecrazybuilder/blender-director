#!/usr/bin/env bash
# Start or resume a film in an already connected Linux cloud environment.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
if [[ $# == 0 ]]; then echo "Usage: bash cloud/start.sh <project> [--final]" >&2; exit 2; fi
if [[ -z "${BLENDER_BIN:-}" && ! -x "$here/../.runtime/blender-5.2.2-linux-x64/blender" ]]; then
  bash "$here/setup-linux.sh"
fi
exec bash "$here/linux.sh" python3 "$here/../blender-director/scripts/job.py" "$@"

#!/usr/bin/env bash
# Install in a Linux cloud workspace. No credentials or foreground Blender required.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(uname -s)-$(uname -m) != Linux-x86_64 ]]; then
  echo "This installer requires Linux x86_64. Use your existing Blender on macOS." >&2
  exit 2
fi
if [[ "$#" -gt 1 || ( "$#" -eq 1 && "${1:-}" != --system-packages ) ]]; then
  echo "Usage: bash cloud/setup-linux.sh [--system-packages]" >&2
  exit 2
fi
if [[ "$#" -eq 1 ]]; then
  root=()
  if (( EUID )); then root=(sudo -n); fi
  "${root[@]}" apt-get -o Acquire::Retries=3 update -qq
  "${root[@]}" env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -qy --no-install-recommends \
    curl ca-certificates xz-utils python3 ffmpeg libegl1 libegl-mesa0 libgl1 libgl1-mesa-dri \
    libx11-6 libxext6 libxfixes3 libxrender1 libxi6 libxkbcommon0 libsm6 libxxf86vm1 \
    libxinerama1 libxcursor1 libxrandr2 libglib2.0-0 libfontconfig1 libdbus-1-3 libgomp1 xvfb xauth
fi
for program in python3 curl xz sha256sum ffmpeg ffprobe xvfb-run xauth; do
  command -v "$program" >/dev/null || { echo "Missing $program. On Ubuntu use --system-packages." >&2; exit 1; }
done
python3 -c 'import sys; sys.exit("Python 3.11+ required") if sys.version_info < (3,11) else None'
version=blender-5.2.2-linux-x64
sha=84098912789dc450e95697c4184fb8a90acbe5111c2ba4aede3fecb57806a168
mkdir -p .runtime
if [[ ! -x .runtime/$version/blender ]]; then
  tmp=$(mktemp -d .runtime/install.XXXXXXXX)
  trap 'rm -rf -- "$tmp"' EXIT
  curl --fail --show-error --location --retry 3 --max-time 360 --proto '=https' --proto-redir '=https' \
    "https://download.blender.org/release/Blender5.2/$version.tar.xz" -o "$tmp/blender.tar.xz"
  printf '%s  %s\n' "$sha" "$tmp/blender.tar.xz" | sha256sum --check -
  tar -xJf "$tmp/blender.tar.xz" -C "$tmp" --no-same-owner
  mv -T "$tmp/$version" ".runtime/$version"
fi
.runtime/$version/blender --version | head -n 1
ffmpeg -hide_banner -encoders 2>/dev/null | grep ' libx264 '

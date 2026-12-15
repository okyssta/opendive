#!/usr/bin/env sh
# OpenDive installer (Linux / macOS)
#
#   ./scripts/install.sh              # core + real desktop (pyautogui)
#   ./scripts/install.sh --voice      # also install local speech-to-text
#   ./scripts/install.sh --no-desktop # no pyautogui (headless / server)
#
# Creates a private venv in ~/.local/share/opendive/venv, installs
# OpenDive, links `opendive` into ~/.local/bin, and registers the
# desktop launcher (Linux) or ~/Applications/OpenDive.app (macOS).
set -eu

HERE="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
VENV="${OPENDIVE_HOME:-$HOME/.local/share/opendive}/venv"
BIN="$HOME/.local/bin"
EXTRAS="real-desktop"

for arg in "$@"; do
  case "$arg" in
    --voice) EXTRAS="$EXTRAS,voice" ;;
    --no-desktop) EXTRAS="${EXTRAS#,real-desktop}" ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then echo "python3 not found — install Python 3.10+ first." >&2; exit 1; fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || {
  echo "OpenDive needs Python 3.10 or newer (found $($PY --version 2>&1))." >&2; exit 1; }

echo "→ creating venv at $VENV"
mkdir -p "$(dirname "$VENV")" "$BIN"
"$PY" -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
echo "→ installing opendive[$EXTRAS] from $HERE"
"$VENV/bin/python" -m pip install --quiet --upgrade "$HERE[$EXTRAS]"

ln -sf "$VENV/bin/opendive" "$BIN/opendive"
echo "→ registering desktop app"
"$VENV/bin/opendive" install

case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "note: $BIN is not on your PATH — add it: export PATH=\"$BIN:\$PATH\"" ;;
esac

echo
echo "✓ OpenDive installed."
echo "  run:     opendive app        (or pick OpenDive in your launcher)"
echo "  dock:    opendive dock       (floating session bar)"
echo "  voice:   opendive voice status"

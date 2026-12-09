#!/usr/bin/env bash
# Safe project installer for Antness harness sources.
# Usage: ./install.sh <target-dir> [--track mcu|linux|both] [--mode copy|link] [--user] [--dry-run] [--uninstall]
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/scripts/install_environment.py" "$@"

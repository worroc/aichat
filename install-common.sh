# shellcheck shell=bash
# Shared by install-server.sh and install-client.sh. Not run on its own.
set -euo pipefail

REPO="$(CDPATH='' cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }

need_uv() {
  command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }
}

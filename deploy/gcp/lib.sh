# shellcheck shell=bash
# Shared by install.sh, uninstall.sh and deploy.sh. Not run on its own.
set -euo pipefail

HERE="$(CDPATH= cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${AICHAT_GCP_CONFIG:-$HERE/config.env}"
[ -f "$CONFIG" ] || { echo "missing $CONFIG: copy config.example.env and fill it in" >&2; exit 1; }
# shellcheck disable=SC1090
source "$CONFIG"

TAG="$NAME-hub"               # network tag: the firewall rules apply only to this VM
VM="$NAME-hub"
LB_RANGES="130.211.0.0/22,35.191.0.0/16"   # Google load balancers and health checks
IAP_SSH_RANGE="35.235.240.0/20"            # IAP TCP forwarding

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
gc() { gcloud --project "$PROJECT" --quiet "$@"; }

# exists <gcloud describe args...>: true when the resource is there.
exists() { gc "$@" >/dev/null 2>&1; }

# An expired login would make every `exists` false: install would try to create
# everything, uninstall would skip everything. Stop early instead.
need_gcloud() {
  gcloud --project "$PROJECT" projects describe "$PROJECT" >/dev/null 2>&1 ||
    { echo "gcloud cannot read project $PROJECT: run 'gcloud auth login'" >&2; exit 1; }
}

ssh_flags() {
  case "$SSH_MODE" in
    internal) echo "--internal-ip" ;;
    iap) echo "--tunnel-through-iap" ;;
    *) echo "SSH_MODE must be internal or iap" >&2; exit 1 ;;
  esac
}

#!/usr/bin/env bash
# Build the hub here and put it on the VM. Nothing is built on the VM, and the
# VM needs no internet: the bundle carries every Python package.
#
#   ./deploy.sh
#   ./deploy.sh --build-only DIR   # only build DIR/aichat-bundle.tgz; ship nothing
#
# Bundle: lib/  aichat-server + aichat-protocol + their dependencies, for the
#               VM's python3 (3.12, x86_64, glibc 2.39 = Ubuntu 24.04)
#         ui/   the built operator UI (ui/dist), served by the hub at /
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

REPO="$(CDPATH= cd -- "$HERE/../.." && pwd)"
PY_VERSION=3.12
PY_PLATFORM=x86_64-manylinux_2_39

# client_install: how a new client host reaches the hub. The UI puts it in the
# invitation text ("include install instructions"). No secrets: the IAP client id
# and the service account name are not secret.
client_install() {
  python3 - "https://$DOMAIN" "${IAP_CLIENT_ID:-}" "$NAME-client@$PROJECT.iam.gserviceaccount.com" <<'PY'
import json, sys
url, audience, account = sys.argv[1:]
data = {"url": url}
if audience:
    data |= {"iap_audience": audience, "iap_service_account": account}
print(json.dumps(data))
PY
}

build() {
  local out="$1"
  say "building wheels"
  uv build --quiet --wheel --package aichat-protocol -o "$out/dist" --directory "$REPO"
  uv build --quiet --wheel --package aichat-server -o "$out/dist" --directory "$REPO"
  say "installing them for python $PY_VERSION ($PY_PLATFORM), versions from uv.lock"
  uv export --quiet --frozen --no-dev --no-emit-workspace --no-hashes --package aichat-server \
    --directory "$REPO" -o "$out/constraints.txt"
  uv pip install --quiet --target "$out/bundle/lib" --constraint "$out/constraints.txt" \
    --python-version "$PY_VERSION" --python-platform "$PY_PLATFORM" "$out"/dist/*.whl
  say "building the UI"
  [ -d "$REPO/ui/node_modules" ] || (cd "$REPO/ui" && npm install --silent)
  (cd "$REPO/ui" && npm run build --silent)
  cp -r "$REPO/ui/dist" "$out/bundle/ui"
  client_install > "$out/bundle/ui/client-install.json"
  git -C "$REPO" describe --always --dirty > "$out/bundle/VERSION"
  tar -czf "$out/aichat-bundle.tgz" -C "$out/bundle" .
}

# Runs on the VM as root: unpack a new release, switch to it, restart, check.
REMOTE='
set -eu
python3 -c "import sys; assert sys.version_info[:2] == (3, 12), sys.version" ||
  { echo "the VM needs python 3.12; the bundle is built for it" >&2; exit 1; }
rel=/opt/aichat/releases/$(date +%Y%m%d-%H%M%S)
mkdir -p "$rel" && tar -xzf /tmp/aichat-bundle.tgz -C "$rel" --no-same-owner && rm /tmp/aichat-bundle.tgz
chmod -R a+rX,go-w "$rel"
ln -sfn "$rel" /opt/aichat/current
systemctl restart aichat-hub.service
ls -1d /opt/aichat/releases/* | head -n -3 | xargs -r rm -rf
for i in $(seq 30); do
  curl -sf "http://127.0.0.1:$1/health" >/dev/null && { echo "hub up: $(cat "$rel/VERSION")"; exit 0; }
  sleep 1
done
echo "hub did not answer on /health; see: journalctl -u aichat-hub" >&2
exit 1
'

ship() {
  local tgz="$1" flags
  need_gcloud
  flags=$(ssh_flags)
  say "copying to $VM"
  # shellcheck disable=SC2086
  gcloud --project "$PROJECT" compute scp $flags --zone "$ZONE" "$tgz" "$VM:/tmp/aichat-bundle.tgz"
  say "switching release and restarting"
  # shellcheck disable=SC2086
  gcloud --project "$PROJECT" compute ssh $flags --zone "$ZONE" "$VM" \
    --command "sudo bash -c $(printf '%q' "$REMOTE") _ $HUB_PORT"
}

if [ "${1:-}" = "--build-only" ]; then
  mkdir -p "$2" && build "$(CDPATH= cd -- "$2" && pwd)"
  say "bundle: $2/aichat-bundle.tgz"
  exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
build "$work"
ship "$work/aichat-bundle.tgz"
say "done: https://$DOMAIN"

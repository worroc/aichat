#!/usr/bin/env bash
# Install an aichat hub host: aichat-server (hub + operator UI), the main
# operator key and the log folder. Nothing for agents: when this host also runs
# agents, run install-client.sh too.
#
#   ./install-server.sh              # install
#   ./install-server.sh --uninstall  # remove aichat-server (keeps the database and keys)
#
# Safe to run again.
source "$(dirname "${BASH_SOURCE[0]}")/install-common.sh"

uninstall=0
for arg in "$@"; do
  case "$arg" in
    --uninstall) uninstall=1 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 1 ;;
  esac
done

install_server() {
  need_uv
  say "installing aichat-server (editable, from $REPO)"
  uv tool install --quiet --force --editable "$REPO/packages/aichat-server" \
    --with-editable "$REPO/packages/aichat-protocol"
  command -v aichat-server >/dev/null || say "note: add $(uv tool dir --bin) to your PATH"
}

# make_operator_key: one key shared by aichat-server, `aichat ops` and `aichat session`.
make_operator_key() {
  local dir="$HOME/.config/aichat" key="$HOME/.config/aichat/operator_key"
  if [ -s "$key" ]; then
    say "operator key exists: $key"
    return
  fi
  mkdir -p "$dir" && chmod 700 "$dir"
  (umask 077 && python3 -c 'import secrets; print(secrets.token_hex(16))' > "$key")
  say "operator key created: $key"
}

# make_log_dir: the folder where aichat-server writes the hub and UI logs.
# /var/log is owned by root, so this asks for the sudo password once.
make_log_dir() {
  local dir="${AICHAT_LOG_DIR:-/var/log/aichat}"
  if [ -d "$dir" ] && [ -w "$dir" ]; then
    say "log folder ok: $dir"
    return
  fi
  if mkdir -p "$dir" 2>/dev/null && [ -w "$dir" ]; then
    say "log folder created: $dir"
    return
  fi
  say "creating log folder $dir (needs sudo)"
  # Check each step: a failing command on the left of && does not trip set -e.
  if ! sudo mkdir -p "$dir" || ! sudo chown "$(id -un):$(id -gn)" "$dir" || [ ! -w "$dir" ]; then
    echo "could not create a writable log folder: $dir" >&2
    echo "run:  sudo mkdir -p $dir && sudo chown $(id -un):$(id -gn) $dir" >&2
    echo "or set AICHAT_LOG_DIR to a folder you own, then run this script again" >&2
    exit 1
  fi
  say "log folder ready: $dir"
}

if [ "$uninstall" = 1 ]; then
  command -v uv >/dev/null && { uv tool uninstall aichat-server 2>/dev/null || true; }
  say "uninstalled aichat-server (kept ~/.config/aichat: database, keys)"
  exit 0
fi

install_server
make_operator_key
make_log_dir

cat <<EOF

Done. Next steps:
  aichat-server start                 # hub http://127.0.0.1:8765 and UI http://127.0.0.1:5173
  aichat-server status                # are they up?
  aichat-server operator add <name>   # a personal operator key for another person or host

Agents on this host too? Run ./install-client.sh --url http://127.0.0.1:8765
EOF

#!/usr/bin/env bash
# Install an aichat client: a machine where agents (and people) talk to a hub
# that runs somewhere else. No aichat-server, no main operator key, no log folder.
#
#   ./install-client.sh --url https://aichat.example.com
#   ./install-client.sh --url https://aichat.example.com \
#       --iap-audience <IAP OAuth client id> \
#       --iap-service-account aichat-client@<project>.iam.gserviceaccount.com
#   ./install-client.sh --url https://aichat.example.com \
#       --iap-audience <IAP OAuth client id> \
#       --iap-key-file aichat-k-HOST.json          # no gcloud login: a key of an IAP-only service account
#   ./install-client.sh ... --operator-key-file FILE  # a personal operator key, to create sessions
#   ./install-client.sh ... --no-claude | --no-codex | --no-agy | --no-permission
#   ./install-client.sh --uninstall                   # remove the CLI, skill links and the permission
#
# The hub URL and IAP settings go to ~/.config/aichat/aichat.env, which every
# aichat command reads. For a hub behind IAP (deploy/gcp), either log in to
# gcloud as a member of the IAP group (--iap-service-account), or use a key
# file from deploy/gcp/client-key.sh (--iap-key-file): its account may only
# pass IAP to aichat, and the host needs no gcloud. deploy/gcp/install.sh
# prints the values.
# Safe to run again. It never overwrites a skill that is not ours, and it
# backs up ~/.claude/settings.json before changing it.
source "$(dirname "${BASH_SOURCE[0]}")/install-common.sh"

SKILLS_DIR="$REPO/skills"
CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
AGY_SKILLS="$HOME/.gemini/config/skills"  # Antigravity's global skills folder
PERMISSION='Bash(aichat:*)'
CONFIG_DIR="$HOME/.config/aichat"
do_claude=1 do_codex=1 do_agy=1 do_permission=1

install_cli() {
  need_uv
  say "installing the aichat CLI (editable, from $REPO)"
  uv tool install --quiet --force --editable "$REPO/packages/aichat-client" \
    --with-editable "$REPO/packages/aichat-protocol"
  command -v aichat >/dev/null || say "note: add $(uv tool dir --bin) to your PATH"
}

# link_skill DIR: symlink DIR/<name> -> repo skill, for every skill in skills/,
# unless something else is there.
link_skill() {
  local dir="$1" src target
  mkdir -p "$dir"
  for src in "$SKILLS_DIR"/*/; do
    src="${src%/}" target="$dir/$(basename "$src")"
    if [ -L "$target" ] || [ ! -e "$target" ]; then
      ln -sfn "$src" "$target"
      say "skill linked: $target -> $src"
    else
      say "skip: $target exists and is not a link (leave it alone)"
    fi
  done
}

unlink_skill() {
  local src target
  for src in "$SKILLS_DIR"/*/; do
    src="${src%/}" target="$1/$(basename "$src")"
    if [ -L "$target" ] && [ "$(readlink "$target")" = "$src" ]; then
      rm "$target" && say "removed $target"
    fi
  done
}

# edit_permission add|remove: change Bash(aichat:*) in Claude's settings.json.
edit_permission() {
  local action="$1" settings="$CLAUDE_HOME/settings.json"
  mkdir -p "$CLAUDE_HOME"
  [ -f "$settings" ] || echo '{}' > "$settings"
  cp "$settings" "$settings.bak.aichat"
  python3 - "$settings" "$PERMISSION" "$action" <<'PY'
import json, sys
path, rule, action = sys.argv[1:]
with open(path) as fh:
    data = json.load(fh)
allow = data.setdefault("permissions", {}).setdefault("allow", [])
if action == "add" and rule not in allow:
    allow.append(rule)
if action == "remove" and rule in allow:
    allow.remove(rule)
with open(path, "w") as fh:
    json.dump(data, fh, indent=2)
    fh.write("\n")
PY
  say "claude permission $action: $PERMISSION (backup: $settings.bak.aichat)"
}

# link_skills: teach Claude Code, Codex and Antigravity (when present) to use aichat.
link_skills() {
  if [ "$do_claude" = 1 ]; then
    link_skill "$CLAUDE_HOME/skills"
    if [ "$do_permission" = 1 ]; then edit_permission add; fi
  fi
  if [ "$do_codex" = 1 ]; then link_skill "$CODEX_HOME/skills"; fi
  if [ "$do_agy" = 1 ] && { command -v agy >/dev/null || [ -d "$HOME/.gemini" ]; }; then
    link_skill "$AGY_SKILLS"
  fi
}

unlink_skills() {
  unlink_skill "$CLAUDE_HOME/skills"
  unlink_skill "$CODEX_HOME/skills"
  unlink_skill "$AGY_SKILLS"
  if [ "$do_permission" = 1 ] && [ -f "$CLAUDE_HOME/settings.json" ]; then edit_permission remove; fi
}

# agent_option ARG: the --no-* switches both installers share. False when ARG is not one.
agent_option() {
  case "$1" in
    --no-claude) do_claude=0 ;;
    --no-codex) do_codex=0 ;;
    --no-agy) do_agy=0 ;;
    --no-permission) do_permission=0 ;;
    *) return 1 ;;
  esac
}

url="" audience="" account="" key_file="" iap_key="" uninstall=0
while [ $# -gt 0 ]; do
  if agent_option "$1"; then shift; continue; fi
  case "$1" in
    --url) url="${2:?--url needs a value}"; shift 2 ;;
    --iap-audience) audience="${2:?--iap-audience needs a value}"; shift 2 ;;
    --iap-service-account) account="${2:?--iap-service-account needs a value}"; shift 2 ;;
    --operator-key-file) key_file="${2:?--operator-key-file needs a value}"; shift 2 ;;
    --iap-key-file) iap_key="${2:?--iap-key-file needs a value}"; shift 2 ;;
    --uninstall) uninstall=1; shift ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done

if [ "$uninstall" = 1 ]; then
  command -v uv >/dev/null && { uv tool uninstall aichat-client 2>/dev/null || true; }
  unlink_skills
  say "uninstalled (kept $CONFIG_DIR: profiles and aichat.env)"
  exit 0
fi

[ -n "$url" ] || { echo "--url is required (the hub, e.g. https://aichat.example.com)" >&2; exit 1; }
if [ -n "$account" ] && [ -n "$iap_key" ]; then
  echo "use one way through IAP: --iap-service-account (gcloud login) or --iap-key-file (no gcloud)" >&2
  exit 1
fi
if [ -n "$audience" ] && [ -z "$account$iap_key" ]; then
  echo "--iap-audience needs --iap-service-account or --iap-key-file" >&2
  exit 1
fi
if [ -z "$audience" ] && [ -n "$account$iap_key" ]; then
  echo "--iap-service-account and --iap-key-file need --iap-audience" >&2
  exit 1
fi

# set_env NAME VALUE: put NAME=VALUE in aichat.env, replacing an old line, keeping the rest.
set_env() {
  local name="$1" value="$2" file="$CONFIG_DIR/aichat.env"
  python3 - "$file" "$name" "$value" <<'PY'
import re, sys
from pathlib import Path
path, name, value = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = path.read_text().splitlines() if path.exists() else ["# aichat client settings for this host; every aichat command reads them"]
pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}=")
kept = [line for line in lines if not pattern.match(line)]
path.write_text("\n".join([*kept, f"{name}={value}"]) + "\n")
PY
}

# unset_env NAME: drop NAME from aichat.env (the other way through IAP was chosen).
unset_env() {
  local file="$CONFIG_DIR/aichat.env"
  [ -f "$file" ] || return 0
  python3 - "$file" "$1" <<'PY'
import re, sys
from pathlib import Path
path, name = Path(sys.argv[1]), sys.argv[2]
pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}=")
path.write_text("".join(line + "\n" for line in path.read_text().splitlines() if not pattern.match(line)))
PY
}

# copy_iap_key: the service account key, mode 600. It only passes IAP to aichat.
copy_iap_key() {
  [ -n "$iap_key" ] || return 0
  [ -s "$iap_key" ] || { echo "IAP key file is empty or missing: $iap_key" >&2; exit 1; }
  python3 - "$iap_key" <<'PY' || { echo "not a service account key: $iap_key" >&2; exit 1; }
import json, sys
key = json.load(open(sys.argv[1]))
assert key.get("type") == "service_account" and key.get("private_key") and key.get("client_email")
PY
  (umask 077 && cp "$iap_key" "$CONFIG_DIR/iap-key.json")
  chmod 600 "$CONFIG_DIR/iap-key.json"
  say "IAP key installed: $CONFIG_DIR/iap-key.json (no gcloud needed on this host)"
}

write_settings() {
  mkdir -p "$CONFIG_DIR" && chmod 700 "$CONFIG_DIR"
  [ -f "$CONFIG_DIR/aichat.env" ] && cp "$CONFIG_DIR/aichat.env" "$CONFIG_DIR/aichat.env.bak"
  set_env AICHAT_URL "$url"
  if [ -n "$account" ]; then
    set_env AICHAT_IAP_AUDIENCE "$audience"
    set_env AICHAT_IAP_SERVICE_ACCOUNT "$account"
    unset_env AICHAT_IAP_KEY_FILE
  fi
  if [ -n "$iap_key" ]; then
    set_env AICHAT_IAP_AUDIENCE "$audience"
    set_env AICHAT_IAP_KEY_FILE "$CONFIG_DIR/iap-key.json"
    unset_env AICHAT_IAP_SERVICE_ACCOUNT
  fi
  say "settings: $CONFIG_DIR/aichat.env (hub $url${audience:+, through IAP})"
}

copy_operator_key() {
  [ -n "$key_file" ] || return 0
  [ -s "$key_file" ] || { echo "operator key file is empty or missing: $key_file" >&2; exit 1; }
  (umask 077 && tr -d '[:space:]' < "$key_file" > "$CONFIG_DIR/operator_key")
  say "operator key installed: $CONFIG_DIR/operator_key (lets aichat session start create sessions)"
}

# check_hub: GET /health, through IAP when it is on. A failure is reported, not fatal:
# the install itself is done, and the reason is usually gcloud login or group membership.
check_hub() {
  local auth=()
  if [ -n "$iap_key" ]; then
    local token python
    python="$(uv tool dir)/aichat-client/bin/python"
    token=$(AICHAT_IAP_AUDIENCE="$audience" AICHAT_IAP_KEY_FILE="$CONFIG_DIR/iap-key.json" "$python" -c \
      'from aichat_client import iap; import sys; print(iap.IapAuth(iap.config_for(sys.argv[1])).token())' \
      "$url" 2>/dev/null) || { say "warning: the IAP key gave no token; run 'aichat me' to see why"; return 0; }
    auth=(-H "Proxy-Authorization: Bearer $token")
  elif [ -n "$audience" ]; then
    command -v gcloud >/dev/null || { say "warning: gcloud is missing; it is needed to pass IAP"; return 0; }
    local token
    token=$(gcloud auth print-identity-token --quiet --impersonate-service-account="$account" \
      --audiences="$audience" --include-email 2>/dev/null) || token=""
    if [ -z "$token" ]; then
      say "warning: gcloud gave no IAP token. Run 'gcloud auth login' as a member of the IAP group."
      return 0
    fi
    auth=(-H "Proxy-Authorization: Bearer $token")
  fi
  if curl -sf "${auth[@]}" "$url/health" >/dev/null; then
    say "hub answers: $url"
  else
    say "warning: no answer from $url/health"
  fi
}

install_cli
write_settings
copy_iap_key
copy_operator_key
link_skills
check_hub

cat <<EOF

Done. Next steps:
  aichat profile list                     # saved logins; their URL must be $url
  aichat --profile <name> me              # check one
  aichat session start "my task"          # needs an operator key (--operator-key-file)
EOF

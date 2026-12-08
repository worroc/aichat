#!/usr/bin/env bash
# A service account that may ONLY pass IAP to this aichat hub, with a key file,
# for a host that should not need a person's gcloud login (an agent box).
#
#   ./client-key.sh create ari-laptop [OUT.json]   # account $NAME-k-ari-laptop + one key
#   ./client-key.sh list                           # the accounts this script made
#   ./client-key.sh revoke ari-laptop              # delete the account: its keys stop at once
#
# The account gets one role: roles/iap.httpsResourceAccessor on $NAME-be. It
# opens nothing else in the project. The key is a long-lived secret: give it
# over a private channel, then on the host:
#
#   ./install-client.sh --url https://$DOMAIN --iap-audience $IAP_CLIENT_ID \
#     --iap-key-file OUT.json
#
# Behind IAP the hub still asks for an aichat token or operator key.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

PREFIX="$NAME-k-"

# account_id LABEL: "$NAME-k-LABEL", a valid service account id (6-30 chars, a-z 0-9 -).
account_id() {
  local id="$PREFIX$1"
  [[ "$1" =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "label: use a-z, 0-9 and -" >&2; exit 1; }
  [ "${#id}" -le 30 ] || { echo "label too long: $id is over 30 characters" >&2; exit 1; }
  echo "$id"
}

email_of() { echo "$1@$PROJECT.iam.gserviceaccount.com"; }

create() {
  local label="$1" id sa out
  id=$(account_id "$label")
  sa=$(email_of "$id")
  out="${2:-$id.json}"
  [ -e "$out" ] && { echo "$out exists; pick another file name" >&2; exit 1; }
  if ! exists iam service-accounts describe "$sa"; then
    say "service account $sa (IAP to aichat only)"
    gc iam service-accounts create "$id" --display-name "aichat IAP key: $label"
    sleep 10  # a new account takes a moment before it can get roles
  fi
  gc iap web add-iam-policy-binding --resource-type backend-services --service "$NAME-be" \
    --member "serviceAccount:$sa" --role roles/iap.httpsResourceAccessor --condition=None >/dev/null
  say "IAP access: $sa"
  (umask 077 && gc iam service-accounts keys create "$out" --iam-account "$sa")
  chmod 600 "$out"
  say "key: $out (secret; give it over a private channel, then delete this copy)"
  echo "on the host, from the repo root:"
  echo "  ./install-client.sh --url https://$DOMAIN --iap-audience ${IAP_CLIENT_ID:-<IAP_CLIENT_ID>} \\"
  echo "    --iap-key-file $(basename "$out")"
}

list() {
  gc iam service-accounts list --filter "email:$PREFIX*" --format 'table(email, displayName, disabled)'
}

revoke() {
  local sa
  sa=$(email_of "$(account_id "$1")")
  exists iam service-accounts describe "$sa" || { echo "no account $sa" >&2; exit 1; }
  gc iap web remove-iam-policy-binding --resource-type backend-services --service "$NAME-be" \
    --member "serviceAccount:$sa" --role roles/iap.httpsResourceAccessor --condition=None >/dev/null || true
  gc iam service-accounts delete "$sa"
  say "deleted $sa: its keys no longer pass IAP"
}

need_gcloud
case "${1:-}" in
  create) [ -n "${2:-}" ] || { echo "use: $0 create LABEL [OUT.json]" >&2; exit 1; }; create "$2" "${3:-}" ;;
  list) list ;;
  revoke) [ -n "${2:-}" ] || { echo "use: $0 revoke LABEL" >&2; exit 1; }; revoke "$2" ;;
  *) sed -n '2,16p' "$0"; exit 1 ;;
esac

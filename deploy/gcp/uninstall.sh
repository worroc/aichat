#!/usr/bin/env bash
# Delete everything install.sh made, in reverse order. The VM's disk goes with
# the VM, and the chat database is on it. The daily snapshots stay (14 days).
#
#   ./uninstall.sh --yes
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[ "${1:-}" = "--yes" ] || { echo "this deletes the hub VM and its database; run with --yes" >&2; exit 1; }
need_gcloud

# drop <describe args...> -- <delete args...>: delete when it exists.
drop() {
  local describe=() arg
  while [ "$1" != "--" ]; do describe+=("$1"); shift; done
  shift
  exists "${describe[@]}" || return 0
  say "deleting: ${describe[*]/describe/}"
  gc "$@"
}

ip=$(gc compute addresses describe "$NAME-ip" --global --format 'value(address)' 2>/dev/null || true)
if [ -n "$ip" ]; then
  drop dns record-sets describe "$DOMAIN." --type A --zone "$DNS_ZONE" -- \
    dns record-sets delete "$DOMAIN." --type A --zone "$DNS_ZONE"
fi
drop compute forwarding-rules describe "$NAME-fr" --global -- compute forwarding-rules delete "$NAME-fr" --global
drop compute target-https-proxies describe "$NAME-proxy" --global -- compute target-https-proxies delete "$NAME-proxy" --global
drop compute ssl-certificates describe "$NAME-cert" --global -- compute ssl-certificates delete "$NAME-cert" --global
drop compute addresses describe "$NAME-ip" --global -- compute addresses delete "$NAME-ip" --global
drop compute url-maps describe "$NAME-um" --global -- compute url-maps delete "$NAME-um" --global
drop compute backend-services describe "$NAME-be" --global -- compute backend-services delete "$NAME-be" --global
drop compute health-checks describe "$NAME-hc" --global -- compute health-checks delete "$NAME-hc" --global
drop compute instance-groups unmanaged describe "$NAME-ig" --zone "$ZONE" -- \
  compute instance-groups unmanaged delete "$NAME-ig" --zone "$ZONE"
drop compute instances describe "$VM" --zone "$ZONE" -- compute instances delete "$VM" --zone "$ZONE"
drop compute resource-policies describe "$NAME-daily" --region "$REGION" -- \
  compute resource-policies delete "$NAME-daily" --region "$REGION"
for rule in allow-ssh allow-lb deny-all; do
  drop compute firewall-rules describe "$NAME-$rule" -- compute firewall-rules delete "$NAME-$rule"
done
say "done"

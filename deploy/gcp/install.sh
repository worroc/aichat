#!/usr/bin/env bash
# Create the GCP side of an aichat hub: a VM behind an HTTPS load balancer with IAP.
#
#   cp config.example.env config.env   # fill it in
#   ./install.sh                       # safe to run again: it only adds what is missing
#   ./deploy.sh                        # then put the code on the VM
#
# What it makes (all named "$NAME-..."): firewall rules, the VM, a daily disk
# snapshot schedule, an instance group, a health check, a backend service with
# IAP, a URL map, a global IP, a managed certificate, an HTTPS proxy, a
# forwarding rule and the DNS A record of $DOMAIN.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

enable_apis() {
  say "enabling APIs (compute, iap, dns, iamcredentials)"
  gc services enable compute.googleapis.com iap.googleapis.com dns.googleapis.com iamcredentials.googleapis.com
}

# firewall <name> <action> <rules> <sources> <priority>: one ingress rule on the VM's tag.
firewall() {
  local name="$1" action="$2" rules="$3" sources="$4" priority="$5"
  if exists compute firewall-rules describe "$name"; then
    gc compute firewall-rules update "$name" --rules "$rules" --source-ranges "$sources" --priority "$priority"
    return
  fi
  say "firewall $name: $action $rules from $sources"
  gc compute firewall-rules create "$name" --network "$NETWORK" --direction INGRESS \
    --action "$action" --rules "$rules" --source-ranges "$sources" \
    --target-tags "$TAG" --priority "$priority"
}

# The network may have broad allow rules (priority 1000). The deny at 900 wins over
# them for this VM; the two allows at 800 win over the deny.
firewalls() {
  local ssh_from="$SSH_SOURCE_RANGES"
  [ "$SSH_MODE" = iap ] && ssh_from="$IAP_SSH_RANGE"
  firewall "$NAME-deny-all" DENY all 0.0.0.0/0 900
  firewall "$NAME-allow-lb" ALLOW "tcp:$HUB_PORT" "$LB_RANGES" 800
  firewall "$NAME-allow-ssh" ALLOW tcp:22 "$ssh_from" 800
}

vm() {
  if exists compute instances describe "$VM" --zone "$ZONE"; then
    gc compute instances add-metadata "$VM" --zone "$ZONE" \
      --metadata "hub-port=$HUB_PORT" --metadata-from-file "startup-script=$HERE/vm-setup.sh" >/dev/null
    return
  fi
  say "VM $VM ($MACHINE_TYPE, no external IP)"
  local net=(--network "$NETWORK")
  [ -n "${SUBNET:-}" ] && net=(--subnet "$SUBNET")
  gc compute instances create "$VM" --zone "$ZONE" --machine-type "$MACHINE_TYPE" \
    "${net[@]}" --no-address --tags "$TAG" \
    --image-family "$IMAGE_FAMILY" --image-project "$IMAGE_PROJECT" \
    --boot-disk-size "${DISK_GB}GB" --boot-disk-type pd-standard \
    --no-service-account --no-scopes --shielded-secure-boot \
    --metadata "hub-port=$HUB_PORT" --metadata-from-file "startup-script=$HERE/vm-setup.sh"
}

snapshots() {
  local policy="$NAME-daily"
  if ! exists compute resource-policies describe "$policy" --region "$REGION"; then
    say "daily disk snapshots, kept 14 days"
    gc compute resource-policies create snapshot-schedule "$policy" --region "$REGION" \
      --daily-schedule --start-time 02:00 --max-retention-days 14 --on-source-disk-delete keep-auto-snapshots
  fi
  gc compute disks add-resource-policies "$VM" --zone "$ZONE" --resource-policies "$policy" 2>/dev/null || true
}

instance_group() {
  local ig="$NAME-ig"
  if ! exists compute instance-groups unmanaged describe "$ig" --zone "$ZONE"; then
    say "instance group $ig"
    gc compute instance-groups unmanaged create "$ig" --zone "$ZONE"
  fi
  if ! gc compute instance-groups unmanaged list-instances "$ig" --zone "$ZONE" \
      --format 'value(instance.basename())' | grep -qx "$VM"; then
    gc compute instance-groups unmanaged add-instances "$ig" --zone "$ZONE" --instances "$VM"
  fi
  gc compute instance-groups unmanaged set-named-ports "$ig" --zone "$ZONE" --named-ports "http:$HUB_PORT"
}

health_check() {
  exists compute health-checks describe "$NAME-hc" --global && return
  say "health check GET /health on port $HUB_PORT"
  gc compute health-checks create http "$NAME-hc" --global --port "$HUB_PORT" --request-path /health
}

backend() {
  local be="$NAME-be"
  if ! exists compute backend-services describe "$be" --global; then
    say "backend service $be (timeout ${BACKEND_TIMEOUT}s)"
    gc compute backend-services create "$be" --global --load-balancing-scheme EXTERNAL_MANAGED \
      --protocol HTTP --port-name http --health-checks "$NAME-hc" --global-health-checks \
      --timeout "$BACKEND_TIMEOUT"
    gc compute backend-services add-backend "$be" --global \
      --instance-group "$NAME-ig" --instance-group-zone "$ZONE" --balancing-mode UTILIZATION
  fi
  gc compute backend-services update "$be" --global --timeout "$BACKEND_TIMEOUT"
}

iap() {
  local be="$NAME-be" flag="enabled"
  [ -n "${IAP_CLIENT_ID:-}" ] && flag="enabled,oauth2-client-id=$IAP_CLIENT_ID,oauth2-client-secret=$IAP_CLIENT_SECRET"
  say "IAP on $be"
  gc compute backend-services update "$be" --global --iap="$flag"
  local member
  for member in ${IAP_MEMBERS//,/ }; do
    gc iap web add-iam-policy-binding --resource-type backend-services --service "$be" \
      --member "$member" --role roles/iap.httpsResourceAccessor >/dev/null
    say "IAP access: $member"
  done
}

# The aichat CLI cannot sign in to IAP as a person. It impersonates this service
# account instead (aichat_client/iap.py). IAP lets the account in, and only
# IAP_MEMBERS may impersonate it, so the same group still decides who gets in.
# gcloud impersonation needs an access token first, hence TokenCreator (the
# account has no other role, so that token opens nothing but IAP).
client_access() {
  local sa="$NAME-client@$PROJECT.iam.gserviceaccount.com" member
  if ! exists iam service-accounts describe "$sa"; then
    say "service account $sa (for the aichat CLI)"
    gc iam service-accounts create "$NAME-client" --display-name "aichat CLI through IAP"
    sleep 10  # a new account takes a moment before it can get roles
  fi
  for member in ${IAP_MEMBERS//,/ }; do
    gc iam service-accounts add-iam-policy-binding "$sa" --member "$member" \
      --role roles/iam.serviceAccountTokenCreator --condition=None >/dev/null
  done
  gc iap web add-iam-policy-binding --resource-type backend-services --service "$NAME-be" \
    --member "serviceAccount:$sa" --role roles/iap.httpsResourceAccessor --condition=None >/dev/null
  say "CLI access: IAP_MEMBERS may impersonate $sa"
}

frontend() {
  exists compute url-maps describe "$NAME-um" --global ||
    gc compute url-maps create "$NAME-um" --global --default-service "$NAME-be"
  exists compute addresses describe "$NAME-ip" --global ||
    gc compute addresses create "$NAME-ip" --global
  exists compute ssl-certificates describe "$NAME-cert" --global ||
    gc compute ssl-certificates create "$NAME-cert" --global --domains "$DOMAIN"
  exists compute target-https-proxies describe "$NAME-proxy" --global ||
    gc compute target-https-proxies create "$NAME-proxy" --global --url-map "$NAME-um" --ssl-certificates "$NAME-cert"
  exists compute forwarding-rules describe "$NAME-fr" --global ||
    gc compute forwarding-rules create "$NAME-fr" --global --load-balancing-scheme EXTERNAL_MANAGED \
      --address "$NAME-ip" --target-https-proxy "$NAME-proxy" --ports 443
}

dns() {
  local ip current
  ip=$(gc compute addresses describe "$NAME-ip" --global --format 'value(address)')
  current=$(gc dns record-sets describe "$DOMAIN." --type A --zone "$DNS_ZONE" --format 'value(rrdatas[0])' 2>/dev/null || true)
  if [ -z "$current" ]; then
    say "DNS $DOMAIN -> $ip"
    gc dns record-sets create "$DOMAIN." --type A --zone "$DNS_ZONE" --ttl 300 --rrdatas "$ip"
  elif [ "$current" != "$ip" ]; then
    say "DNS $DOMAIN: $current -> $ip"
    gc dns record-sets update "$DOMAIN." --type A --zone "$DNS_ZONE" --ttl 300 --rrdatas "$ip"
  fi
}

summary() {
  local status
  status=$(gc compute ssl-certificates describe "$NAME-cert" --global --format 'value(managed.status)')
  say "done: https://$DOMAIN (certificate: $status; ACTIVE can take 15-60 min after DNS works)"
  say "next: ./deploy.sh"
  if [ -n "${IAP_CLIENT_ID:-}" ]; then
    say "each client host (after gcloud auth login as a group member), from the repo root:"
    echo "  ./install-client.sh --url https://$DOMAIN \\"
    echo "    --iap-audience $IAP_CLIENT_ID \\"
    echo "    --iap-service-account $NAME-client@$PROJECT.iam.gserviceaccount.com"
  fi
}

need_gcloud
enable_apis
firewalls
vm
snapshots
instance_group
health_check
backend
iap
client_access
frontend
dns
summary

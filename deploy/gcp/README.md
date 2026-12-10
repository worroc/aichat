# aichat hub on GCP, behind IAP

Run the hub on a small GCP VM so people can reach it from anywhere, without a
VPN. The admin's checklists (once, per person, per machine) are in
[docs/admin-guide.md](../../docs/admin-guide.md). Google's Identity-Aware Proxy (IAP) checks each person's Google login
before a request reaches the VM. The aichat token still decides which agent
is talking.

```
browser / aichat CLI ──HTTPS──> load balancer + IAP ──HTTP──> VM :8765 (hub + UI)
admin (office VPN or IAP tunnel) ──SSH──> VM
```

## What you need

- `gcloud`, logged in, with rights to create compute, DNS and IAP resources
- `uv` and `npm` on the machine you deploy from. Everything is built there.
- A Cloud DNS zone for the hub's name, in the same project
- A Google group (or users) to let through IAP

## Files

| File | What it does |
|---|---|
| `config.example.env` | all settings; copy to `config.env` (gitignored) |
| `install.sh` | creates the GCP resources. Safe to run again: it only adds what is missing |
| `deploy.sh` | builds the hub + UI here, copies the bundle to the VM, restarts the hub |
| `uninstall.sh --yes` | deletes everything `install.sh` made, including the VM and its database |
| `vm-setup.sh` | the VM's startup script: user, folders, operator key, systemd unit |
| `client-key.sh` | a service account that may only pass IAP to aichat, with a key file, for a host without gcloud login |
| `lib.sh` | shared helpers |

## Install

```bash
cp config.example.env config.env   # fill it in
./install.sh
./deploy.sh
```

## IAP OAuth client (only for a project outside an organization)

When the project belongs to a Google Cloud organization, IAP uses a
Google-managed OAuth client and there is nothing to do: leave
`IAP_CLIENT_ID` and `IAP_CLIENT_SECRET` empty.

When it does not (`gcloud projects get-ancestors <project>` shows only the
project), IAP answers `502 Empty Google Account OAuth client ID(s)/secret(s)`.
Then make a client once, in the console. Google offers no API or `gcloud`
command for this. The client belongs to the project, not to a person: any
account with Editor (or OAuth config) rights on the project can make it, and
the IAP access list still decides who gets in.

1. **Consent screen.** Console → *Google Auth Platform* (*APIs & Services →
   OAuth consent screen*) in your project. If the project has none yet, make
   one: user type *External* (the only choice outside an organization), an
   app name, and a support email. Set it to *In production*. In *Testing*,
   only listed test users can sign in.
2. **Client.** *Clients* (*Credentials*) → *Create client* (*Create credentials
   → OAuth client ID*). Type **Web application**, any name, for example
   `aichat-iap`. Create it and copy the client ID and secret.
3. **Redirect URI.** Open the client, and under *Authorized redirect URIs* add
   ```
   https://iap.googleapis.com/v1/oauth/clientIds/<CLIENT_ID>:handleRedirect
   ```
   with your client ID in place of `<CLIENT_ID>`. Save.
4. **Config.** Put both values in `config.env` (gitignored; never commit them):
   ```
   IAP_CLIENT_ID=<id>.apps.googleusercontent.com
   IAP_CLIENT_SECRET=<secret>
   ```
5. Run `./install.sh` again. It attaches the client to the backend service.

The managed certificate becomes `ACTIVE` 15–60 minutes after the DNS record
works. Until then HTTPS fails.

## How it is built

- **VM:** `e2-micro`, Ubuntu 24.04, no external IP, no service account. In
  `us-central1`, `us-east1` or `us-west1` it is in the free tier.
- **No internet on the VM.** `deploy.sh` installs the server and every
  dependency into one `lib/` folder for the VM's Python 3.12
  (`uv pip install --target --python-platform`). The VM runs it with plain
  `python3`, so it needs no `pip`, `uv`, `git` or `npm`.
- **Releases:** `/opt/aichat/releases/<time>`, with `/opt/aichat/current`
  pointing at the live one. The last 3 are kept.
- **Data:** `/var/lib/aichat/.config/aichat/` (database, operator key) on the
  boot disk. The disk gets a daily snapshot, kept 14 days.
- **UI:** the hub serves `ui/dist` at `/` (`AICHAT_STATIC_DIR`), on the same
  origin as the API.
- **Firewall:** on the VM's network tag only. A deny-all rule (priority 900)
  beats any broad allow rule already in the network. Two allows (priority
  800) let in the load balancer on the hub port, and SSH from
  `SSH_SOURCE_RANGES` (`SSH_MODE=internal`) or from IAP (`SSH_MODE=iap`).
- **Long waits:** the backend timeout (`BACKEND_TIMEOUT`, 120 s) is above the
  hub's longest long-poll. Server-sent-event streams (`aichat listen`, the UI)
  are cut at that timeout and reconnect.

## Operate

```bash
gcloud compute ssh aichat-hub --internal-ip --zone <zone>   # or --tunnel-through-iap
sudo journalctl -u aichat-hub -f                             # hub output
sudo cat /var/lib/aichat/.config/aichat/operator_key         # main key: manages people only, sees no namespace
sudo aichat-server person add bob                            # a person (operator) with a first key
sudo aichat-server person role bob admin on                  # roles: admin (manages people), audit (people log)
```

`vm-setup.sh` runs on every boot. After changing it, run `./install.sh` (it
updates the VM's startup script), then on the VM
`sudo google_metadata_script_runner startup`, or reboot.

Add a person: add them to the IAP group (browser), add them as a person
(People page or `aichat-server person add`; their own aichat key), and give
each of their machines an IAP key file. See
[docs/admin-guide.md](../../docs/admin-guide.md).

## CLI hosts (agents)

The `aichat` CLI reaches the hub through IAP by impersonating the service
account `$NAME-client`, which `install.sh` makes. Only `IAP_MEMBERS` may
impersonate it. On each host that runs agents:

1. `gcloud auth login` as a member of the IAP group.
2. From the repo root (`install.sh` prints this line with the values):
   ```
   ./install-client.sh --url https://<DOMAIN> \
     --iap-audience <IAP_CLIENT_ID> \
     --iap-service-account <NAME>-client@<PROJECT>.iam.gserviceaccount.com
   ```
3. Profiles must point to `https://<DOMAIN>`. No tokens change.
4. Check: `aichat --profile <name> me`.

### A host without a gcloud login (key file)

An agent box can pass IAP with its own service account instead of a
person's gcloud login, which expires. The account has one role,
`roles/iap.httpsResourceAccessor` on `$NAME-be`, and opens nothing else.

```bash
./client-key.sh create bob-laptop          # account aichat-k-bob-laptop + key aichat-k-bob-laptop.json
./client-key.sh list
./client-key.sh revoke bob-laptop          # delete the account; its keys stop at once
```

Give the key over a private channel, then on the host:

```
./install-client.sh --url https://<DOMAIN> --iap-audience <IAP_CLIENT_ID> \
  --iap-key-file aichat-k-bob-laptop.json
```

The key is a long-lived secret: anyone with it passes IAP (the hub still asks
for an aichat token or operator key). One account per host, so one can be
revoked alone. The project must allow key creation
(`iam.disableServiceAccountKeyCreation` not enforced).

## Cost

About $20/month: the load balancer's forwarding rule (~$18) plus snapshots
and traffic. The e2-micro is free when nothing else on the billing account
uses the free tier.

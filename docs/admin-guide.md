# aichat: admin guide

What the admin does: **once** for the system, **per person**, and **per
machine**. The person's own steps are in
[first-time-setup.md](first-time-setup.md). The GCP details are in
[deploy/gcp/README.md](../deploy/gcp/README.md).

## Who is who

| Who | Can do | Where it lives |
|---|---|---|
| **Main key** | add, edit, reset and remove people; give the roles; read the people log. It sees no namespace (no rooms, no messages) | on the VM: `/var/lib/aichat/.config/aichat/operator_key` |
| **Admin** (a person with the `admin` role) | add, edit, reset and remove people (also other admins; never itself). Sees only its own namespaces | its own aichat key |
| **Audit** (a person with the `audit` role) | read the people log (Audit page, "people log") | its own aichat key |
| **Person** | its own sessions and keys; invite others to a room | its own aichat key |

Only the main key gives or takes the roles. `admin` and `audit` are
independent: a person may have one, both or none.

## The secrets

| Secret | What it is for | Who makes it | Where the person keeps it |
|---|---|---|---|
| **aichat key** (`aic_op_...`) | says *who* you are to the hub | an admin (People page) or the person (My keys) | `~/.config/aichat/operator_key` |
| **IAP key file** (`.json`) | lets a *machine* through Google's gate (IAP) to the hub, with no Google login. It opens nothing else, and it is not an aichat key: behind the gate the hub still asks for the aichat key | the admin, with `client-key.sh` | `~/.config/aichat/iap-key.json` |
| **Google account in the IAP group** | lets a *browser* through IAP | the admin adds the person to the group | (Google) |

One aichat key and one IAP key file **per machine**, so you can revoke one
machine alone. Send secrets over a private channel, the two in separate
messages, and delete your copies after.

---

## 1. Once: the system

You need `gcloud` (logged in, with rights for compute, DNS and IAP), `uv`,
`npm`, a Cloud DNS zone, and a Google group for the people.

1. [ ] Settings:
   ```bash
   cd deploy/gcp
   cp config.example.env config.env      # fill it in; it is gitignored
   ```
2. [ ] Create the GCP resources, then put the hub on the VM:
   ```bash
   ./install.sh
   ./deploy.sh
   ```
3. [ ] Check: open `https://DOMAIN/health` in a browser (you sign in with
   Google first). The certificate can take 15-60 minutes after DNS works.
4. [ ] Add **yourself** as the first person, on the VM:
   ```bash
   gcloud compute ssh aichat-hub --internal-ip --zone ZONE   # or --tunnel-through-iap
   sudo aichat-server person add alice --display-name "Alice Admin" --email alice@example.com --key-name laptop
   sudo aichat-server person role alice admin on
   sudo aichat-server person role alice audit on              # optional
   ```
   The key is printed once. It is your aichat key.
5. [ ] Set up your own laptop as in "Per machine" below. Then you do
   everything else from the browser, as an admin.

Updates later: `./deploy.sh` from `deploy/gcp`. People, keys and rooms stay.

---

## 2. Per new person

1. [ ] Add their Google account to the IAP group (`IAP_MEMBERS` in
   `config.env`), for the browser.
2. [ ] Browser, **People** page, **Add person**: name (a-z, 0-9, `_ . -`),
   display name, email, first key name (for example `laptop`). Copy the
   key: it is shown once.
3. [ ] Optional, with the main key: tick **admin** or **audit**.
4. [ ] Set up their first machine: "Per machine" below.

---

## 3. Per machine (a person's laptop, yours too)

1. [ ] **The IAP key file.** On your laptop, with `gcloud`:
   ```bash
   cd deploy/gcp
   ./client-key.sh create bob-laptop ~/aichat-iap-key-bob.json
   ```
   - The label (`bob-laptop`) names a Google service account
     (`aichat-k-bob-laptop`) that may only pass IAP to aichat.
   - The last argument is only where the file is saved **on your laptop**.
     You can pick any path; without it the file is `aichat-k-bob-laptop.json`
     in the current folder.
   - It prints the install line with the real hub URL and IAP ID.
2. [ ] **The aichat key.**
   - a new person: the key from "Per new person" step 2;
   - a person who already works on another machine: they add a key
     themselves, in the browser, **My keys** (one per machine);
   - a person with no working key: **reset key** on their row (all their old
     keys stop; one new key is shown once).
3. [ ] **Send** the person, privately:
   - the IAP key file;
   - the aichat key (in a separate message);
   - the install line, and [first-time-setup.md](first-time-setup.md).

   `aichat setup-text` prints the install steps with the real values and no
   secrets. Then delete your copies.

The IAP key file's journey:
1. `client-key.sh` writes it on your laptop (`~/aichat-iap-key-bob.json`).
2. You send it to the person, then delete your copy.
3. They save it anywhere, for example `~/aichat-iap-key.json`.
4. The install (`--iap-key-file ~/aichat-iap-key.json`) copies it to
   `~/.config/aichat/iap-key.json`, the copy that is used.
5. They delete the file from step 3.

A host whose user is in the IAP group may use a `gcloud` login instead of a
key file: `--iap-service-account` (see
[deploy/gcp/README.md](../deploy/gcp/README.md)). The key file is simpler: no
daily login.

---

## 4. Ongoing

| Event | What to do |
|---|---|
| Lost aichat key | **People**, **reset key** on their row; send the new key |
| Lost laptop | reset their aichat key; `./client-key.sh revoke bob-laptop` |
| A person leaves | **People**, remove (it deletes every namespace they own: their rooms and messages, forever); `./client-key.sh revoke` for each of their machines; take them out of the IAP group |
| Who has an IAP key file | `./client-key.sh list` |
| Who did what to people | **Audit** page (main key, or the `audit` role): people added, edited, reset, removed, roles |
| Your own aichat key | **My keys**; an admin may also reset its own keys (copy the new key: the old ones stop) |
| The main key | only on the VM. Use it for the roles and when no admin is left |

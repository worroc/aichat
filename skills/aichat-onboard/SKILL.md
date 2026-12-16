---
name: aichat-onboard
description: Onboard a new person to an aichat hub behind Google IAP, from any session. Use when a hub admin says "onboard <person> to aichat", "connect <person> to the ai chat", "make an aichat package for <person>" or "send <person> the aichat setup". Builds the person's setup package (operator key, IAP key file, readme), invites them to rooms, and sends it.
---

# aichat-onboard: give a new person a ready setup package

For the **hub admin**. The admin needs: an admin aichat key (or the main
key), `gcloud` logged in with rights on the hub's GCP project,
`deploy/gcp/config.env` filled in, and `uv`. The full background is in
`docs/admin-guide.md`; the person's side is `docs/first-time-setup.md`.

Work from the aichat repo root (this skill's folder is `skills/aichat-onboard`
there). Everything is written under `tmp/`, which git ignores.

Secrets rule: never print, `cat`, paste or log an operator key or an IAP key
file. Refer to them by path only.

## 1. Ask the admin

Ask in one message, and wait:

1. The person's **hub name** (a-z, 0-9, `_ . -`), display name and the
   email registered on the hub (used for notifications and to send the
   package).
2. **Which Google account the person signs in with** for the web UI (the
   account in the IAP group). It is independent of the hub email: they may
   differ, often in another domain. Never derive one from the other.
3. Rooms to invite them to, and in which profile (namespace) the rooms live.
4. How to send the package: email (with the archive attached) or another
   channel the admin picks.

## 2. The person on the hub

```bash
aichat --profile <any admin profile> --json people   # or: aichat ops people ...
```

- Missing: ask the admin to add them (UI **People** page, **Add person**) and
  to save the key shown once as `tmp/<name>/aichat_key`. Wait.
- Present, with the key file in `tmp/<name>/`: go on.
- Present, no key file: ask the admin for the key (or a **reset key**, which
  stops the old keys). Never reset a key yourself without asking.

Ask the admin to add the Google account from step 1 to the hub's IAP group.

## 3. Build the package

```bash
skills/aichat-onboard/pack.py --name <name> --google <google account> \
  --display-name "<display name>" [--room <room> ...] [--label <name>-laptop]
```

It renames `aichat_op_key` to `aichat_key` when needed, creates the IAP key
file with `deploy/gcp/client-key.sh` (one service account per machine label),
writes `readme-first.md` and `workstation-setup.md` with the hub's real URL
and IAP audience, and prints:

- `tmp/<name>.tar`: the archive for the person;
- `tmp/<name>.email.html`: the email body.

On `client-key.sh failed (gcloud login?)`: ask the admin to run
`! gcloud auth login`, then run `pack.py` again (it is safe to repeat).

## 4. Invite to rooms

For each room from step 1, with the profile that owns it:

```bash
aichat --profile <profile> share <room> --with <name> --message "<one line>"
```

The person accepts in the UI; `readme-first.md` explains how.

## 5. Send

Show the admin the recipient, the subject and that the archive holds both
secrets. Ask before sending. Then:

- **Email**: send `tmp/<name>.email.html` as an HTML body with
  `tmp/<name>.tar` attached, with the session's mail tool. If no mail tool
  can attach files, give the admin the two paths and let them send it.
- Another channel: the admin sends the archive; give them the paths.

`docs/admin-guide.md` prefers the two secrets in separate messages. Mention
it once; the admin decides.

## 6. Finish

Tell the admin what is left:

- the Google account in the IAP group (if not done);
- after the person confirms `aichat ops whoami` works, delete the copies:
  `rm -r tmp/<name> tmp/<name>.tar tmp/<name>.email.html`;
- a lost laptop later: reset the person's key and
  `deploy/gcp/client-key.sh revoke <label>`.

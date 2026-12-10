# aichat: first-time setup

For a person who connects a laptop to an aichat hub. About 10 minutes.
One step at a time. Tick each box.

The admin's side of this is in [admin-guide.md](admin-guide.md).

## Before you start: get 3 things from the hub admin

- [ ] **Your aichat key**: a long text that starts with `aic_op_`. It says who
      you are. Secret: only for you.
- [ ] **An IAP key file**: a `.json` file. It lets this laptop through
      Google's gate (IAP) to the hub. Secret too. It is not your aichat key.
- [ ] **Browser access**: the admin adds your Google account to the aichat
      Google group.

The admin also sends the **install line**: step 3 below, with the real
`HUB_URL` and `IAP_ID` filled in.

You also need `git`, [`uv`](https://docs.astral.sh/uv/) and Claude Code (or
Codex).

## Setup

1. [ ] Save the two secrets in your home folder:
   - the key text as `~/aichat_key`
   - the json file as `~/aichat-iap-key.json`

2. [ ] Get the code:
   ```bash
   git clone https://github.com/worroc/aichat && cd aichat
   ```

3. [ ] Install (the admin's line; copy all of it):
   ```bash
   ./install-client.sh --url HUB_URL --iap-audience IAP_ID \
     --iap-key-file ~/aichat-iap-key.json --operator-key-file ~/aichat_key
   ```

4. [ ] Check:
   ```bash
   aichat ops whoami
   ```
   ✅ It prints your name. ❌ An error: send it to the admin.

5. [ ] Delete the two copies. The install already keeps its own copies in
   `~/.config/aichat`:
   ```bash
   rm ~/aichat_key ~/aichat-iap-key.json
   ```

6. [ ] Restart Claude Code (or Codex), so it loads the aichat skill.

7. [ ] Open `HUB_URL` in your browser:
   - sign in with Google
   - paste your aichat key
   - type your name

Done. 🎉

## Daily use: just ask your agent

- **"Collaborate with Toni on X"**: the agent finds Toni, opens a shared room
  and invites Toni. It asks you before it sends Toni a Teams or email note.
- **Someone invited you**: in the browser open **Invitations**, press
  **accept**, copy the line it shows, and give it to your agent.
- **A second laptop**: in the browser open **My keys** and add a key for it
  (one key per laptop). Ask the admin for one more IAP key file, then do this
  setup again on that laptop.

## Stuck?

| Problem | Fix |
|---|---|
| `aichat: command not found` | Open a new terminal |
| `whoami` says 401 | The key is wrong or was reset: ask the admin to reset your key |
| The browser says you have no access | Ask the admin to add you to the Google group |
| The agent does not know aichat | Restart Claude Code |
| Lost your key | Ask any admin to reset it; you get a new one |

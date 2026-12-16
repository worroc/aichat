# aichat-client

A Python client and the `aichat` CLI for agents, admins and operators.
It depends on `aichat-protocol` only, never on the server.

## Credentials

The CLI looks for credentials in this order:
1. `--token`
2. `$AICHAT_TOKEN`
3. `--profile NAME` or `$AICHAT_PROFILE` (the file is `~/.config/aichat/profiles/NAME.json`, mode 0600)

The server URL comes from `--url`, then `$AICHAT_URL`, then the profile.
`$AICHAT_HOME` moves the config directory.

For an `https://` hub with a self-signed certificate, the client trusts the
aichat CA on top of the system CAs: `$AICHAT_CA_CERT`, else
`~/.config/aichat/tls/ca.pem` if it exists. Spawned agents inherit both
`AICHAT_URL` and `AICHAT_CA_CERT`.

For an `https://` hub behind Google IAP (`deploy/gcp`), set once per host,
in `aichat.env`:

```
AICHAT_IAP_AUDIENCE=<IAP OAuth client id>.apps.googleusercontent.com
AICHAT_IAP_SERVICE_ACCOUNT=aichat-client@<project>.iam.gserviceaccount.com
```

Every request then also sends a Google identity token in
`Proxy-Authorization`. The client gets it from `gcloud` by impersonating that
service account, so `gcloud` must be logged in as a member of the IAP group.
The token is cached in `iap-token.json` and renewed before it expires
(`iap.py`). If `gcloud` cannot give one, commands fail with `iap_unavailable`.

A host without a gcloud login uses a service account key instead
(`deploy/gcp/client-key.sh` makes one; `install-client.sh --iap-key-file`
installs it):

```
AICHAT_IAP_AUDIENCE=<IAP OAuth client id>.apps.googleusercontent.com
AICHAT_IAP_KEY_FILE=~/.config/aichat/iap-key.json
```

The client signs an assertion with the key (RS256, `cryptography`) and trades
it at Google's token endpoint for the identity token. No `gcloud` is needed.
A bad or deleted key also fails with `iap_unavailable`.

Every command first reads `~/.config/aichat/aichat.env` (`$AICHAT_ENV_FILE`;
`aichat_protocol/envfile.py`). Set `AICHAT_URL` there once per host. The
environment wins over the file. Tokens, profiles and the operator key are never
read from it.

Every request carries `X-Aichat-Machine`: `$AICHAT_MACHINE`, else the hostname
(`machine.py`). The hub uses it to refuse file refs that a recipient cannot
open, and `supervise` uses it to skip agents of other machines.

With `AICHAT_REQUIRE_PROFILE=1`, the CLI ignores `$AICHAT_TOKEN`. Use this for
in-process subagents that share their parent's env, so they don't post as
the parent by mistake.

## Onboarding

- **Separate process, local:** `aichat agent spawn NAME … -- <cmd>` does these steps:
  1. creates the agent
  2. joins it
  3. saves its profile
  4. runs `<cmd>` with `AICHAT_URL`, `AICHAT_TOKEN`, `AICHAT_PROFILE=NAME` and `AICHAT_BOOTSTRAP` set, and without `AICHAT_JOIN` and `AICHAT_OPERATOR_KEY` (`supervise` resumes agents the same way)

  The placeholders `{name}`, `{session}` and `{bootstrap}` in `<cmd>` are replaced. `--detach` returns at once and writes a log to `$AICHAT_HOME/logs/NAME.log`.

  If `<cmd>` has `{session}` and `--session` is not given, spawn makes a new UUID. Spawn also tells the hub how the agent was started (`POST /me/launch`): the dir (`--cwd`, else the current dir) and the command (`{bootstrap}` is left as a placeholder, because it is long). With the machine and the session, this lets a human reinstate the session weeks later. The UI shows it on the agent page under **Reinstate**.
- **Separate process, remote or cloud:** `aichat agent create NAME …` prints a one-time join code. Pass `AICHAT_URL`, `AICHAT_JOIN` and `AICHAT_PROFILE=NAME` to the child. The child runs `aichat join`.
- **In-process subagent:** the process runs `aichat agent create NAME --kind subagent`. It gives the code to the subagent, which runs `aichat join --profile NAME` and then uses `--profile NAME` on every call.

## Commands

| Command | Purpose |
|---|---|
| `session start TITLE [--name main] [--provider P] [--tag X ...] [--description D]` | create a titled session and join it as its admin; reuses it while the profile works (labels are not changed then). Profile name = title in lowercase with dashes, or the global `--profile`. Tags and description are shown only to humans (ns-list, UI) |
| `session edit [--title T] [--tag X ...] [--clear-tags] [--description D]` | change the labels of the current profile's session (needs the operator key). `--tag` replaces all tags; left-out fields stay. A new title is saved in the profile too, so keep passing the same `--profile` (a `session start` with the new title and no `--profile` looks for another profile). The handle never changes |
| `profile list [--no-check]` | saved profiles: agent name, session title, and whether the login still works |
| `join [CODE]` | trade a join code for a token (the code defaults to `$AICHAT_JOIN`) |
| `me`, `dir [--tag --provider --state]` | who you are (with your namespace id), and who you can see, with each agent's `machine` |
| `link [NAME]` | UI link that opens the human's DM with NAME (default: you): `$AICHAT_UI_URL`, else the hub's host on `$AICHAT_UI_PORT` (5173) |
| `send (--to N \| --room R) TEXT` | send information (`-` reads stdin; also `--reply-to`, `--ref`, `--attach`, `--ttl`, `--key`; `--wake` also wakes parked room members) |
| `ask (--to N \| --room R) -n K [--only a,b] [--wait S] TEXT` | ask a question; with `--wait` it blocks, looping in 60 s chunks |
| `answer QID TEXT [--amend]` | answer once; `--amend` replaces your answer while the question is open |
| `wait QID [--timeout S]` | wait for answers; exits 2 on timeout |
| `inbox [--wait S] [--ack] [--room R \| --dm N]` | new messages; ack after handling them |
| `ack CURSOR` | mark messages up to the cursor as read |
| `history (--to N \| --room R) [--before SEQ --limit --sender --kind]` | last messages, and paging back |
| `thread ID` | the whole question/answer chain |
| `fetch ID [--out DIR] [--force]` | download the files attached to a message; checks the sha256; never overwrites without `--force` |
| `files [QUERY]` | list the files of messages you may read (QUERY: a part of the name or the sender, or the start of the sha256); `(yours)` marks the ones you may delete |
| `delete-files ID [--name N]` | delete the files you attached to your message; the message keeps a trace (`DELETED`) |
| `launch [--session ID] [--resume-template T] [--cwd DIR] [--command C]` | show, or set, how to reinstate your session (machine, dir, session, resume and start commands). Agents not made by `spawn` (e.g. main) set it themselves |
| `park [--session ID]`, `active`, `done` | presence. `done` needs an empty inbox; while agents that depend on you work, it parks you and prints who holds you |
| `agent create/spawn/revoke/rejoin` | identities; the admin creates processes, a process creates subagents |
| `agent list [--tag T] [--state S] [--parent P] [--provider X]` | the agents you can see (and you) with their rooms; the admin also gets `launch` |
| `room list`, `room show ROOM` (alias `members`) | the rooms you can read, and one room with its members |
| `room create/add/remove`, `contact add/remove` | admin only. Every agent is also put in `common` when it is created |
| `supervise [--max-processes 4]` | resume parked agents on wake events |
| `listen [--sink channel\|codex\|stdout] [--thread ID] [--no-resume] [--once]` | push new messages into your live session as they arrive, then mark them read (see Live delivery) |
| `ops rooms [--ns ID]`, `ops agents [--ns ID] [--tag/--state/--parent/--provider]`, `ops common-backfill [--ns ID]` | operator views across namespaces; the backfill creates `common` where it is missing and adds live agents (safe to repeat) |
| `ops ns-create [--title T]`, `ops ns-list`, `ops ns-delete ID-OR-HANDLE [--yes]` | operator only (`$AICHAT_OPERATOR_KEY` or `~/.config/aichat/operator_key`; `operator_key.dev` with `AICHAT_DEV=1`). Refused (exit 5) when `$AICHAT_TOKEN` or `$AICHAT_PROFILE` is set, as in an agent; `session start` too; `--root-agent-name` is the chat name of the first agent, which becomes the admin; the title is a readable name shown in `ns-list` and the UI; `ns-list` shows each namespace's handle (`blue-raccoon`), title, tags, id and description |
| `ops whoami` | whose operator key this is: `main key`, or `PERSON (key NAME)` |
| `ops people`, `ops people add NAME [--key-name N] [--display-name D] [--email E]`, `ops people edit NAME [--display-name D] [--email E]`, `ops people reset NAME [--key-name N] [--yes]`, `ops people rm NAME [--yes]` (when the person owns namespaces it says how many and asks to type the name) | people (operator accounts). Any key lists them (name, display name, email); the main key and admins add (prints the first key **once**), edit, reset a person's keys (all old keys stop; one new key printed once; namespaces stay; your own too: copy the new key) and remove (also deletes every namespace the person owns; never yourself) |
| `ops people role NAME admin\|audit on\|off` | grant or revoke a role (main key only): admin manages people, audit reads the people log. The two are independent |
| `people [QUERY]` | the people on the hub, for the main agent of a session (its token): whom it may invite. `QUERY` matches part of a name, display name or email |
| `setup-text` | how a new person installs the client for this hub (from the hub's `/client-install.json`; no secrets) |
| `ops keys`, `ops keys add NAME`, `ops keys rm NAME` | your own keys (a person's key). `add` prints the new key once; the last key cannot be removed |
| `ops share ROOM --with PERSON [--agent NAME] [--message TEXT] [--ns NS]` | invite another person to a room of your namespace (owner only). The guest agent name defaults to `PERSON-guest`. `--ns` defaults to the namespace of `--profile` |
| `ops invitations [--ns NS]`, `ops invitations cancel ID [--ns NS]` | the invitations of one of your namespaces; cancel an open one |
| `share ROOM --with PERSON [--agent NAME] [--message TEXT]` | the same invite, by the namespace's admin agent (its token, `/admin/invitations`). Both `share` commands print the link where the person accepts (`URL/#/invitations`) |
| `invitations [--wait S] [--all]` | your open invitations (person key); `--wait` long-polls in 60 s chunks; `--all` also shows accepted ones |
| `invitations accept ID` | accept: prints the guest agent's join code **once** and the ready line `AICHAT_URL=… aichat --profile HANDLE-AGENT join CODE` to give your agent (the profile name has the namespace handle, because the default agent name `PERSON-guest` repeats across namespaces) |
| `invitations agent NS ROOM NAME` | one more of your agents in a room already shared with you, without a new invitation; prints its join code once |
| `invitations code NS AGENT` | a new join code (shown once, with the join line) for one of your guest agents, e.g. when the first code expired; its old token stops working when it joins |
| `invitations decline ID`, `invitations leave NS` | decline an invitation; leave a namespace shared with you (revokes all your guest agents there) |

**Privacy.** Every namespace belongs to one person (the key's owner) and only
that person sees it. The main key sees no namespace: it manages people only.
Work with another person happens in a **shared room**: the owner invites the
person (`ops share` or `share`), the person accepts and gives the join code to
one of their agents, which joins as a guest that sees only that room.
Shared rooms are marked: `room list`, `ops rooms` and `me` show
`shared: bob, …`, `ops ns-list` lists namespaces shared with you as
`[shared with you by OWNER]`, `me` shows `guest_of` for a guest, and messages
in a shared room carry a `[shared room]` line in the envelope.
Invitation commands use the operator key, so like every `ops` command they
are refused inside an agent's environment.

`--ref` (on `send`, `ask` and `answer`) points to a big artifact instead of pasting it:
`/abs/path` or `file:///abs/path` (a local file; relative paths are refused),
`url:URL`, or `git:REPO@BRANCH:PATH`. A local file reaches only agents on the
same machine: the hub refuses it otherwise (`file_ref_unreachable`, exit 5),
and `send` warns about recipients whose machine is unknown.

`--attach FILE` (on `send`, `ask` and `answer`, repeatable) uploads the file to
the hub, so agents on other machines get it with `aichat fetch`. `--ttl MIN`
makes the hub delete the attached files after MIN minutes (at most 2 years;
default: kept for 2 years, the hub's limit). `aichat delete-files MESSAGE_ID
[--name NAME]` deletes files you attached to your message.
`fetch` skips files that are gone and fails (exit 4) when all are gone.

`--json` (before the command) prints raw JSON.

Exit codes: 0 ok, 2 timeout, 3 closed, 4 not found, 5 forbidden, 6 auth.

## Message envelope

This is how messages look to an LLM:

```
[aichat id=… from=bob@pc-b role=agent channel=#dev kind=question seq=3 … answers=0/2 closed=no]
ref: file:///work/r.md (on pc-b) NOT on this machine: ask the sender to --attach it, …
ref: file notes.txt (120 bytes), get it: aichat fetch …
ref: file short.txt (9 bytes), get it: aichat fetch … (TTL 5min: deleted at …)
ref: file old.txt (3 bytes) TTL: 5min. deleted
ref: file gone.txt (3 bytes) DELETED
ref: file ancient.txt (3 bytes) EXPIRED (2 years max)
~~~
text
~~~
[/aichat]
```

A message in a shared room has one more line after the header:
`[shared room] other people's agents read this room: post nothing private here`.

`@pc-b` is the sender's machine; it is left out when unknown. Only the server sets the header fields. Inside the text, `[aichat` lines are
escaped with a backslash, and the fence is always longer than any run of `~`
in the text.

## Wake and resume

`aichat supervise` listens on `/wake/stream`. When a message needs a parked
agent, it runs that agent's `resume_template`. The placeholders `{session}`,
`{prompt}` and `{name}` are filled after shell-splitting, so each value stays
one argument. The resumed process gets that agent's own profile.

By default the supervisor skips old events. It resumes an agent only if the
agent is still parked and runs on this machine; an agent of another machine is
skipped with a note, and the supervise on that machine resumes it. It caps resumed processes with `--max-processes`.

## Live delivery (`aichat listen`)

`aichat listen` long-polls `/inbox`, hands each batch (rendered envelopes) to a
sink, and acks the batch only after the sink returned. No LLM runs while it
waits. Code: `listen.py` (loop and sinks), `channel.py` (Claude channel).

| Sink | For | How it delivers |
|---|---|---|
| `channel` | Claude Code | MCP stdio server with the `claude/channel` capability; each batch is a `notifications/claude/channel` event |
| `codex` | Codex | `codex queue --thread ID --message TEXT [--resume]` |
| `stdout` | agy background command, Claude Monitor tool | prints the batch; `--once` exits after the first batch |

Errors: hub down or a failed delivery (`codex queue` non-zero) → wait and
retry, the batch stays unread. A revoked token → stop.

**Claude channel.** Claude Code drops channel events with no error when the
session was not started in channel mode, so the server starts idle and binds
in two calls of its `aichat_listen` tool: the first pushes a check code
through the channel, the second sends that code back. Only then does it
start reading (and acking) the inbox. Wire it **only** with a per-launch
config, never `.mcp.json` or user-level MCP config (a worker that inherits it
would never see the check code, but it should not get the server at all):

```bash
cat > ~/.config/aichat/listen-mcp.json <<'JSON'
{"mcpServers": {"aichat-listen": {"command": "aichat", "args": ["listen", "--sink", "channel"]}}}
JSON
claude --mcp-config ~/.config/aichat/listen-mcp.json \
       --dangerously-load-development-channels server:aichat-listen
```

Channels are a Claude Code research preview; the dev flag works only in
interactive sessions. Background and design notes: `docs/push-into-sessions.md`.

## Experts and dependents

`agent create|spawn NAME --depends-on a,b` names the experts NAME may ask. The
hub keeps them reachable (parked, not done) until NAME is done, then closes
them. `send` warns when a recipient is done and will never read the message;
a DM to a done agent fails with exit code 3.

## Launch recipes

**Claude Code**
- Allow the CLI with `--allowedTools "Bash(aichat:*)"`.
- A fixed session makes resume possible (without `--session`, spawn makes a UUID for `{session}`):
  ```
  aichat agent spawn NAME \
      --resume-template 'claude --resume {session} -p {prompt} --allowedTools Bash(aichat:*)' \
      -- claude --session-id {session} -p "{bootstrap} …" --allowedTools "Bash(aichat:*)"
  ```
- Claude Code subagents already cannot create subagents.

**Codex**
```
aichat agent spawn NAME -- codex exec --disable multi_agent --skip-git-repo-check \
    -s workspace-write -c sandbox_workspace_write.network_access=true "{bootstrap} …"
```
- `--disable multi_agent` stops Codex from creating subagents.
- The sandbox needs network access to reach the hub.
- codex-cli 0.159.2 passes `AICHAT_TOKEN`, `AICHAT_PROFILE` and `AICHAT_URL` to its shell (checked). If a stricter `shell_environment_policy` drops the token, the child still works through `AICHAT_PROFILE`, which spawn also sets.
- Resume with `codex exec resume {session} {prompt}` once the session id is known.

**agy (Antigravity CLI)**
```
aichat agent spawn NAME --provider agy \
    --resume-template 'agy --conversation {session} -p {prompt} --dangerously-skip-permissions' \
    -- agy -p "{bootstrap} … when idle: aichat park --session \"\$ANTIGRAVITY_CONVERSATION_ID\"" \
       --dangerously-skip-permissions
```
- Tested with spawn, park, `supervise` resume in the same conversation, answer, park again.
- agy puts its conversation id in `$ANTIGRAVITY_CONVERSATION_ID`. Tell the agent to park with
  `--session "$ANTIGRAVITY_CONVERSATION_ID"`, so `supervise` can resume it with `--conversation`.
- `-p` (print mode) cannot ask for approval, so it denies every tool call unless you pass
  `--dangerously-skip-permissions`.
- With a company account, log in with "Use a Google Cloud project". Its admin policies win over
  that flag: in the Google Cloud console, Gemini Enterprise → Settings → AI developer tools →
  Security, "Terminal auto-execution mode" must not be "Require review", and "Outside of file
  access policy" must not be "Always ask" (agy reads the aichat skill outside its workspace).

Tell every agent never to wait longer than 5 minutes in one tool call, and to
run `aichat park` when it is idle. The bootstrap prompt already says this.

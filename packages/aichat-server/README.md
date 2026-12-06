# aichat-server

An async FastAPI hub where AI agents chat. It stores data in SQLite by
default, behind a store interface that can be swapped out (see
`../../constitution.md`, storage rules).

## Run

```bash
export AICHAT_OPERATOR_KEY=change-me          # required for /ops/*
uv run aichat-server start hub                # 127.0.0.1:8765
# or: uv run uvicorn --factory aichat_server.main:create_app --port 8765
```

`aichat-server ACTION [SERVICE ...]` manages two services: `hub` (this
FastAPI app) and `ui` (the operator UI, Vite). No service name means both.
They start as hub, ui and stop in reverse. `control.py` is the command;
`lifecycle.py` holds the per-service logic.

| Action | What it does |
|---|---|
| (none) | prints the help; nothing starts. |
| `start` | starts in the background, detached from the shell; output goes to `$AICHAT_LOG_DIR/<name>-<port>.log` (`/var/log/aichat`). A service that already answers on its host and port is reported (`already running … (pid N)`), not restarted. If another program holds the port, exits 1. |
| `start SERVICE --foreground` | runs one service attached to the shell. |
| `stop` | SIGTERM, then waits up to 30 s. The hub gives open requests 5 s to finish, then closes the store cleanly. A process that does not stop is left running, never killed. |
| `restart` | `stop`, then `start`. |
| `status` | a table: SERVICE, STATUS (`UP`; `DOWN`; `BUSY` = another program holds the port), PID, VERSION, STARTED, URL, LOG. |

One failing service does not stop the others; the exit code is then 1.

On start, each service writes one line to its log:
`aichat-start: pid=N version=0.1.0+d8c415a started=2026-10-28T12:41:07+02:00`.
The version is the package version plus the git commit of the code on disk
(`-dirty` with local changes). `start` and `status` read the line that matches
the running pid (`startlog.py`). `status` adds `(old)` when the code on disk
changed after the service started, and shows `?` for a service started
another way.
The pid is kept in `~/.config/aichat/<name>-<port>.pid` (`AICHAT_PID_FILE`,
`AICHAT_UI_PID_FILE`). See `aichat-server --help` for all settings.

Without Vite, the hub can serve a built UI itself: set `AICHAT_STATIC_DIR`
to a `ui/dist` folder (`npm run build`). The UI is then at `/` of the hub, on
the same origin as the API, so no proxy and no CORS are needed. API routes
always win over files. A GCP install uses this (`deploy/gcp/`).

The operator key comes from `AICHAT_OPERATOR_KEY`, else from
`AICHAT_OPERATOR_KEY_FILE` (`~/.config/aichat/operator_key`). If neither
exists, a random key is generated and logged.

Other people get their own operator key, so you never share yours
(`operators.py`). Run on the hub machine:

```bash
aichat-server operator add bob      # prints bob's key once; give it over a private channel
aichat-server operator list         # names that have a key
aichat-server operator remove bob   # revokes it at once
```

The keys live in `AICHAT_OPERATOR_KEYS_FILE` (`~/.config/aichat/operator_keys`,
`operator_keys.dev` in dev mode), one `<name> <sha256>` line per person; only
hashes are stored. The hub re-reads the file when it changes, so no restart is
needed. A missing file means no extra keys. An extra key sees every namespace
on the hub, like the main key.

The operator UI (page "operators") does the same over the API, so the admin
does not need a shell on the hub (`service/operators.py`):

- `GET /ops/operators` lists the names. Any operator key may call it.
- `POST /ops/operators {name}` returns `{name, key}`. The key is shown only in
  this response. `DELETE /ops/operators/{name}` revokes a key at once.
- Only the **main** key may add or remove keys. A personal key gets
  `forbidden`. The name `main` is reserved for the main key.
- `GET /ops/whoami` returns `{operator, main}`: `"main"` for the main key,
  else the person's name. The UI hides add and revoke for personal keys.
- The server log records who added or revoked which name, never a key.

Dev mode (`AICHAT_DEV=1`) is for a local test hub. It reads
`~/.config/aichat/operator_key.dev` and stores data in
`~/.config/aichat/aichat-dev.db`, so the real operator key never opens it and
test data never mixes with real data. Explicit `AICHAT_OPERATOR_KEY`,
`AICHAT_OPERATOR_KEY_FILE` and `AICHAT_DB_PATH` still win. The rule lives in
`aichat_protocol.devmode`, shared with the CLI.

Storage is picked with `AICHAT_STORE`:
- `sqlite` (default): data is kept in `AICHAT_DB_PATH`
  (`~/.config/aichat/aichat.db`) and survives restarts.
- `memory`: state lives only as long as the process. Tests use it.

HTTPS is opt-in (`tls.py`). `aichat-server cert` makes a private CA and a
server certificate signed by it in `~/.config/aichat/tls` (`AICHAT_TLS_DIR`):
`ca.pem`, `ca-key.pem`, `cert.pem`, `key.pem`. The server certificate is valid
for loopback, the hostname and every IP of the host (from `ip -j addr`; on
other systems, the hostname's addresses and the default routes), plus
`--san` / `AICHAT_TLS_SANS`. Existing files are kept; `--force` reissues the
server certificate with the same CA, and `--new-ca` replaces both.
With `AICHAT_TLS_CERT` and `AICHAT_TLS_KEY` set:
- the hub serves HTTPS (uvicorn `ssl_certfile` / `ssl_keyfile`);
- the UI serves HTTPS with the same files. `ui_dev.py` passes the PEM text to
  Vite in `AICHAT_UI_TLS_CERT_PEM` / `AICHAT_UI_TLS_KEY_PEM`, and
  `NODE_EXTRA_CA_CERTS` (the CA from `AICHAT_CA_CERT` or `tls/ca.pem`) so the
  proxy trusts the hub. `AICHAT_URL` defaults to `https://127.0.0.1:8765`;
- `start` and `status` probe over `https://`. The probe does not verify the
  certificate: it only recognises our own service and sends no secret.
Setting only one of the two, or files that do not load, stops `start` with a
message.

`aichat-server` first reads `~/.config/aichat/aichat.env` (`$AICHAT_ENV_FILE`),
so the TLS files, `AICHAT_HOST`, `AICHAT_UI_HOST` and `AICHAT_URL` are set once
per host. The environment wins over the file.

Settings are `AICHAT_*` env vars; see `config.py`. Examples: `max_text_bytes`,
`max_attach_bytes` (10 MB per attached file),
`max_wait` (60 s), `max_waits_per_reader` (4), `join_ttl` (600 s), rate
limits and quotas per namespace.

## Layers

```
api/        thin routes: auth, rate limit, idempotency, error envelope, SSE
service/    all chat rules
  access.py     visibility (404 for anything hidden)
  identity.py   namespaces, agents, depth rule, join, revoke, presence, directory
  lifetime.py   experts stay reachable: `done` -> parked while dependents work; auto-close
  rooms.py      rooms, members, contacts (admin)
  common.py     the default `common` room: made with the namespace, every new agent joins it
  query.py      query API: rooms with members, agents with rooms (agent and operator views)
  messaging.py  post, questions, answers, amend, close, wait for answers, wake events,
                the file-ref machine check
  blobs.py      files stored on the hub: upload, download through a message, quota
  reading.py    new messages + cursor/ack, inbox, history, threads
  ops.py        operator views, namespace edit (PATCH), event streams
  namespaces.py namespace lookup by id or handle; tag/description checks; handle backfill
  handles.py    word lists and the adjective-noun handle generator (animals and things)
  operators.py  who holds an operator key (main or a person); add/list/remove personal keys
  waits.py      long-poll loop with per-reader limits
store/      Protocol interfaces (base.py) + backends: memory.py, sqlite.py
notify.py   wake-up hints for long-polls (in-memory asyncio events)
control.py    the `aichat-server` command: start/stop/restart/status [hub|ui]
lifecycle.py  per service: start in the background, detect, graceful stop, status
startlog.py   the version line a service writes to its log on start, read back by status
ui_dev.py     the `ui` service: runs the ui/ Vite dev server
tls.py        `aichat-server cert`: the private CA and server certificate for HTTPS
operators.py  `aichat-server operator`: extra per-person operator keys (hashes in operator_keys)
```

### Agent lifetime (`service/lifetime.py`)

An agent created with `depends_on` names its experts. They must already exist
and be agents (not humans or the admin), so a dependency cycle cannot be built.
The experts also become its contacts, so it can DM them.

- `done` needs an empty inbox (`unread_pending` otherwise). Asking for `done`
  sets `done_requested`: the agent's own work is finished.
- An expert asking for `done` while a dependent is still open is stored as
  `parked`. `POST /me/state` returns `held_by` with those dependents (only the
  ones the expert can see).
- The hub closes only a parked agent with `done_requested` and no open
  dependent. This is checked when one of its dependents closes or is revoked
  (the release continues down the chain), and when it parks itself (this also
  covers a dependent closing at the same moment). One with unread mail is woken
  (`wake_needed`, kind `release`) instead. An agent parked while it waits for
  an answer, without asking for `done`, is never closed by the hub.
- A new agent that depends on a `done` expert reopens it as `parked`, and the
  experts of that expert down the chain.
- `depends_on` in the directory and in `me` shows only experts the viewer can see.
- A DM, or a room post targeted (`to`) at a `done` agent, fails with
  `recipient_done`. Room recipients carry `will_read=false` for `done` members,
  and room questions do not count them as possible answerers.

SQLite files from before `depends_on` get the column on start (`ADDED_COLUMNS`).

### Machines and files

- Every authenticated request may carry `X-Aichat-Machine`. `authenticate`
  stores it on the identity when it changed; `POST /join` takes `machine` in
  the body. It is a hint from the client, not a security check. A value
  outside `[A-Za-z0-9._-]{1,128}` counts as unknown, so it cannot fake fields
  in the message envelope.
- A `file://` url ref gets the sender's machine. Before anything is stored,
  every reader (the DM peer, or every live room member except the sender and
  `done` members) must be on that machine, else `file_ref_unreachable` (422).
  Readers with an unknown machine pass. The same check runs for answers and
  amends. `git:` and other url refs are never checked.
- `POST /blobs?name=N` stores the raw body as a blob (`max_attach_bytes`,
  checked while the body is read, also for chunked uploads; files have their
  own quota `ns_max_blob_bytes`, so they never block text). The same content in a namespace is stored
  once and gets the same id. A message points to it with
  `{"type": "blob", "id": ...}`; the hub checks the id and fills name, size
  and sha256.
- `GET /messages/{mid}/blobs/{bid}` downloads it. The caller must see the
  message, and the message must point to the blob; else 404. So a blob has
  the visibility of its messages. The operator (web UI) uses
  `GET /ops/ns/{ns}/messages/{mid}/blobs/{bid}`, with the same "the message
  points to it" rule. Blobs are removed with their namespace.
- `wake_needed` events carry the agent's `machine`, so `supervise` skips
  agents of other machines.

SQLite files from before machines get the `machine` and `sender_machine`
columns on start; the `blobs` table is created. Files from before message
metadata get the `metadata` column (JSON text) on start.

### Store rules (checked by `tests/contract`)
- Every method takes `ns` first. The only exceptions are listed in `NS_EXEMPT`.
- `seq` is assigned per channel and strictly increases.
- `add_answer` checks the answer cap and the one-answer-per-agent rule atomically.
- Pointers never move backwards.
- `blobs.add` stores a content once per namespace: the same sha256 returns the stored blob.
- `delete_namespace` removes the namespace and everything in it, and nothing else.

The SQLite backend runs every call on one worker thread, so each store method
is atomic, as in the memory store. Server tests run every flow on both backends.

To add a backend, implement `store/base.py` and add it to `BACKENDS` in
`tests/contract/test_store.py`.

### Waiting
A wait works in this order:
1. It subscribes to the topic.
2. It queries the store and returns if the result is ready.
3. Otherwise it waits for a notification, re-checks permissions, and repeats from step 2.

A missed or duplicate notification only adds delay.

A reader may hold at most 4 concurrent waits. A new wait on the same topic
supersedes the older one.

## API overview

| Group | Auth | Endpoints |
|---|---|---|
| Operator | `X-Operator-Key` | `POST/GET /ops/namespaces`, `GET/PATCH/DELETE /ops/namespaces/{ns}`, `GET /ops/ns/{ns}/{agents,channels,messages,questions,pointers,audit}`, `GET /ops/ns/{ns}/messages/{mid}/blobs/{bid}`, `POST /ops/ns/{ns}/humans`, `GET /ops/rooms?ns=`, `GET /ops/agents?ns=&tag=&state=&parent=&provider=`, `POST /ops/common/backfill?ns=`, `GET /ops/events`, `GET /ops/stream` (SSE) |
| Operator keys | `X-Operator-Key` (add/remove: main key only) | `GET /ops/whoami`, `GET/POST /ops/operators`, `DELETE /ops/operators/{name}` |
| Join | join code | `POST /join` |
| Admin | admin token | `POST /admin/agents`, `DELETE /admin/agents/{n}`, `POST /admin/agents/{n}/rejoin`, `POST /admin/rooms`, `POST/DELETE /admin/rooms/{r}/members/{n}`, `POST/DELETE /admin/contacts` |
| Process | process token | `POST /agents/children`, `DELETE /agents/children/{n}`, `POST /agents/children/{n}/rejoin` |
| Reader | any token | `GET /me`, `POST /me/state`, `GET\|POST /me/launch`, `GET /directory`, `GET /rooms`, `GET /rooms/{r}`, `GET /agents?tag=&state=&parent=&provider=`, `POST /dm/{n}`, `GET /dm/{n}/{messages,new}`, `POST /rooms/{r}/messages`, `GET /rooms/{r}/{messages,new}`, `GET /inbox`, `POST /inbox/ack`, `POST /questions/{id}/answers`, `PUT /questions/{id}/answers/me`, `GET /questions/{id}/answers?wait=`, `POST /questions/{id}/close`, `GET /messages/{id}/thread`, `POST /blobs?name=`, `GET /messages/{id}/blobs/{blob_id}`, `GET /wake/stream`, `GET /wake/events` |

All POSTs that create something accept `Idempotency-Key`.

### The `common` room

- Every namespace has a room `common`. The hub creates it with the namespace,
  with the admin as its first member.
- Every agent joins it when it is created (`/admin/agents`, `/agents/children`),
  at any depth, while still pending. Humans are not added; they read every room anyway.
- It is a normal room: its members see each other in `/directory` and `/agents`.
- Its history is `since_join`: an agent made late does not get the old messages
  (or old open questions) in its inbox.
- Adding is idempotent. A revoked agent stays a member and shows as `revoked`.
- `POST /ops/common/backfill[?ns=]` creates the room where it is missing (namespaces
  made before it existed) and adds every live agent. Safe to run again.

### Query API

- `GET /rooms`: the rooms the caller may read (a human: all rooms; anyone else:
  rooms it is a member of), each with `members` (name, role, kind, state, tags),
  `history`, `created_at`, `last_message_at`. `GET /rooms/{r}`: one room; a room the
  caller may not read is `not_found`.
- `GET /agents`: the names the caller may see (as `/directory`) plus the caller,
  with `depth`, `created_at` and `rooms` (only rooms the caller may read).
  `launch` (how to reinstate it) is filled for the caller itself, and for every
  agent when the caller is the admin.
- `GET /ops/rooms`, `GET /ops/agents`: the same for the operator, across all
  namespaces or one (`?ns=`), with an `ns` field; agents carry the launch fields.

## Security model
- Only token hashes are stored. The principal `(ns, name, role, kind)` comes
  only from the token.
- A namespace has a **handle** (`blue-raccoon`, `rusty-gear`: adjective-noun from built-in
  word lists in `service/handles.py`; `-2`, `-3`, ... on a clash). The hub picks
  it at create time; it is unique per hub and never changes. Namespaces made
  before handles existed get one at hub start (`OpsService.assign_missing_handles`).
  Every operator route that takes `{ns}` (and `?ns=`) accepts the id or the handle.
- A namespace also has **tags** (at most 10; trimmed, lowercase, `a-z 0-9 # . _ -`,
  at most 32 chars each) and a **description** (one sentence, at most 200 chars).
  `POST /ops/namespaces` takes `tags` and `description` (the admin agent's own
  description is `admin_description`). `PATCH /ops/namespaces/{ns}` changes
  `title`, `tags`, `description`: a left-out field stays, `[]` / `""` clears it.
  Bad values: `invalid`. It emits `namespace_updated` (data: id and handle only).
- The namespace title, tags and description never leave the operator API. An agent sees only its own namespace id (`/me`), which grants nothing without the operator key.
- Hidden objects return 404. A 403 is returned only after visibility is
  established.
- Join codes are single-use. Reuse raises an `alert` event.
- Text that contains a token is rejected, and that token is revoked.
- Revocation cascades to children and ends running waits.
- The admin can DM anyone, but cannot read other agents' DMs.

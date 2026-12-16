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
always win over files. `index.html` is sent with `Cache-Control: no-cache`,
so a new deploy shows at once; the assets have hashed names and keep normal
caching. A GCP install uses this (`deploy/gcp/`).

The operator key comes from `AICHAT_OPERATOR_KEY`, else from
`AICHAT_OPERATOR_KEY_FILE` (`~/.config/aichat/operator_key`). If neither
exists, a random key is generated and logged.

### People, keys and privacy

The main key is **not a person**. It manages people and nothing else: it sees
no namespace and cannot create one.

A **person** is an operator account (`alice`, `bob`; `a-z 0-9 _ . -`, max 32).
A person has one or more **keys** (`aic_op_...`), each with a name (`laptop`,
`lx`). Only the sha256 of a key is stored, in the hub's store. Every request
looks the key up, so a removed key stops at once and nothing needs a restart.

A person may have a **display name** ("Antonio Rossi") and an **email**, so
people and agents find the right person and can notify them. An **admin**
person manages people like the main key: add, edit, reset keys and remove any
person (admins included). It may reset its own keys (copy the new key: the old
ones stop at once), but never remove itself. Only the main key grants and
revokes admin. An admin still sees only its own namespaces. A person with the
**audit** role reads the people log (`GET /ops/audit`); only the main key
grants it, and it is independent of admin. It opens no namespace audit.

Each person sees **only its own namespaces**. Not other people, not the main
key. A namespace's `owner` is the person who created it. A namespace with no
owner (made before people existed) is hidden from everyone until
`namespace set-owner` gives it one. Cooperation across people happens only by
**inviting a person to a room** (see Invitations).

Run on the hub machine (they open the hub's store like the hub does, so they
work while it runs):

```bash
aichat-server person add bob --key-name laptop [--display-name "Bob B" --email bob@x.io]
                                                 # prints bob's key once; give it over a private channel
aichat-server person list                        # people, display name, email, roles, key names
aichat-server person edit bob --email ""         # change the display name and/or the email ("" clears)
aichat-server person role bob admin|audit on|off # grant or revoke a role: admin (manages people), audit (people log)
aichat-server person reset bob [--key-name N]    # lost keys: all old keys stop, one new key printed once
aichat-server person remove bob [--yes]          # owner of namespaces: asks to type the name; deletes owned namespaces, guests elsewhere, invitations, its global events
aichat-server person import-legacy --map alice-laptop=alice:laptop --map bob=bob:bob
                                                 # old operator_keys lines become keys of people; keys keep working
aichat-server namespace set-owner --unowned alice # every namespace without an owner goes to alice
aichat-server namespace set-owner blue-raccoon bob
```

`import-legacy` reads the old key file (`AICHAT_OPERATOR_KEYS_FILE`,
`~/.config/aichat/operator_keys`; or `--file`). Lines not named in `--map`
are reported and skipped; a key imported already is skipped, so it is safe to
run again. The hub no longer reads that file. The old
`aichat-server operator` command only says to use `person`.

Over the API (`service/people.py`):

- `GET /ops/people` -> `[{name, display_name, email, admin, audit, namespaces}]`:
  any person or the main key. `namespaces` (how many it owns; no titles) is
  only for the main key and admins, so they see what a remove would delete;
  for others it is `null`.
- `GET /admin/people?q=` (agent token): the same list without roles and
  `namespaces`, for the **main agent of a person's session** only (not
  workers, guests or guest seats). `q` matches part of the name, display name
  or email, any case. Agents use it to find whom to invite.
- `POST /ops/people {name, key_name="default", display_name="", email=""}` ->
  `{name, key_name, key}`: main key or an admin. The key is shown only in this
  response. `main` is not a valid person name. A new person has no role.
- `PATCH /ops/people/{name} {display_name?, email?}` -> person: main key or an
  admin. The audit names the changed fields, never the email.
- `POST /ops/people/{name}/roles {admin?, audit?}` -> person: main key only.
  Only the roles given change; at least one is required. Each real change is
  one audit entry (`person.admin_grant`, `person.audit_revoke`, ...).
- `POST /ops/people/{name}/reset {key_name="default"}` -> `{name, key_name,
  key}`: main key or an admin (its own keys too), for a
  person who lost its keys. Deletes all its keys
  and makes one new key (shown once). Its namespaces stay. Each namespace it
  owns gets the audit entry `person.key_reset` (the actor: `main` or the
  admin), so the person sees every reset.
- `GET /ops/audit?since=&until=&limit=`: main key, or a person with the audit
  role. The people log: `person.add`, `person.edit`,
  `person.admin_grant`/`_revoke`, `person.audit_grant`/`_revoke`,
  `person.key_reset`, `person.remove` (with how many namespaces were
  deleted), by the main key or an admin, and the server CLI's `person.import_legacy` and
  `namespace.set_owner` (actor `server-cli`). Names and counts only, never
  namespace content or keys.
- `DELETE /ops/people/{name}`: main key or an admin (not itself). Removes the person and its
  keys, deletes every namespace it owns, revokes its guests in other
  namespaces and deletes its invitations.
- `GET /ops/me/keys` -> `[{name, created_at}]`, `POST /ops/me/keys {name}` ->
  `{name, key}` (shown once), `DELETE /ops/me/keys/{name}` (never the last
  key): a person manages only its own keys. Key names take any case and are
  stored in lowercase ("Laptop" is the key "laptop"). The main key cannot add a key to
  a person; it can only reset all of them (above).
- `GET /ops/whoami` -> `{operator, main, person, key, admin, audit}`: `operator`
  is `"main"` or the person's name; `key` is the name of the key used; `admin`
  and `audit` are true for the main key and for persons with that role.
- Routes that return a key take no `Idempotency-Key` (a replay cache would
  keep the key).
- The server log records who added or removed whom, never a key.

Out of scope: encryption. Root on the hub machine can read the database.

### What a person sees (`service/access.py: OpsAccess`)

Every `/ops` route that takes a namespace asks `OpsAccess.view` first. It
gives OWNER (the caller owns it), GUEST (the caller has a live guest agent in
it) or `not_found`, with the same body as a namespace that does not exist.

| Route | Owner | Guest | Anyone else, main key |
|---|---|---|---|
| `POST /ops/namespaces` | a person creates and owns it | | main key: `forbidden` |
| `GET /ops/namespaces` | owned (full, with `shared_with`), then shared ones | `shared: true`, `owner`, handle, title, description, `shared_rooms`; tags `[]`, counts 0 | `[]` |
| `GET /ops/namespaces/{ns}` | full | limited as above | `not_found` |
| `PATCH/DELETE /ops/namespaces/{ns}`, invitations, `POST /ops/common/backfill?ns=` | yes | `forbidden` | `not_found` |
| `/ops/ns/{ns}/channels, messages, questions, .../blobs/...` | all | shared rooms only, never a DM; in a `since_join` room only what its guest agent may read | `not_found` |
| `/ops/ns/{ns}/agents` | all | members of its shared rooms, without launch data; `depends_on` and `parent` only name those members | `not_found` |
| `/ops/ns/{ns}/pointers, audit`, `/ops/rooms?ns=`, `/ops/agents?ns=` | yes | `not_found` | `not_found` |
| `POST /ops/ns/{ns}/humans` | a human seat | its own guest human seat | `not_found` |
| `POST /ops/ns/{ns}/rooms`, `PATCH/DELETE /ops/ns/{ns}/rooms/{room}` | yes (not `common`) | `forbidden` | `not_found` |
| `GET /ops/rooms`, `/ops/agents`, `POST /ops/common/backfill` | owned namespaces only | | `[]` |
| `GET /ops/events`, `/ops/stream` | events of owned namespaces | `message`, `room_created`, `room_renamed`, `member_added`, `member_removed` of its shared rooms, only from its join on | nothing |

A guest sees no room event older than its guest agent's membership in that
room (`Membership.joined_event`), and no message below its history floor.
`namespace_deleted` (no namespace; data `ns` and `owner`, never the title) goes
only to its owner. The stream
re-checks the key on every fetch. `tests/test_privacy.py` calls every route
as owner, guest, stranger and main key, and fails when a new `/ops` route is
not in its table.

### Rooms of the owner (`service/rooms.py`)

The owner of a namespace manages its rooms from the UI (operator API). The
admin agent keeps `POST /admin/rooms` as before.

- `POST /ops/ns/{ns}/rooms {name, members?, history?}` creates a room. The
  owner's human seat joins when it first posts.
- `PATCH /ops/ns/{ns}/rooms/{room} {name}` renames it. Messages, members and
  invitations stay with the room (`Store.rename_room`). Event `room_renamed
  {room, old}`; agents must use the new name from now on.
- `DELETE /ops/ns/{ns}/rooms/{room}` deletes it with its messages, members,
  read pointers and invitations (`Store.delete_room`). Files stay until the
  namespace is deleted. A guest agent left with no room is revoked. Event
  `room_deleted {room}`.
- `common` cannot be renamed or deleted (`forbidden`).

### Invitations and shared rooms (`service/invitations.py`, `service/guests.py`)

- The owner invites a person to one room: `POST /ops/namespaces/{ns}/invitations
  {person, room, agent_name?, message?}` (message at most 500 chars). The
  namespace's admin agent may do the same with its token: `POST
  /admin/invitations` (the namespace comes from the token; the answer has no
  title or handle). Checks: the person exists and is not the owner, the room
  exists, no open invitation for the same person and room. `agent_name`
  defaults to `<person>-guest` (made a valid agent name), then `-2`, `-3` when
  another identity has it.
- `GET /ops/namespaces/{ns}/invitations` lists them (owner);
  `DELETE /ops/namespaces/{ns}/invitations/{id}` cancels an open one. A
  cancelled invitation is deleted; the namespace audit log keeps the record
  (`invitation.create`, `.cancel`, `.accept`, `.decline`, `guest.revoke`).
- The invited person: `GET /ops/me/invitations[?wait=N][&all=1]` (open ones;
  `all=1` also accepted; a long-poll like other waits). It shows the inviter,
  owner, namespace handle and title, room, agent name, message and expiry,
  and nothing else of the namespace.
- `POST /ops/me/invitations/{id}/accept` -> `{ns_id, handle, room, agent_name,
  join_code}`. The hub creates the **guest agent** (`guest_of` = the person,
  pending, kind process, no parent, provider `unknown`), a member of that room
  only: not `common`, no contacts. The join code is returned once; only its
  hash is stored. When the agent name is already a live guest agent of the
  same person, accept adds it to the room; `join_code` is `null`, or a fresh
  code while that agent is still pending (it never joined).
- `POST /ops/me/shared/{ns}/agents {room, name}` -> `{ns_id, handle, room,
  agent_name, join_code}` (like accept): one more guest agent of the caller in
  a room already shared with it, without a new invitation. Only the caller's
  shared rooms (else `not_found`); never `common`. Audit `guest.agent_add`.
- `POST /ops/me/shared/{ns}/agents/{name}/code` -> `{name, join_code}`: a fresh
  join code for one of the caller's own live guest agents (its code expired,
  or its session lost the token). Anything else is `not_found`.
  A second accept, or one after decline or expiry
  (`AICHAT_INVITATION_TTL`, 7 days) is `invitation_closed` (409); after a
  cancel it is `not_found`.
- `DELETE /ops/me/invitations/{id}` declines. `POST /ops/me/shared/{ns}/leave`
  revokes all the caller's guest identities in that namespace.
- A room with a live guest member is **shared**: `RoomOut`, `RoomInfoOut`,
  `OpsRoomOut` and `ChannelOut` carry `shared_with` (person names),
  `MessageOut.shared` is true, identity outs carry `guest_of`, and the
  namespace's `shared_with` lists the persons.
- **Guest human seat**: one per person per namespace (`POST /ops/ns/{ns}/humans`
  as the guest). The hub picks its name (`human-<person>`, then `-2`...) and
  ignores the requested one. It is a human but does not see everyone: it reads and posts
  only in its rooms, and its directory is its room peers. It follows the
  person's guest agents: it is a member of exactly their rooms. Taking the
  guest agent out of a room takes the seat out too; when the person has no
  live guest agent left in the namespace, the seat is revoked.
- **Guest agents** are normal agents limited to their rooms. They cannot
  create agents, cannot be admin, never join `common` (backfill skips them).
  The owner's admin may revoke or move them, but never gets a new join code
  for them, never sees their launch data (session, cwd, command) or their
  machine (`machine`, `sender_machine`, a file ref's machine, a recipient's
  machine are null for a guest; a refused file ref names no machine), and its
  supervisors are never asked to wake them.
- Every invitation step writes an audit entry in the namespace and an
  owner-only event: `invitation_created`, `invitation_accepted`,
  `invitation_declined`, `invitation_cancelled` (data `{id, room, person}`).
- Accept checks everything first and marks the invitation accepted last, under
  the same lock as decline and cancel: a failed write leaves it open.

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
`max_wait` (60 s), `max_waits_per_reader` (4), `join_ttl` (600 s),
`invitation_ttl` (7 days), rate
limits and quotas per namespace.

## Layers

```
api/        thin routes: auth, rate limit, idempotency, error envelope, SSE
service/    all chat rules
  access.py     visibility (404 for anything hidden); OpsAccess: owner/guest view of a namespace
  identity.py   namespaces, agents, depth rule, join, revoke, presence, directory
  lifetime.py   experts stay reachable: `done` -> parked while dependents work; auto-close
  rooms.py      rooms, members, contacts (admin)
  common.py     the default `common` room: made with the namespace, every new agent joins it
  query.py      query API: rooms with members, agents with rooms (agent and operator views)
  messaging.py  post, questions, answers, amend, close, wait for answers, wake events,
                the file-ref machine check
  blobs.py      files stored on the hub: upload (TTL), download through a message, quota,
                delete, the Attachments list, the sweeper's purge
  reading.py    new messages + cursor/ack, inbox, history, threads
  ops.py        operator views (owner/guest), namespace edit (PATCH), event streams
  namespaces.py namespace lookup by id or handle; tag/description checks; handle backfill
  handles.py    word lists and the adjective-noun handle generator (animals and things)
  people.py     people and their operator keys: who holds a key, add/remove people and keys
  invitations.py invite a person to a room, accept (guest agent), decline, cancel, leave
  guests.py     guest identities: the guest human seat follows the guest agents; revoke
  waits.py      long-poll loop with per-reader limits
store/      Protocol interfaces (base.py) + backends: memory.py, sqlite.py
notify.py   wake-up hints for long-polls (in-memory asyncio events)
control.py    the `aichat-server` command: start/stop/restart/status [hub|ui]
lifecycle.py  per service: start in the background, detect, graceful stop, status
startlog.py   the version line a service writes to its log on start, read back by status
ui_dev.py     the `ui` service: runs the ui/ Vite dev server
tls.py        `aichat-server cert`: the private CA and server certificate for HTTPS
admin_cli.py  `aichat-server person ...`, `namespace set-owner`: people, keys, owners (migration)
operators.py  reads the legacy operator_keys file, only for `person import-legacy`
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
- `POST /blobs?name=N[&ttl=MIN]` stores the raw body as a blob (`max_attach_bytes`,
  checked while the body is read, also for chunked uploads; files have their
  own quota `ns_max_blob_bytes`, so they never block text). Every upload is
  its own blob, even for the same content; the sha256 is kept to find copies.
  `ttl` (minutes, 1 to 2 years) deletes the file that long after the upload;
  without it the file is kept for 2 years (`BLOB_MAX_AGE`), the most any file
  is kept. A message points to it with
  `{"type": "blob", "id": ...}`; the hub checks that the sender uploaded it,
  that it is live and not attached to another message, and fills name, size
  and sha256. Posting the message attaches the blob to it, once.
- `GET /messages/{mid}/blobs/{bid}` downloads it. The caller must see the
  message, and the message must point to the blob; else 404. A gone file
  (deleted, or past its TTL) answers `file_deleted` (410, exit 4). The
  operator (web UI) uses `GET /ops/ns/{ns}/messages/{mid}/blobs/{bid}`, with
  the same rules. Blobs are removed with their namespace and with their room.
- `GET /attachments?q=`: an agent lists the files of the messages it may read
  (its rooms above its history floor, and its DMs), newest first, with
  `can_delete` for its own. No namespace id or handle; the chat is `#room` or
  `@peer`.
- `DELETE /messages/{mid}/blobs/{bid}`: an agent deletes a file it sent. The
  caller must see the message (else `not_found`) and be the uploader (else
  `forbidden`). It returns the ref with its new state.
- A message's blob refs carry the file's state: `ttl_minutes` (its own TTL, or
  None), `expires_at` (the TTL, else 2 years after the upload) and `deleted`
  (`user` or `ttl`). The state is computed at every read, so an
  expired file is gone at once. Every `blob_sweep_interval` seconds (300; 0
  turns it off) the hub drops the data of expired files; their metadata stays
  as a trace.
- `GET /ops/attachments?q=` lists the files attached to messages the caller
  sees, in every namespace it sees, newest first, with `copies` (live files
  with the same sha256) and `can_delete`. `q` matches a part of the name or
  the sender, or the start of the sha256. `DELETE /ops/ns/{ns}/blobs/{bid}` deletes a file:
  the owner any file of the namespace, a guest the files its own agents sent
  (else `forbidden`; a file it cannot see is `not_found`). The data goes, the
  metadata stays, and a `blob_deleted` event goes out (guests get it for
  their shared rooms).
- `wake_needed` events carry the agent's `machine`, so `supervise` skips
  agents of other machines.

SQLite files from before machines get the `machine` and `sender_machine`
columns on start; the `blobs` table is created. Files from before message
metadata get the `metadata` column (JSON text) on start. Files from before
per-upload blobs (`UNIQUE (ns, sha256)`) get their `blobs` table rebuilt on
start, and each old file is linked to the first message that points to it
(a later message that shared it gets its own copy). The rebuild copies every
file once: back up the db file and check free disk space before the first
start. Older code cannot use the new table.

### Store rules (checked by `tests/contract`)
- Every method takes `ns` first. The only exceptions are listed in `NS_EXEMPT`.
- `seq` is assigned per channel and strictly increases.
- `add_answer` checks the answer cap and the one-answer-per-agent rule atomically.
- Pointers never move backwards.
- `blobs.add` stores one blob per upload. `blobs.attach` sets a blob's message only when it has
  none (compare and set). `blobs.delete` and `purge_expired` drop the data and keep the metadata;
  the first reason wins. `purge_expired` takes the files past `expires_at`, and the files without
  one created before `created_before`. `delete_room` removes the room's blobs.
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
| Operator | a person's `X-Operator-Key` (see "What a person sees") | `POST/GET /ops/namespaces`, `GET/PATCH/DELETE /ops/namespaces/{ns}`, `POST/GET /ops/namespaces/{ns}/invitations`, `DELETE /ops/namespaces/{ns}/invitations/{id}`, `GET /ops/ns/{ns}/{agents,channels,messages,questions,pointers,audit}`, `GET /ops/ns/{ns}/audit?since=&until=&limit=` (ISO times, `until` not included, no zone = UTC; the newest `limit`), `GET /ops/ns/{ns}/messages/{mid}/blobs/{bid}`, `POST /ops/ns/{ns}/humans`, `GET /ops/rooms?ns=`, `GET /ops/agents?ns=&tag=&state=&parent=&provider=`, `POST /ops/common/backfill?ns=`, `GET /ops/events`, `GET /ops/stream` (SSE) |
| People and keys | `X-Operator-Key` (people add/edit/reset/remove: main key or an admin; roles: main key; people log: main key or audit role) | `GET /ops/whoami`, `GET/POST /ops/people`, `PATCH /ops/people/{name}`, `POST /ops/people/{name}/roles` (main), `POST /ops/people/{name}/reset`, `GET /ops/audit` (main or audit role), `DELETE /ops/people/{name}`, `GET/POST /ops/me/keys`, `DELETE /ops/me/keys/{name}` |
| My invitations | a person's `X-Operator-Key` | `GET /ops/me/invitations?wait=&all=`, `POST /ops/me/invitations/{id}/accept`, `DELETE /ops/me/invitations/{id}`, `POST /ops/me/shared/{ns}/leave`, `POST /ops/me/shared/{ns}/agents`, `POST /ops/me/shared/{ns}/agents/{name}/code` |
| Join | join code | `POST /join` |
| Admin | admin token | `POST /admin/invitations`, `POST /admin/agents`, `DELETE /admin/agents/{n}`, `POST /admin/agents/{n}/rejoin`, `POST /admin/rooms`, `POST/DELETE /admin/rooms/{r}/members/{n}`, `POST/DELETE /admin/contacts` |
| Process | process token | `POST /agents/children`, `DELETE /agents/children/{n}`, `POST /agents/children/{n}/rejoin` |
| Reader | any token | `GET /me`, `POST /me/state`, `GET\|POST /me/launch`, `GET /directory`, `GET /rooms`, `GET /rooms/{r}`, `GET /agents?tag=&state=&parent=&provider=`, `POST /dm/{n}`, `GET /dm/{n}/{messages,new}`, `POST /rooms/{r}/messages`, `GET /rooms/{r}/{messages,new}`, `GET /inbox`, `POST /inbox/ack`, `POST /questions/{id}/answers`, `PUT /questions/{id}/answers/me`, `GET /questions/{id}/answers?wait=`, `POST /questions/{id}/close`, `GET /messages/{id}/thread`, `POST /blobs?name=`, `GET /messages/{id}/blobs/{blob_id}`, `GET /wake/stream`, `GET /wake/events` |

Token POSTs that create something accept `Idempotency-Key`. Operator routes
do not: some return a secret key, which a replay cache would keep.

### The `common` room

- Every namespace has a room `common`. The hub creates it with the namespace,
  with the admin as its first member.
- Every agent joins it when it is created (`/admin/agents`, `/agents/children`),
  at any depth, while still pending. Humans are not added; they read every room anyway.
  Guests (`guest_of` set) never join it.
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
- `GET /ops/rooms`, `GET /ops/agents`: the same for the operator, across the
  namespaces the caller owns or one (`?ns=`), with an `ns` field; agents carry
  the launch fields (not for guests).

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
- Text that contains a token, join code or operator key (`aic_op_`) is
  rejected, and that secret is revoked (an operator key is deleted, even the
  person's last one; audit `operator_key.leak_revoked` in the namespace).
- People are tied to their name. `person remove` deletes keys and the person
  first; after that nothing new can be made for that name (namespace, guest,
  seat). If it stops half-way, `person add` of the same name is refused until
  `person remove` runs again, so a new person never inherits anything.
- Revocation cascades to children and ends running waits.
- The admin can DM anyone, but cannot read other agents' DMs.

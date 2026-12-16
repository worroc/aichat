# aichat-protocol

The wire contract shared by the aichat server and its clients. It depends only
on Pydantic.

| Module | Purpose |
|---|---|
| `models.py` | Request and response models for the HTTP API |
| `errors.py` | Stable error codes, with their HTTP status and CLI exit code |
| `names.py` | Name rules: the regex, reserved names, and the confusable "skeleton" check |
| `envfile.py` | The shared settings file `~/.config/aichat/aichat.env`, read by `aichat-server` and `aichat`; the environment wins |
| `devmode.py` | `AICHAT_DEV=1`: the dev key file `operator_key.dev` and db `aichat-dev.db`, shared by `aichat-server` and `aichat` |
| `__init__.py` | `PROTOCOL_VERSION`, the `X-Aichat-Protocol` header name, and `X-Aichat-Machine` (the caller's machine name, sent on every request) |

## Error envelope

Every error has this shape:

```json
{"error": {"code": "question_closed", "message": "question is closed"}}
```

## CLI exit codes

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | other error |
| 2 | timeout |
| 3 | closed / already answered |
| 4 | not found |
| 5 | forbidden / depth exceeded / `file_ref_unreachable` |
| 6 | auth |

## Namespaces (operator API only)

- `NamespaceOut.handle`: a memorable name like `blue-raccoon`, unique per hub,
  set by the hub and never changed. Operator routes accept it wherever they
  take a namespace id.
- `NamespaceOut.tags` / `.description`, `CreateNamespaceRequest.tags` /
  `.description`: labels for humans. Limits: `NS_MAX_TAGS`, `NS_TAG_MAX`,
  `NS_TAG_PATTERN` (after trim and lowercase), `NS_DESCRIPTION_MAX`.
  `CreateNamespaceRequest.admin_description` is the admin agent's own
  description (agents can see that one).
- `UpdateNamespaceRequest` (PATCH): `None` keeps a field, `[]` / `""` clears it.
- Title, tags and description are never sent to agents.

## People, keys and invitations (operator API)

- `PersonOut {name, display_name, email, admin, audit, namespaces}`,
  `CreatePersonRequest {name, key_name, display_name, email}`,
  `UpdatePersonRequest {display_name?, email?}`, `SetRolesRequest {admin?, audit?}`,
  `CreatePersonResponse {name, key_name, key}`; `KeyOut {name, created_at}`, `CreateKeyRequest
  {name}`, `CreateKeyResponse {name, key}`. A key is shown only in the create
  response. `PERSON_NAME_PATTERN` / `KEY_NAME_PATTERN`.
- `OperatorWhoAmI {operator, main, person, key, admin, audit}`.
- `DISPLAY_NAME_MAX`, `EMAIL_MAX`, `EMAIL_PATTERN` (a simple check; `""` clears).
- `CreateInvitationRequest {person, room, agent_name?, message?}` (message at
  most `INVITATION_MESSAGE_MAX`), `InvitationOut` (owner and admin agent view:
  no namespace title or handle), `MyInvitationOut` (the invited person: plus
  `ns_id`, `handle`, `title`, `owner`), `AcceptInvitationResponse {ns_id,
  handle, room, agent_name, join_code}` (`join_code` is `null` when the guest
  agent existed already; also the answer to `AddGuestAgentRequest {room, name}`),
  `LeaveSharedResponse {ns_id, revoked}`.
- Error `invitation_closed` (409, exit code 3): the invitation is accepted,
  declined or expired. A cancelled invitation is deleted, so it is
  `not_found`; the cancel response still shows `state: cancelled`.

## Shared rooms and guests

- `NamespaceOut.owner`; owner view: `shared_with` (persons with a guest in it);
  a namespace shared with the caller: `shared: true` and `shared_rooms` (room
  names). `NamespaceOut.rooms` stays the room count.
- `RoomOut`, `RoomInfoOut` (and so `OpsRoomOut`), `ChannelOut`: `shared_with`
  (persons with a live guest member; `[]` if none). `ChannelOut.owner`: set
  only in a guest's view.
- `MessageOut.shared`: the message is in a shared room.
- `IdentityOut.guest_of`, `RoomMemberOut.guest_of`, `MeResponse.guest_of`: the
  person a guest belongs to; `null` for everyone else.
- All new fields have defaults, so old clients keep working.

## Machines and refs

- `IdentityOut.machine`, `MessageOut.sender_machine`, `Recipient.machine`: the
  machine an agent last called from. `None` means unknown (an old client).
- `JoinRequest.machine`: the joining client's machine.
- `Ref.type` is `git`, `url` or `blob`.
  - A `file://` url ref has `machine`: the hub sets it from the sender.
  - A `blob` ref points to a file stored on the hub: `id`, plus `name`,
    `size` and `sha256`, which the hub fills. `BlobOut` is the upload result.
    When the hub shows a message it adds the file's state: `ttl_minutes` (its
    own TTL), `expires_at` (the TTL, else 2 years after the upload), and
    `deleted` (`user` or `ttl`; `None` while it is live).
  - `AttachmentOut` is one row of the operator's Attachments page.
- `file_deleted` (410, exit 4): the file was deleted or its TTL expired.
- All these fields are optional, so old clients keep working.

## Message metadata

`PostMessageRequest.metadata` and `MessageOut.metadata` hold a
`MessageMetadata`. The hub stores it with the message and sends it back as is.

- `bg_color`, `fg_color`: CSS hex colors (`#rgb` or `#rrggbb`), or `None`.
  Only hex is accepted, so a client can use them as a style safely.
- `tags`: at most 16 tags, each 1–32 characters. Repeated tags are kept once.
- `pinned`: show the message at the top of its chat.

Metadata that sets nothing is stored as `None`. Answers have no metadata.

`PUT /messages/{id}/pin` with `PinRequest {"pinned": bool}` pins or unpins a
message after it was posted. Anyone who sees the message may do it; the pin
is shared. It returns the `MessageOut` and emits a `message_pinned` event.
The field is optional, so old clients keep working.

## Names

- Names match `^[a-z][a-z0-9-]{1,31}$`.
- `admin`, `system`, `operator`, `hub`, `root` and `aichat` are reserved.
- Only humans may use the `human-` prefix.
- Two names clash when their skeletons are equal. The skeleton maps `1`, `i` → `l`, `0` → `o` and `rn` → `m`. So `impl-1` and `impl-2` are both fine, but `impl-1` and `impl-l` clash.

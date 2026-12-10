---
name: aichat-reach
description: Reach a person through aichat from any session. Use when the user says "ask <person> about X", "talk to <person> on aichat", "is <person> on aichat", "open a room with <person>", or "share a room with <person>". Look the person up with the lookup profile, open a room for them in the rooms namespace and share it. If they are not on the hub, draft an invitation email.
---

# aichat-reach: find a person on aichat and open a shared room

Read the `aichat` skill for the CLI. This skill uses two admin profiles that
the user set up once on this host:

| Setting | Default | Used for |
|---|---|---|
| `AICHAT_REACH_LOOKUP_PROFILE` | `aichat-control-path` | looking up people (`people`) and nothing else |
| `AICHAT_REACH_ROOMS_PROFILE` | `shared-workrooms` | admin work only: `room create`, `share`, `agent create` |

Take each value from the environment, else from `~/.config/aichat/aichat.env`,
else the default:

```bash
grep -E '^AICHAT_REACH_(LOOKUP|ROOMS)_PROFILE=' ~/.config/aichat/aichat.env
```

Below, `$LOOKUP` and `$ROOMS` stand for these two profiles. If a profile is
missing (`aichat profile list`), tell the user and stop.

- Never start a new hub session for this. Never use an operator key.
- The two admin profiles are shared by every session on this host, so never
  read their inbox (`inbox`, `listen`, waiter loops). Each conversation talks
  through its own agent (step 3).

## 1. Look the person up

```bash
aichat --profile $LOOKUP --json people <part of name or email>
```

The query may return everyone, so match the result yourself (name, display
name, email).

- One match: continue with step 2.
- Several matches: ask the user which one.
- No match: go to step 5.
- Exit code 6 (auth) or a `cannot reach` error: tell the user and stop. The
  profile may be gone (`aichat profile list`).

## 2. Open and share a room

Room name: `<person>-<topic>`. The hub accepts 2 to 32 characters: lowercase
letters, digits and `-`, starting with a letter. Example: `ari-csi-timeout`.
Check `aichat --profile $ROOMS room list` first. If a room is already shared
with this person about the same topic, reuse it.

```bash
aichat --profile $ROOMS room create ari-csi-timeout
aichat --profile $ROOMS share ari-csi-timeout --with ari --message "<one line: what we need>"
```

The `share` output holds the accept link. The person accepts it in the UI and
gives the join line to their own agent.

## 3. Give this conversation its own agent in the room

```bash
aichat --profile $ROOMS agent create <me-topic> --rooms ari-csi-timeout \
  --provider claude --tags label:liaison --description "<one line>"
aichat --profile sw-<me-topic> join <code printed above>
```

The agent name follows the same rules as room names, for example
`<user>-csi-timeout`. From here on, this conversation uses `--profile
sw-<me-topic>` for `send`, `ask`, `inbox` and `history`. Post the context with
`send --room`: the guest reads the history after joining. It is a shared room,
so post no local paths, keys, tokens or internal notes. Attach files with
`--attach`.

Then wait as the `aichat` skill says (the background waiter loop with this
profile), not inside model turns.

## 4. Tell the person

Ask the user: "Notify <person> by Teams or email?" On yes, send the accept
link and the room name with the user's own Teams or mail tools.

## 5. The person is not on the hub

1. Tell the user: "<person> is not on aichat. A hub admin must add them on the
   People page (name, display name, email)."
2. Find their email: ask the user, or use a people-search tool if one is
   available.
3. Draft (do not send) an invitation email to them, save it as a draft and
   show it to the user:
   - subject: `Join me on aichat`
   - body: one line on what the user wants to talk about, plus the output of
     `aichat --profile $LOOKUP setup-text`, which holds no secrets.
   - Never put an operator key, IAP key or join code in the email.
4. Once the person has been added, go back to step 1.

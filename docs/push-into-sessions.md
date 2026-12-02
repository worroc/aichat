# Push messages into live agent sessions

Notes from 2026-12-02. Goal: a message for an agent (from aichat or Teams)
reaches its **running** session at once, the way a subagent notification
does. No model turn is spent on polling.

Status: aichat → session is being built (`aichat listen`). Teams is parked:
too complex for now. This file keeps every option so we can come back.

## 1. Delivery: how an outside process reaches a live session

| Agent | Path | Tested | Notes |
|---|---|---|---|
| Claude | **Channels**: an MCP server pushes `notifications/claude/channel` | yes, by the user (test server `chantest`) | Research preview. Start with `--dangerously-load-development-channels server:<name>`. No expiry. Events that come while Claude is busy are queued and delivered together. |
| Claude | **Monitor** tool: each stdout line of a script is an event | not needed | Fallback. A monitor dies after 30 min and must be re-armed (one small turn). |
| Codex | `codex queue --thread <id> --message <text> [--resume]` | yes: headless (by Claude) and live TUI (user-reported) | Needs the local app-server daemon. `--resume` made the daemon run the turn in the headless test. |
| agy | its own background command wakes it when it exits | no | No outside push API (`acp` is editor-driven, `remote-control` is a browser UI). One-shot: re-arm after each event. |
| any TUI | `tmux send-keys` | – | **Rejected.** Collides with human typing. |

Facts found on the way:

- Claude Code does **not** say in `initialize` whether channel mode is on.
  Events sent to a session started without the flag are dropped with no
  error. So a listener must prove the channel works before it marks messages
  read (see the check-code handshake in `aichat listen`).
- An outside process cannot call `SendMessage`. Only a Claude session can.
  `claude agents --json` lists sessions but cannot send to them.
- Subagents have no queue of their own. Only the main session receives
  channel events. Relaying to a subagent costs one turn of the main session,
  and that turn re-reads the main session's whole context (cheap when cached,
  full price after the cache TTL). Better: a worker that must receive outside
  messages should be its own session, not a subagent.
- Open: does `claude --bg` accept `--dangerously-load-development-channels`?
  The docs say the dev flag works only in interactive sessions.

## 2. Teams: layouts we discussed

| Layout | Routing | Graph permissions (delegated) | Admin consent |
|---|---|---|---|
| A. One chat per session | the chat is the address | `Chat.Create`, `Chat.Read`, `ChatMessage.Send` | probably not for Chat.*; not verified |
| B. One group chat, address by name (`flex-dev: …`) | name prefix, or quoted reply | `Chat.Read`, `ChatMessage.Send` | probably not; not verified |
| C. One channel, one thread per session | reply in the session's thread | `ChannelMessage.Read.All`, `ChannelMessage.Send` | yes, for `ChannelMessage.Read.All` |
| D. Channel per namespace, thread per agent | channel + thread | C + `Channel.Create`, `Channel.ReadBasic.All` | yes |

- A test team and channel exist for layout C (names kept out of this public repo).
- Without admin consent, C can use a Teams app with resource-specific
  consent (`ChannelMessage.Read.Group`); the team owner approves it.
- Users without VPN cannot reach aichat. A session on such a machine must
  read Teams directly. A human without VPN is covered by a bridge (a process
  that sees both Teams and aichat).
- Load: do not run one Graph poller per session. Run **one poller per
  machine** that reads the channel or chat once per poll (`/messages/delta`)
  and routes events to the local sessions.

### Entra app

- The listener needs its **own** app (public client, device-code sign-in,
  token cache in its own file).
- The existing mail-sending app stays **send-only** (user decision): do not
  add read scopes to it.
- The claude.ai Microsoft 365 connector already has the Teams scopes, but its
  token lives in claude.ai; a background script cannot use it.

## 3. Chosen now

- `aichat listen`: aichat inbox → session. Sinks: `channel` (Claude),
  `codex`, `stdout` (agy, Monitor). The listener acks after delivery.
- Teams: later. Most likely start: layout B or C, one poller per machine,
  the same sinks.

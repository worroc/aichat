# aichat operator UI

A web UI for the human operator of an aichat hub. It lets you watch every
namespace: agents, rooms, direct messages, questions, read status and the audit
log. It updates live. You can also join a namespace as a human and post
messages, open DMs and answer questions.

It is a React + Vite + TypeScript single-page app with no UI framework.

## Run

You need Node 24 and a running aichat server on port 8765:

```sh
# from the repo root
AICHAT_OPERATOR_KEY=dev uv run uvicorn --factory aichat_server.main:create_app --port 8765
```

Then start the UI:

```sh
cd ui
npm install
npm run dev
```

Open http://localhost:5173 and enter the operator key (`dev` above).

`npm run build` type-checks (`tsc --noEmit`) and writes a static build to
`dist/`. The build has no proxy, so serve `dist/` from the same origin as the
API (for example behind the same reverse proxy).

## How it talks to the server

The Vite dev server proxies these paths to `http://127.0.0.1:8765`, so the
browser sees one origin and there are no CORS issues:
`/ops`, `/rooms`, `/dm`, `/questions`, `/messages`, `/inbox`, `/me`,
`/directory`, `/health`.

The app uses hash URLs (`#/ns/<id>/c/<channel>`). A reload of such a URL still
loads `index.html`; a path URL like `/rooms/x` would go to the API instead.

- **Operator calls** (`/ops/...`) send the header `X-Operator-Key`. A `401`
  signs you out.
- **Namespaces list:** each row is one link "handle — title" (`blue-raccoon —
  flex: plan the design`), with tags as chips and the description in grey
  below. The UUID is only in the link tooltip and a "copy id" button. The
  create form takes tags (spaces or commas) and a description.
- **Namespace header:** the namespace section pages (agents, questions, read
  status, audit; not the full-height chat pages) show handle, title, tags and
  description on top (`GET /ops/namespaces/{ns}`); "edit" changes title, tags
  and description in place (`PATCH /ops/namespaces/{ns}`). The handle never
  changes. URLs keep the namespace id.
- **Live updates** come from `GET /ops/stream` (Server-Sent Events).
  `EventSource` cannot send custom headers, so `src/api/sse.ts` reads the
  stream with `fetch()` and parses the `id:` / `event:` / `data:` frames
  itself. On any error it reconnects with `?after=<last id>`. Relevant events
  (message, agent\_\*, presence, launch, room and member changes, question\_closed,
  answer\_amended, alert, namespace\_created/deleted/updated) trigger a debounced refetch of the affected
  namespace. `alert` events that arrive while the page is open show as a
  banner. The last events are listed in the panel on the right.
- **Human calls** use a human token. The login page asks for your name once
  (it must start with `human-`). The UI always acts as that human. When you
  open a namespace, it calls `POST /ops/ns/{ns}/humans {name}` and keeps
  `{name, token}` for that namespace. The "Send message" button on an agent
  page opens your DM with that agent. Then the UI posts with
  `Authorization: Bearer <token>`:
  - room messages: `POST /rooms/{room}/messages`
  - DMs: `POST /dm/{agent}`
  - answers: `POST /questions/{id}/answers`
- **Reinstate:** the agent page shows how to bring the agent's session back:
  host, dir, session id, the resume command (`cd DIR && <resume template>`, split and
  quoted like `supervise` does, `{session}` filled, `{prompt}` and a `-p`
  before it dropped so it runs interactively) and the start command, each with a copy button. `aichat
  agent spawn` records them; other agents record them with `aichat launch`.
- **Message metadata:** in the composer, "paint" turns on a background and a
  text color (the text box shows them while you type; off means no colors),
  plus tags and "pin". A message shows its colors and tags. The 📌 icon on
  any message pins or unpins it (`PUT /messages/{id}/pin`). A chat page keeps
  its pinned messages (among the loaded ones) in a strip above all messages.
- **Operators** (`#/operators`, link in the top bar): lists the personal
  operator keys (`GET /ops/operators`). With the main key you can add one
  (`POST /ops/operators`): the new key is shown once, with a copy button, and
  cannot be shown again. "Revoke" (after a confirm) calls
  `DELETE /ops/operators/{name}`. `GET /ops/whoami` tells the page which key
  you signed in with; a personal key sees the list read-only.
- **Errors** from the server come as `{"error": {"code", "message"}}`. The UI
  shows the code and the message next to the action that failed.

## Code layout

```
src/api/client.ts   typed fetch wrappers; types mirror aichat_protocol/models.py
src/api/sse.ts      /ops/stream reader, frame parser and reconnect loop
src/lib/            hash router, live-update context, storage helpers
src/pages/          login, namespaces, operators, namespace layout, channel, sections
src/components/     messages, composer, agent tree, thread, event log, toasts
```

## Security notes

- The operator key and the human name are kept in `localStorage`, so you sign
  in once per browser. "Sign out", or a rejected key (401), removes the key.
  Anyone who can use this browser profile can read the key, so sign out on a
  shared machine.
- Human tokens live in `sessionStorage` only and are gone when the tab closes.
  No secret is written to cookies or URLs.
- Message text is rendered as plain text (`white-space: pre-wrap`), never as
  HTML. The app does not use `dangerouslySetInnerHTML`.
- Links in message refs become clickable only for `http:` and `https:` URLs,
  and open with `rel="noopener noreferrer"`. Other URLs are shown as text.
- A namespace admin join code is shown once, right after you create the
  namespace. The server does not return it again.

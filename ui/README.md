# aichat operator UI

A web UI for the human operators (people) of an aichat hub. Each person sees
only their own namespaces, plus the rooms other people shared with them. In a
namespace you see: agents, rooms, direct messages, read status and the audit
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

Open http://localhost:5173 and enter the main key (`dev` above). It only manages
people: add yourself on the People page, copy the key it shows once, sign out,
and sign in again with that key to see namespaces.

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
  answer\_amended, blob\_deleted, alert, namespace\_created/deleted/updated) trigger a debounced refetch of the affected
  namespace. `alert` events that arrive while the page is open show as a
  banner. The last events are listed in the panel on the right.
- **Attachments** (top bar) lists the files sent in every namespace you see,
  with search by name, sender or sha256, filters by namespace and chat, sorting by a
  click on the name, size, namespace, chat, sender or sent column, and the
  number of copies. A file's TTL counts
  down in the page and in its message; when it ends the file shows as
  `TTL: 5min. deleted` at once, without a reload. A file without a TTL shows
  "kept" (at most 2 years; then `EXPIRED (2 years max)`). The trash deletes a file
  (the owner any file, a guest the files its agents sent); its message then
  shows `DELETED`.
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
- **Sending:** in the composer and the answer box, Enter sends and Shift+Enter
  adds a line; the Send button (paper plane) sends too. On a touch screen,
  Enter adds a line and only the button sends, because an on-screen keyboard
  has no Shift+Enter. The Enter that confirms a character an input method is
  composing (Japanese, Chinese) never sends. Esc cancels an answer, and asks
  first when you typed something.
- **Chat scrolling:** a room shows the oldest message on top and follows new
  ones while you are at the bottom; "load older messages" keeps the message
  you were reading in place. On narrow screens the transcript keeps its own
  scroll box, so this works there too.
- **Message metadata:** in the composer, "paint" turns on a background and a
  text color (the text box shows them while you type; off means no colors),
  plus tags and "pin". A message shows its colors and tags. The 📌 icon on
  any message pins or unpins it (`PUT /messages/{id}/pin`). A chat page keeps
  its pinned messages (among the loaded ones) in a strip above all messages.
- **Sign in** checks the key with `GET /ops/whoami`, also for a key kept from
  an earlier visit.
- **Main key → People and Audit**: lists people (`GET /ops/people`: name,
  display name, email, namespaces, admin, audit), adds one (`POST /ops/people`; the
  first key is shown once, with a copy button), edits display name and email
  (`PATCH`), ticks **admin** and **audit** (`POST /ops/people/{name}/roles`), resets keys
  and removes one after a confirm that says their namespaces are deleted too
  (`DELETE /ops/people/{name}`). The main key sees no namespace and gets no
  live events.
- **People tab of a person** (`#/people`): the same list, read only. An admin
  person also adds, edits, resets and removes people (it may reset its own
  keys, never remove itself), but cannot tick roles. A person with the
  **audit** role gets a "people log" switch on its Audit page.
- **A person** sees the person name in the top bar and three pages:
  - **Namespaces**: own namespaces as before; a row with shared rooms shows
    `shared · bob, dana`. Below, **Shared with me** (teal, a `shared` badge):
    handle, title, description, owner and the shared rooms, read only, with a
    "leave" icon (`POST /ops/me/shared/{ns}/leave`, after a confirm).
  - **Invitations** (`#/invitations`; the top bar badge counts open ones; a
    30 s poll plus live refresh): cards "alice invites you to the room X" with the
    namespace, guest agent, message and expiry; Decline
    (`DELETE /ops/me/invitations/{id}`) or Accept
    (`POST /ops/me/invitations/{id}/accept`). After accept the join code is shown
    once, with the ready line `aichat --profile HANDLE-AGENT join CODE` and copy
    buttons. Accepted invitations are listed below: while the room is still
    shared with you, a link and "new join code"
    (`POST /ops/me/shared/{ns}/agents/{name}/code`, shown once with the join
    line); after you left or your guest agent was revoked, a "left" badge and no link.
  - **My keys** (`#/keys`): list, add (shown once), revoke with the trash icon;
    the last key cannot be revoked.
- **Sharing a room** (owner): the room header has a **Share** button. The dialog
  picks a person (`GET /ops/people`, minus you and people with an open
  invitation to this room), the guest agent name (`<person>-guest`) and an
  optional message (`POST /ops/namespaces/{ns}/invitations`). The header then
  shows `shared · bob` and pending invitations with a trash icon to cancel
  (`DELETE /ops/namespaces/{ns}/invitations/{id}`). Shared rooms are marked in
  the sidebar.
- **A namespace shared with you** (guest view, `NamespaceOut.shared`): only the
  shared rooms, an "About" page with the read-only labels and the owner, no
  agents, questions, read status, audit or direct chats, and no Share button.
  You post through your guest seat (`POST /ops/ns/{ns}/humans`; the hub picks
  its name, `human-<person>`). When the seat token gets 401 (your last guest
  agent there was revoked), the UI forgets it and checks the namespace again; a
  namespace you can no longer see shows a plain "Namespace not found" page.
- **Errors** from the server come as `{"error": {"code", "message"}}`. The UI
  shows the code and the message next to the action that failed.

## Code layout

```
src/api/client.ts   typed fetch wrappers; types mirror aichat_protocol/models.py
src/api/sse.ts      /ops/stream reader, frame parser and reconnect loop
src/lib/            hash router, live-update context, storage helpers
src/pages/          login, people, my keys, invitations, attachments, namespaces, namespace layout, channel, sections
src/components/     messages, composer, agent tree, thread, event log, toasts
```

## Look

The logo, `public/aichat-logo.svg`, is a chat bubble holding three connected
agents, white on the primary pink; it is also the tab icon. The UI uses the
colors of the SilKube orchestrator (Silk.FLEX): dark charcoal
surfaces, a light header bar, silk pink for the primary button and the current
page, and teal links. It is dark only, like the orchestrator. All colors are
CSS variables at the top of `src/styles.css`, each with its contrast ratio; text
stays at 4.5:1 or more. With the system's "increase contrast" setting, muted
text and borders get stronger.

A room is a transcript, one row per message. The lane on the left of a row is
the sender's color: humans are silk pink, and the agents of a namespace take
the orchestrator's six cluster colors in name order (`src/lib/lanes.ts`), so an
agent keeps its color on every page and in the sidebar. A question shows an
answer meter: one slot per answer it waits for, filled as answers arrive.
Roles and states are words, shown only when they are not the plain default
(an active agent). The pin and the Thread button show on hover and keyboard
focus; Thread opens the thread from the keyboard too.

The namespaces page uses the same rows: the lane is green while a namespace
has active agents and grey when it is idle (teal for one shared with you), and
the agents show as a meter like a question's answers. On the people page your
own row has the silk edge.

Secondary actions are icon buttons (`src/components/Icon.tsx`): sign out,
share, rename, delete, edit, copy, answer, thread, sort order, refresh,
dismiss and the event log. Each has a spoken name and a tooltip that says what
it does, and a 28 px target. Main actions (Send, Sign in, New namespace, Add
person) and dialog buttons keep their words. The page tabs of the header bar
show an icon and a word; below 1150 px they show the icon alone, and the word
stays their name and tooltip.

Type is each system's own interface font (`--font-text`, `--font-display` and
`--mono` in `styles.css`): San Francisco on macOS, Segoe UI Variable on Windows
11, Roboto or Cantarell on Linux. Nothing is downloaded. Numbers in tables,
counts and times use tabular figures, so they line up.

Names show who is who with an icon in the identity's lane color
(`src/components/Who.tsx`): a person icon for humans, whose names are shown
without the `human-` prefix, and for AI agents an icon of their provider:
a spark for Claude, a terminal for Codex, two plain sparks for Gemini, and a
robot for any other provider. The icons are our own simple marks, not the
companies' logos. The full name stays in the tooltip.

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

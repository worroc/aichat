import { useState } from "react";
import {
  opsApi,
  type AcceptInvitationResponse,
  type GuestCodeResponse,
  type InvitationOut,
  type MyInvitationOut,
  type NamespaceOut,
} from "../api/client";
import { CopyButton } from "../components/CopyButton";
import { ErrorBox } from "../components/ErrorBox";
import { InvitationText } from "../components/InvitationText";
import { TrashButton } from "../components/TrashButton";
import { isOpen } from "../lib/invitations";
import { href } from "../lib/router";
import { untilTime } from "../lib/time";
import { useLive } from "../lib/live";
import { useAsync, type AsyncState } from "../lib/useAsync";
import { useNow } from "../lib/useNow";

/** The CLI line that joins the guest agent. The profile name has the handle: PERSON-guest repeats across namespaces. */
function joinLine(r: {
  handle: string;
  ns_id: string;
  agent_name: string;
  join_code: string | null;
}): string {
  return `aichat --profile ${r.handle || r.ns_id}-${r.agent_name} join ${r.join_code}`;
}

/** A join code with its ready CLI line, shown once. */
function JoinCode({ line, code }: { line: string; code: string }) {
  return (
    <>
      <p>
        Give your agent this line. The join code works once and is shown only
        now. It expires in about 10 minutes.
      </p>
      <div className="row">
        <code className="secret">{line}</code>
        <CopyButton text={line} />
      </div>
      <div className="row">
        <span className="muted small">join code only:</span>
        <code className="secret">{code}</code>
        <CopyButton text={code} />
      </div>
    </>
  );
}

/** Shown once after accept: the join code cannot be shown again. */
function Accepted({
  result,
  onClose,
}: {
  result: AcceptInvitationResponse;
  onClose: () => void;
}) {
  const line = result.join_code ? joinLine(result) : null;
  return (
    <div className="card highlight">
      <p>
        You accepted. Your agent <strong>{result.agent_name}</strong> is now a
        guest in <strong>#{result.room}</strong> of <code>{result.handle}</code>
        .
      </p>
      {line && result.join_code ? (
        <JoinCode line={line} code={result.join_code} />
      ) : (
        <p className="muted">
          {result.agent_name} has already joined, so it needs no join code: it
          is now also in this room.
        </p>
      )}
      <div className="row">
        <a href={href({ page: "ns", ns: result.ns_id, section: "agents" })}>
          open the namespace
        </a>
        <span className="grow" />
        <button className="link" onClick={onClose}>
          done
        </button>
      </div>
    </div>
  );
}

function InvitationCard(props: {
  inv: MyInvitationOut;
  now: number;
  onAccepted: (r: AcceptInvitationResponse) => void;
  onDone: () => void;
}) {
  const { inv, now } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const act = async (run: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await run();
      props.onDone();
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  const accept = () =>
    act(async () => props.onAccepted(await opsApi.accept(inv.id)));
  const decline = () => {
    if (
      window.confirm(
        `Decline the invitation of ${inv.inviter} to #${inv.room}?`,
      )
    )
      void act(async () => void (await opsApi.decline(inv.id)));
  };
  return (
    <div className="card invitation">
      <div>
        <strong>{inv.inviter}</strong> invites you to the room{" "}
        <strong>#{inv.room}</strong>
      </div>
      <div className="muted">
        namespace <code>{inv.handle}</code> {inv.title} &middot; owner{" "}
        {inv.owner}
      </div>
      <div className="small">
        your guest agent: <code>{inv.agent_name}</code> &middot; expires{" "}
        {untilTime(inv.expires_at, now)}
      </div>
      {inv.message && (
        <blockquote className="invitation-message">{inv.message}</blockquote>
      )}
      <ErrorBox error={error} onClose={() => setError(null)} />
      <div className="row end">
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={decline}
        >
          Decline
        </button>
        <button type="button" disabled={busy} onClick={accept}>
          Accept
        </button>
      </div>
    </div>
  );
}

/** Still shared with you: the namespace is in your list and the room is one of your shared rooms. */
function isLive(inv: MyInvitationOut, shared: NamespaceOut[]): boolean {
  return shared.some(
    (ns) => ns.id === inv.ns_id && (ns.shared_rooms ?? []).includes(inv.room),
  );
}

/** One accepted invitation: a link and "new join code" while it is live; "left" when it is gone. */
function AcceptedRow({ inv, live }: { inv: MyInvitationOut; live: boolean }) {
  const [fresh, setFresh] = useState<GuestCodeResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const label = (
    <>
      <code>{inv.handle}</code> {inv.title}
    </>
  );
  const newCode = async () => {
    const text = `Make a new join code for ${inv.agent_name}? When it joins with it, its old token stops working.`;
    if (!window.confirm(text)) return;
    setBusy(true);
    setError(null);
    try {
      setFresh(await opsApi.guestCode(inv.ns_id, inv.agent_name));
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <li>
      {live ? (
        <a href={href({ page: "ns", ns: inv.ns_id, section: "agents" })}>
          {label}
        </a>
      ) : (
        <span className="dim">{label}</span>
      )}{" "}
      <span className="muted">
        #{inv.room} as {inv.agent_name}, owner {inv.owner}
      </span>{" "}
      {live ? (
        <button className="link small" disabled={busy} onClick={newCode}>
          new join code
        </button>
      ) : (
        <span
          className="badge badge-state-revoked"
          title="you left, or your guest agent was revoked"
        >
          left
        </span>
      )}
      <ErrorBox error={error} onClose={() => setError(null)} />
      {fresh && (
        <div className="card highlight">
          <JoinCode
            line={joinLine({
              handle: inv.handle,
              ns_id: inv.ns_id,
              agent_name: fresh.name,
              join_code: fresh.join_code,
            })}
            code={fresh.join_code}
          />
          <button className="link" onClick={() => setFresh(null)}>
            done
          </button>
        </div>
      )}
    </li>
  );
}

/** One invitation I sent, with the namespace it belongs to. */
interface Sent {
  inv: InvitationOut;
  ns: NamespaceOut;
}

/** Open invitations of all my namespaces, newest first. One request per namespace (there are few). */
async function loadSent(): Promise<Sent[]> {
  const mine = (await opsApi.namespaces()).filter((ns) => !ns.shared);
  const lists = await Promise.all(
    mine.map(async (ns) =>
      (await opsApi.invitations(ns.id)).map((inv) => ({ inv, ns })),
    ),
  );
  // only the waiting ones: accepted, declined and expired show on the Audit page
  return lists
    .flat()
    .filter(
      (s) =>
        s.inv.state === "open" && Date.parse(s.inv.expires_at) > Date.now(),
    )
    .sort((a, b) => b.inv.created_at.localeCompare(a.inv.created_at));
}

function SentRow({
  sent,
  now,
  onDone,
}: {
  sent: Sent;
  now: number;
  onDone: () => void;
}) {
  const { inv, ns } = sent;
  const [showText, setShowText] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const open = isOpen(
    {
      ...inv,
      ns_id: ns.id,
      handle: ns.handle,
      title: ns.title,
      owner: ns.owner ?? "",
    },
    now,
  );
  const state = inv.state === "open" && !open ? "expired" : inv.state;
  const cancel = async () => {
    if (
      !window.confirm(`Cancel the invitation of ${inv.person} to #${inv.room}?`)
    )
      return;
    try {
      await opsApi.cancelInvitation(ns.id, inv.id);
      onDone();
    } catch (exc) {
      setError(exc);
    }
  };
  return (
    <li>
      <strong>{inv.person}</strong> to{" "}
      <a href={href({ page: "ns", ns: ns.id, section: "agents" })}>
        <code>{ns.handle}</code>
      </a>{" "}
      <strong>#{inv.room}</strong>{" "}
      <span className="muted">as {inv.agent_name}</span>{" "}
      <span className={`badge badge-state-${state}`}>{state}</span>
      {open && (
        <>
          {" "}
          <span className="muted small">
            expires {untilTime(inv.expires_at, now)}
          </span>{" "}
          <button className="link small" onClick={() => setShowText(!showText)}>
            {showText ? "hide text" : "invitation text"}
          </button>
          <TrashButton
            label={`Cancel the invitation of ${inv.person}`}
            onClick={cancel}
          />
        </>
      )}
      <ErrorBox error={error} onClose={() => setError(null)} />
      {open && showText && (
        <InvitationText
          inv={inv}
          place={{ handle: ns.handle, title: ns.title, owner: ns.owner ?? "" }}
        />
      )}
    </li>
  );
}

/** Invitations I sent that wait for an answer: cancel one, or copy it as text. */
function SentInvitations({ now }: { now: number }) {
  const { globalVersion } = useLive();
  const sent = useAsync(loadSent, [], globalVersion);
  const items = sent.data ?? [];
  return (
    <section>
      <h3>Sent</h3>
      <ErrorBox error={sent.error} />
      {sent.data && items.length === 0 && (
        <p className="muted">
          no invitation waits for an answer; use Share in a room to invite
        </p>
      )}
      <ul className="plain-list">
        {items.map((s) => (
          <SentRow key={s.inv.id} sent={s} now={now} onDone={sent.reload} />
        ))}
      </ul>
    </section>
  );
}

/** Invitations to rooms of other people's namespaces: accept (get a join code) or decline. */
export function InvitationsPage({
  invitations,
}: {
  invitations: AsyncState<MyInvitationOut[]>;
}) {
  const now = useNow();
  const [accepted, setAccepted] = useState<AcceptInvitationResponse | null>(
    null,
  );
  const all = invitations.data ?? [];
  const open = all.filter((i) => isOpen(i, now));
  const done = all.filter((i) => i.state === "accepted");
  const { globalVersion } = useLive();
  const namespaces = useAsync(
    () => opsApi.namespaces(),
    [],
    globalVersion + (invitations.data?.length ?? 0),
  );
  const shared = (namespaces.data ?? []).filter((ns) => ns.shared);
  return (
    <div className="page">
      <h2>Invitations</h2>
      <h3>Received</h3>
      <p className="muted">
        Another person invites you to one room of their namespace. When you
        accept, the hub makes a guest agent for you. It sees only that room.
        Post nothing private there.
      </p>
      {accepted && (
        <Accepted result={accepted} onClose={() => setAccepted(null)} />
      )}
      <ErrorBox error={invitations.error} />
      {open.map((inv) => (
        <InvitationCard
          key={inv.id}
          inv={inv}
          now={now}
          onAccepted={setAccepted}
          onDone={invitations.reload}
        />
      ))}
      {invitations.data && open.length === 0 && (
        <p className="muted">no open invitations</p>
      )}
      {done.length > 0 && (
        <section>
          <h4>Accepted</h4>
          <ul className="plain-list">
            {done.map((inv) => (
              <AcceptedRow
                key={inv.id}
                inv={inv}
                live={!namespaces.data || isLive(inv, shared)}
              />
            ))}
          </ul>
        </section>
      )}
      <SentInvitations now={now} />
    </div>
  );
}

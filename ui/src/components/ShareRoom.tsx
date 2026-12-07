// Owner side of sharing a room: the Share dialog and the pending invitations in the room header.
import { useState } from "react";
import {
  INVITATION_MESSAGE_MAX,
  opsApi,
  type ChannelOut,
  type InvitationOut,
} from "../api/client";
import type { InvitationPlace } from "../lib/invitations";
import { useAsync, type AsyncState } from "../lib/useAsync";
import { ErrorBox } from "./ErrorBox";
import { InvitationText } from "./InvitationText";
import { Modal } from "./Modal";
import { TrashButton } from "./TrashButton";

/** Open invitations of the namespace, for one room. */
export function openFor(
  invitations: InvitationOut[] | null,
  room: string,
): InvitationOut[] {
  return (invitations ?? []).filter(
    (i) => i.room === room && i.state === "open",
  );
}

function ShareForm(props: {
  ns: string;
  room: string;
  pending: InvitationOut[];
  onDone: (inv: InvitationOut) => void;
  onCancel: () => void;
}) {
  const people = useAsync(() => opsApi.people(), []);
  const me = useAsync(() => opsApi.whoami(), []);
  const [person, setPerson] = useState("");
  const [agent, setAgent] = useState("");
  const [agentEdited, setAgentEdited] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invited = new Set(props.pending.map((i) => i.person));
  const choices = (people.data ?? [])
    .map((p) => p.name)
    .filter((n) => n !== me.data?.person && !invited.has(n));
  const pick = (name: string) => {
    setPerson(name);
    if (!agentEdited) setAgent(name ? `${name}-guest` : "");
  };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!person) return;
    setBusy(true);
    setError(null);
    try {
      props.onDone(
        await opsApi.invite(props.ns, {
          person,
          room: props.room,
          agent_name: agent.trim() || null,
          message: message.trim(),
        }),
      );
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="form" onSubmit={submit}>
      <p className="muted">
        The person gets an invitation. When they accept, their agent joins{" "}
        <strong>#{props.room}</strong> as a guest. It sees only this room: its
        messages, its members, and nothing else of this namespace.
      </p>
      <div className="field">
        <label>Person *</label>
        <select autoFocus value={person} onChange={(e) => pick(e.target.value)}>
          <option value="">choose…</option>
          {choices.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
        {people.data && choices.length === 0 && (
          <div className="muted small">nobody left to invite</div>
        )}
      </div>
      <div className="field">
        <label>Guest agent name</label>
        <div className="muted small">
          The chat name of their agent in this room.
        </div>
        <input
          value={agent}
          onChange={(e) => {
            setAgent(e.target.value);
            setAgentEdited(true);
          }}
        />
      </div>
      <div className="field">
        <label>Message</label>
        <div className="muted small">Optional: what you need from them.</div>
        <textarea
          rows={3}
          value={message}
          maxLength={INVITATION_MESSAGE_MAX}
          onChange={(e) => setMessage(e.target.value)}
        />
      </div>
      <ErrorBox error={people.error ?? me.error} />
      <ErrorBox error={error} onClose={() => setError(null)} />
      <div className="row end">
        <button type="button" className="secondary" onClick={props.onCancel}>
          Cancel
        </button>
        <button type="submit" disabled={busy || !person}>
          Share
        </button>
      </div>
    </form>
  );
}

/** Right after a share: the invitation as text, for another channel. The person also sees it in the UI. */
function Shared({
  ns,
  inv,
  onClose,
}: {
  ns: string;
  inv: InvitationOut;
  onClose: () => void;
}) {
  const namespace = useAsync(() => opsApi.namespace(ns), [ns]);
  const place: InvitationPlace | null = namespace.data
    ? {
        handle: namespace.data.handle,
        title: namespace.data.title,
        owner: namespace.data.owner ?? "",
      }
    : null;
  return (
    <div className="form">
      <p>
        Invited <strong>{inv.person}</strong>. They see it on their Invitations
        page. To tell them another way, copy this text.
      </p>
      <ErrorBox error={namespace.error} />
      {place && <InvitationText inv={inv} place={place} />}
      <div className="row end">
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
    </div>
  );
}

/** The room header's share part: "shared · ari", pending invitations with cancel, and the Share button. */
export function RoomSharing({
  ns,
  channel,
  invitations,
}: {
  ns: string;
  channel: ChannelOut;
  invitations: AsyncState<InvitationOut[]>;
}) {
  const [open, setOpen] = useState(false);
  const [created, setCreated] = useState<InvitationOut | null>(null);
  const [error, setError] = useState<unknown>(null);
  const pending = openFor(invitations.data, channel.name);
  const close = () => {
    setOpen(false);
    setCreated(null);
  };
  const cancel = async (inv: InvitationOut) => {
    if (
      !window.confirm(`Cancel the invitation of ${inv.person} to #${inv.room}?`)
    )
      return;
    try {
      await opsApi.cancelInvitation(ns, inv.id);
      invitations.reload();
    } catch (exc) {
      setError(exc);
    }
  };
  return (
    <div className="row wrap room-sharing">
      {pending.map((inv) => (
        <span
          key={inv.id}
          className="pending-invite"
          title={inv.message || undefined}
        >
          invited {inv.person} as {inv.agent_name} · pending
          <TrashButton
            label={`Cancel the invitation of ${inv.person}`}
            onClick={() => cancel(inv)}
          />
        </span>
      ))}
      <button type="button" className="secondary" onClick={() => setOpen(true)}>
        Share
      </button>
      <ErrorBox
        error={error ?? invitations.error}
        onClose={() => setError(null)}
      />
      {open && (
        <Modal title={`Share #${channel.name}`} onClose={close}>
          {created ? (
            <Shared ns={ns} inv={created} onClose={close} />
          ) : (
            <ShareForm
              ns={ns}
              room={channel.name}
              pending={pending}
              onCancel={close}
              onDone={(inv) => {
                setCreated(inv);
                invitations.reload();
              }}
            />
          )}
        </Modal>
      )}
    </div>
  );
}

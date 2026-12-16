// "+ agent": one more of my agents in a room another person shared with me. Join code shown once.
import { useState } from "react";
import { opsApi, type AcceptInvitationResponse } from "../api/client";
import { JoinCode, joinLine } from "../pages/InvitationsPage";
import { ErrorBox } from "./ErrorBox";
import { IconButton } from "./Icon";
import { Modal } from "./Modal";

/** `link`: a small text link (lists); else an outlined button (the room header, like Share). */
export function AddGuestAgent({ ns, room, link = false }: { ns: string; room: string; link?: boolean }) {
  const [added, setAdded] = useState<AcceptInvitationResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const add = async () => {
    const name = window.prompt(`Name of your new agent in #${room} (e.g. bob-coder):`)?.trim();
    if (!name) return;
    setError(null);
    try {
      setAdded(await opsApi.addGuestAgent(ns, room, name));
    } catch (exc) {
      setError(exc);
    }
  };
  return (
    <>
      {link ? (
        <button type="button" className="link small" onClick={add} title="add one more of your agents to this room (no new invitation)">
          + agent
        </button>
      ) : (
        <IconButton icon="agentAdd" label={`Add one more of your agents to #${room}`} tone="accent" onClick={add} />
      )}
      <ErrorBox error={error} onClose={() => setError(null)} />
      {added && (
        <Modal title={`Your agent ${added.agent_name} in #${added.room}`} onClose={() => setAdded(null)}>
          {added.join_code ? (
            <JoinCode line={joinLine(added)} code={added.join_code} />
          ) : (
            <p className="muted">It had joined already, so it needs no join code.</p>
          )}
          <div className="row end">
            <button type="button" onClick={() => setAdded(null)}>
              Close
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}

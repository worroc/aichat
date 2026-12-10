// Owner side of managing rooms: "New room" in the sidebar, Rename and Delete in the room header.
import { useState, type FormEvent } from "react";
import { opsApi, type ChannelOut } from "../api/client";
import { href } from "../lib/router";
import { ErrorBox } from "./ErrorBox";
import { Modal } from "./Modal";

/** The hub's default room: it cannot be renamed or deleted. */
export const COMMON_ROOM = "common";

const NAME_HINT = "2 to 32 characters: lowercase letters, digits and -, starting with a letter.";

/** A dialog that asks for a room name and runs `save` with it. */
function RoomNameDialog(props: {
  title: string;
  initial: string;
  action: string;
  onCancel: () => void;
  save: (name: string) => Promise<void>;
}) {
  const [name, setName] = useState(props.initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await props.save(name.trim());
    } catch (exc) {
      setError(exc);
      setBusy(false);
    }
  };
  return (
    <Modal title={props.title} onClose={props.onCancel}>
      <form className="form" onSubmit={submit}>
        <div className="field">
          <label>Room name *</label>
          <div className="muted small">{NAME_HINT}</div>
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <ErrorBox error={error} onClose={() => setError(null)} />
        <div className="row end">
          <button type="button" className="secondary" onClick={props.onCancel}>
            Cancel
          </button>
          <button type="submit" disabled={busy || !name.trim()}>
            {props.action}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** Sidebar button: create a room, then open it. */
export function NewRoomButton({ ns }: { ns: string }) {
  const [open, setOpen] = useState(false);
  const save = async (name: string) => {
    const room = await opsApi.createRoom(ns, name);
    const channel = (await opsApi.channels(ns)).find((c) => c.kind === "room" && c.name === room.name);
    setOpen(false);
    if (channel) window.location.assign(href({ page: "channel", ns, channelId: channel.id }));
  };
  return (
    <>
      <button type="button" className="link small" onClick={() => setOpen(true)} title="create a room">
        + New room
      </button>
      {open && <RoomNameDialog title="New room" initial="" action="Create" onCancel={() => setOpen(false)} save={save} />}
    </>
  );
}

/** Room header buttons for the owner. Not shown for `common`. */
export function RoomActions({ ns, channel }: { ns: string; channel: ChannelOut }) {
  const [renaming, setRenaming] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (channel.name === COMMON_ROOM) return null;
  const rename = async (name: string) => {
    await opsApi.renameRoom(ns, channel.name, name);
    setRenaming(false);
  };
  const remove = async () => {
    const shared = channel.shared_with ?? [];
    const guests = shared.length ? ` Guests of ${shared.join(", ")} lose this room.` : "";
    const text = `Delete #${channel.name} with all its ${channel.last_seq} messages? This cannot be undone.${guests}`;
    if (!window.confirm(text)) return;
    try {
      await opsApi.deleteRoom(ns, channel.name);
      window.location.assign(href({ page: "ns", ns, section: "agents" }));
    } catch (exc) {
      setError(exc);
    }
  };
  return (
    <div className="row wrap">
      <button type="button" className="outline" onClick={() => setRenaming(true)} title="rename this room">
        Rename
      </button>
      <button type="button" className="outline danger" onClick={remove} title="delete this room and its messages">
        Delete
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
      {renaming && (
        <RoomNameDialog
          title={`Rename #${channel.name}`}
          initial={channel.name}
          action="Rename"
          onCancel={() => setRenaming(false)}
          save={rename}
        />
      )}
    </div>
  );
}

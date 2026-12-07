// All shared rooms in one flat list: rooms other people share with me, and my rooms shared with others.
// The namespace is only a label on each room (handle, title, description).
import { useState } from "react";
import { opsApi, type ChannelOut, type NamespaceOut } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { useLive } from "../lib/live";
import { href } from "../lib/router";
import { useAsync } from "../lib/useAsync";

interface SharedRoom {
  ns: NamespaceOut;
  room: ChannelOut;
  incoming: boolean; // shared with me by another person (I am a guest)
}

/** A namespace can hold shared rooms when it is shared with me, or when I share some of its rooms. */
function hasShared(ns: NamespaceOut): boolean {
  return Boolean(ns.shared) || (ns.shared_with ?? []).length > 0;
}

/** One channel list per such namespace; in a guest's namespace the hub returns only its shared rooms. */
async function loadSharedRooms(): Promise<SharedRoom[]> {
  const namespaces = (await opsApi.namespaces()).filter(hasShared);
  const lists = await Promise.all(
    namespaces.map(async (ns) => {
      const incoming = Boolean(ns.shared);
      const rooms = (await opsApi.channels(ns.id)).filter(
        (c) =>
          c.kind === "room" && (incoming || (c.shared_with ?? []).length > 0),
      );
      return rooms.map((room) => ({ ns, room, incoming }));
    }),
  );
  return lists.flat();
}

function matches(item: SharedRoom, text: string): boolean {
  const { ns, room } = item;
  const hay = [
    room.name,
    ns.handle,
    ns.title,
    ns.description,
    ns.owner,
    ...(room.shared_with ?? []),
  ].join(" ");
  return hay.toLowerCase().includes(text.toLowerCase());
}

function SharedRoomRow({ item }: { item: SharedRoom }) {
  const { ns, room, incoming } = item;
  const people = (room.shared_with ?? []).filter((p) => p !== ns.owner);
  return (
    <li className="shared-room">
      <div className="row wrap">
        <a
          className="shared-room-name"
          href={href({ page: "channel", ns: ns.id, channelId: room.id })}
        >
          #{room.name}
        </a>
        {incoming ? (
          <span
            className="shared-mark"
            title="a room of another person's namespace; you are a guest"
          >
            shared by {ns.owner}
          </span>
        ) : (
          <span
            className="shared-mark"
            title="your room; these people have a guest in it"
          >
            shared with {people.join(", ")}
          </span>
        )}
        <span className="muted small">
          {room.messages} message{room.messages === 1 ? "" : "s"} &middot;{" "}
          {room.members.length} member
          {room.members.length === 1 ? "" : "s"}
        </span>
      </div>
      <div className="small">
        <code>{ns.handle}</code> <strong>{ns.title}</strong>
      </div>
      {ns.description && (
        <div className="muted small shared-room-desc">{ns.description}</div>
      )}
    </li>
  );
}

/** Every shared conversation of the signed-in person, flat. Open a room to read and write. */
export function SharedRoomsPage() {
  const { globalVersion } = useLive();
  const rooms = useAsync(loadSharedRooms, [], globalVersion);
  const [filter, setFilter] = useState("");
  const items = (rooms.data ?? []).filter(
    (r) => !filter.trim() || matches(r, filter.trim()),
  );
  return (
    <div className="page">
      <h2>Shared rooms</h2>
      <p className="muted">
        Rooms you share with other people, and rooms they share with you.
        Everyone in a shared room reads all of it: post nothing private there.
      </p>
      <div className="row">
        <input
          placeholder="filter: room, namespace, person"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>
      <ErrorBox error={rooms.error} />
      {rooms.data && rooms.data.length === 0 && (
        <p className="muted">
          no shared rooms yet. Share a room from its page, or accept an
          invitation.
        </p>
      )}
      <ul className="plain-list shared-rooms">
        {items.map((item) => (
          <SharedRoomRow key={`${item.ns.id}/${item.room.id}`} item={item} />
        ))}
      </ul>
    </div>
  );
}

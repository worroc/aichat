// Rooms of a namespace as a tree: each room (a link to it) with its members below.
import type { ChannelOut, OpsIdentityOut } from "../api/client";
import { href } from "../lib/router";
import { Badge } from "./Badge";
import { SharedIcon, sharedTitle } from "./SharedIcon";

function Member({ ns, name, agent }: { ns: string; name: string; agent: OpsIdentityOut | undefined }) {
  return (
    <li className={agent?.state === "revoked" ? "dim" : undefined}>
      <span className="muted tree-mark">└ </span>
      {agent ? <a href={href({ page: "agent", ns, name })}>{name}</a> : <span>{name}</span>}
      {agent && (
        <>
          {" "}
          <Badge tone={`role-${agent.role}`}>{agent.role}</Badge>{" "}
          <Badge tone={`state-${agent.state}`}>{agent.state}</Badge>
          {agent.guest_of && <span className="muted small"> guest of {agent.guest_of}</span>}
        </>
      )}
    </li>
  );
}

export function RoomTree({ ns, rooms, agents }: { ns: string; rooms: ChannelOut[]; agents: OpsIdentityOut[] }) {
  const byName = new Map(agents.map((a) => [a.name, a]));
  const sorted = [...rooms].sort((a, b) => a.name.localeCompare(b.name));
  return (
    <ul className="plain-list room-tree">
      {sorted.map((room) => {
        const shared = sharedTitle(room);
        return (
          <li key={room.id}>
            <a className="room-tree-name" href={href({ page: "channel", ns, channelId: room.id })}>
              #{room.name}
            </a>
            {shared && <SharedIcon title={shared} />}{" "}
            <span className="muted small">
              {room.members.length} member{room.members.length === 1 ? "" : "s"} &middot; {room.messages} message
              {room.messages === 1 ? "" : "s"}
            </span>
            <ul className="plain-list room-tree-members">
              {[...room.members].sort().map((name) => (
                <Member key={name} ns={ns} name={name} agent={byName.get(name)} />
              ))}
            </ul>
          </li>
        );
      })}
      {sorted.length === 0 && <li className="muted">no rooms</li>}
    </ul>
  );
}

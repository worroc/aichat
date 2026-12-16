// Rooms of a namespace as a tree: each room (a link to it) with its members below.
import type { ChannelOut, OpsIdentityOut } from "../api/client";
import { href } from "../lib/router";
import { StateWord } from "./AgentTree";
import { SharedIcon, sharedTitle } from "./SharedIcon";
import { Who } from "./Who";

/** A room member: who it is (icon and name); the role and state only when they are not the plain defaults. */
function Member({ ns, name, agent }: { ns: string; name: string; agent: OpsIdentityOut | undefined }) {
  const who = <Who name={name} role={agent?.role} provider={agent?.provider} />;
  return (
    <li className={agent?.state === "revoked" ? "dim" : undefined}>
      {agent ? <a href={href({ page: "agent", ns, name })}>{who}</a> : who}
      {agent?.role === "admin" && <span className="role-word role-admin"> admin</span>}
      {agent && agent.state !== "active" && (
        <>
          {" "}
          <StateWord state={agent.state} />
        </>
      )}
      {agent?.guest_of && <span className="muted small"> guest of {agent.guest_of}</span>}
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
              {room.members.length} member{room.members.length === 1 ? "" : "s"}, {room.messages} message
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

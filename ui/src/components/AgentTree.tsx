import type { OpsIdentityOut } from "../api/client";
import { Who } from "./Who";
import { href } from "../lib/router";
import { relativeTime } from "../lib/time";

interface Node {
  agent: OpsIdentityOut;
  level: number;
}

/** Orders agents depth-first by `parent` so children follow their parent. */
function flatten(agents: OpsIdentityOut[]): Node[] {
  const names = new Set(agents.map((a) => a.name));
  const children = new Map<string, OpsIdentityOut[]>();
  const roots: OpsIdentityOut[] = [];
  for (const a of agents) {
    if (a.parent && names.has(a.parent)) {
      const list = children.get(a.parent) ?? [];
      list.push(a);
      children.set(a.parent, list);
    } else {
      roots.push(a);
    }
  }
  const out: Node[] = [];
  const seen = new Set<string>();
  const walk = (a: OpsIdentityOut, level: number) => {
    if (seen.has(a.name)) return;
    seen.add(a.name);
    out.push({ agent: a, level });
    for (const c of children.get(a.name) ?? []) walk(c, level + 1);
  };
  roots.forEach((r) => walk(r, 0));
  agents.forEach((a) => walk(a, 0)); // anything left in a cycle
  return out;
}

/** An agent's state as a word: "active" is the quiet default, other states carry their color. */
export function StateWord({ state }: { state: string }) {
  return <span className={`state-word state-${state}`}>{state}</span>;
}

export function AgentTree({ ns, agents, now }: { ns: string; agents: OpsIdentityOut[]; now: number }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>name</th>
          <th>role</th>
          <th>kind</th>
          <th>provider</th>
          <th>machine</th>
          <th>state</th>
          <th>last seen</th>
          <th>tags</th>
        </tr>
      </thead>
      <tbody>
        {flatten(agents).map(({ agent: a, level }) => (
          <tr key={a.name} className={a.state === "revoked" ? "dim" : undefined}>
            <td style={{ paddingLeft: `${0.5 + level * 1.4}rem` }} title={a.description}>
              {level > 0 && <span className="muted tree-mark">└ </span>}
              <a href={href({ page: "agent", ns, name: a.name })}>
                <strong>
                  <Who name={a.name} role={a.role} provider={a.provider} />
                </strong>
              </a>
            </td>
            <td className={`role-word role-${a.role}`}>{a.role}</td>
            <td>{a.kind}</td>
            <td>{a.provider}</td>
            <td>{a.machine ?? <span className="muted">?</span>}</td>
            <td>
              <StateWord state={a.state} />
            </td>
            <td title={a.last_seen ?? ""}>{relativeTime(a.last_seen, now)}</td>
            <td>
              {a.tags.map((t) => (
                <span key={t} className="tag">
                  {t}
                </span>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

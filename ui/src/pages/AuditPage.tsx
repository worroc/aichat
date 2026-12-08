// The audit log of all my namespaces in one table, newest first.
import { useState } from "react";
import { opsApi, type AuditOut, type NamespaceOut } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { useGlobalVersion } from "../lib/live";
import { href } from "../lib/router";
import { fullTime, relativeTime } from "../lib/time";
import { useAsync } from "../lib/useAsync";

interface Entry {
  entry: AuditOut;
  ns: NamespaceOut | null; // null: the main key's own log
}

const LIMIT = 500; // per namespace

/** A day range in local time: from and to are "YYYY-MM-DD" or "" (open). "to" is included. */
interface Range {
  from: string;
  to: string;
}

/** Local midnight of a "YYYY-MM-DD" day, plus `days`, as an ISO time; undefined for "". */
function dayStart(day: string, days = 0): string | undefined {
  if (!day) return undefined;
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d + days).toISOString();
}

/** "YYYY-MM-DD" of today minus `days`, local time. */
function daysAgo(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const PRESETS: { label: string; range: () => Range }[] = [
  { label: "today", range: () => ({ from: daysAgo(0), to: "" }) },
  { label: "7 days", range: () => ({ from: daysAgo(6), to: "" }) },
  { label: "30 days", range: () => ({ from: daysAgo(29), to: "" }) },
  { label: "all", range: () => ({ from: "", to: "" }) },
];

/** The main key's own log: no namespace. */
async function loadHubAudit(range: Range): Promise<Entry[]> {
  const rows = await opsApi.hubAudit(LIMIT, dayStart(range.from), dayStart(range.to, 1));
  return rows.reverse().map((entry) => ({ entry, ns: null }));
}

/** One request per namespace I own (the hub keeps an audit log per namespace). */
async function loadAudit(range: Range): Promise<Entry[]> {
  const since = dayStart(range.from);
  const until = dayStart(range.to, 1);
  const mine = (await opsApi.namespaces()).filter((ns) => !ns.shared);
  const lists = await Promise.all(
    mine.map(async (ns) =>
      (await opsApi.audit(ns.id, LIMIT, since, until)).map((entry) => ({
        entry,
        ns,
      })),
    ),
  );
  return lists.flat().sort((a, b) => b.entry.ts.localeCompare(a.entry.ts));
}

function matches({ entry, ns }: Entry, text: string): boolean {
  const hay = [ns?.handle, ns?.title, entry.actor, entry.action, entry.target, entry.detail].join(" ");
  return hay.toLowerCase().includes(text.toLowerCase());
}

/** `hub`: the people log only (the main key). Else the logs of my namespaces, and with
 * `peopleLog` (a person with the audit role) a switch to the people log. */
export function AuditPage({ hub: onlyHub = false, peopleLog = false }: { hub?: boolean; peopleLog?: boolean }) {
  const [picked, setPicked] = useState<"namespaces" | "people">("namespaces");
  const hub = onlyHub || (peopleLog && picked === "people");
  const globalVersion = useGlobalVersion(); // the main key has no live events
  const [range, setRange] = useState<Range>(() => PRESETS[1].range());
  const audit = useAsync(
    () => (hub ? loadHubAudit(range) : loadAudit(range)),
    [hub, range.from, range.to],
    globalVersion,
  );
  const [filter, setFilter] = useState("");
  const bad = Boolean(range.from && range.to && range.from > range.to);
  const rows = (audit.data ?? []).filter((e) => !filter.trim() || matches(e, filter.trim()));
  return (
    <div className="page">
      <h2>Audit</h2>
      {peopleLog && !onlyHub && (
        <div className="row">
          {(["namespaces", "people"] as const).map((v) => (
            <button
              key={v}
              type="button"
              className={picked === v ? "link small active" : "link small"}
              disabled={picked === v}
              onClick={() => setPicked(v)}
            >
              {v === "namespaces" ? "my namespaces" : "people log"}
            </button>
          ))}
        </div>
      )}
      <p className="muted">
        {hub
          ? "The people log: people added, edited, removed, keys reset, roles granted or revoked (by the main key and admins), and the migration commands on the VM. Names and counts only."
          : "What happened in your namespaces: rooms, agents, invitations (sent, cancelled, accepted, declined), guests. Up to 500 entries per namespace, the newest in the range."}
      </p>
      <div className="row wrap">
        <label className="small">
          from{" "}
          <input
            type="date"
            value={range.from}
            max={range.to || undefined}
            onChange={(e) => setRange({ ...range, from: e.target.value })}
          />
        </label>
        <label className="small">
          to{" "}
          <input
            type="date"
            value={range.to}
            min={range.from || undefined}
            onChange={(e) => setRange({ ...range, to: e.target.value })}
          />
        </label>
        {PRESETS.map((p) => (
          <button key={p.label} type="button" className="link small" onClick={() => setRange(p.range())}>
            {p.label}
          </button>
        ))}
        <span className="grow" />
        <input
          placeholder="filter: namespace, actor, action, target"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>
      {bad && <p className="error-message">"from" is after "to"</p>}
      <ErrorBox error={bad ? null : audit.error} />
      <table className="table">
        <thead>
          <tr>
            <th>time</th>
            {!hub && <th>namespace</th>}
            <th>actor</th>
            <th>action</th>
            <th>target</th>
            <th>detail</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ entry, ns }, i) => (
            <tr key={i}>
              <td title={fullTime(entry.ts)}>{relativeTime(entry.ts)}</td>
              {ns && (
                <td>
                  <a href={href({ page: "ns", ns: ns.id, section: "audit" })}>
                    <code>{ns.handle}</code>
                  </a>
                </td>
              )}
              <td>{entry.actor}</td>
              <td>
                <code>{entry.action}</code>
              </td>
              <td>{entry.target}</td>
              <td>{entry.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {audit.data && rows.length === 0 && <p className="muted">nothing</p>}
    </div>
  );
}

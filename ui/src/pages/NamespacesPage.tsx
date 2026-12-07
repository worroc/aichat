import { useState } from "react";
import { opsApi, type NamespaceOut } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { CopyRefButton } from "../components/CopyRefButton";
import { CreateNamespaceDialog } from "../components/CreateNamespaceDialog";
import { namespaceLabel } from "../components/NamespaceLabels";
import { TagEditor } from "../components/TagEditor";
import { WordSearch } from "../components/WordSearch";
import { clearHumanTokens } from "../lib/human";
import { useLive } from "../lib/live";
import { href } from "../lib/router";
import { relativeTime } from "../lib/time";
import { useAsync } from "../lib/useAsync";
import { useNow } from "../lib/useNow";
import { LeaveIconButton, TrashButton } from "../components/TrashButton";

/** Deletes the namespace after a confirm; the list refreshes from the live event. */
function DeleteButton({ ns, onError }: { ns: NamespaceOut; onError: (exc: unknown) => void }) {
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    const name = `"${namespaceLabel(ns)}" (${ns.id})`;
    if (!window.confirm(`Delete namespace ${name} with all its agents, rooms and messages? This cannot be undone.`)) return;
    setBusy(true);
    try {
      await opsApi.deleteNamespace(ns.id);
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <TrashButton label="Delete namespace" disabled={busy} onClick={remove} />
  );
}

/** Lowercase text a filter matches: handle, title, description and tags. */
function searchText(ns: NamespaceOut): string {
  return [ns.handle, ns.title, ns.description, ...ns.tags].join(" ").toLowerCase();
}

/** Tags of one namespace, edited in place: each change is saved at once (PATCH). */
function RowTags({ ns, known, onError }: { ns: NamespaceOut; known: string[]; onError: (exc: unknown) => void }) {
  const [busy, setBusy] = useState(false);
  const save = async (tags: string[]) => {
    setBusy(true);
    try {
      await opsApi.updateNamespace(ns.id, { tags });
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return <TagEditor tags={ns.tags} known={known} disabled={busy} onChange={save} />;
}

function NamespaceRow({
  ns,
  known,
  now,
  open,
  onToggle,
  onError,
}: {
  ns: NamespaceOut;
  known: string[];
  now: number;
  open: boolean;
  onToggle: () => void;
  onError: (exc: unknown) => void;
}) {
  const link = href({ page: "ns", ns: ns.id, section: "agents" });
  return (
    <>
      <tr className={open ? "ns-row open" : "ns-row"}>
        <td className="ns-handle">
          <button type="button" className="handle-toggle" aria-expanded={open} title={open ? "collapse" : "expand"} onClick={onToggle}>
            <code>{ns.handle || ns.id}</code>
            <span className="expander">{open ? "▾" : "▸"}</span>
          </button>
        </td>
        <td className="ns-main">
          <div className="ns-line">
            <a className="ns-title-link" href={link} title={ns.title || `id ${ns.id}`}>
              {ns.title || <span className="muted">(no title)</span>}
            </a>
            <SharedMark people={ns.shared_with} />
            {!open && ns.description && (
              <span className="ns-desc" title={ns.description}>
                {ns.description}
              </span>
            )}
          </div>
        </td>
        <td title={ns.created_at}>{relativeTime(ns.created_at, now)}</td>
        <td title={`${ns.active_agents} active of ${ns.agents} agents`}>
          <span className={ns.active_agents > 0 ? "ok" : "muted"}>{ns.active_agents}</span>
          <span className="muted">/{ns.agents}</span>
        </td>
        <td>{ns.rooms}</td>
        <td>{ns.messages}</td>
        <td className="row-actions">
          <CopyRefButton text={`${ns.handle || ns.id} (${ns.id})`} label="Copy handle and id" />
          <DeleteButton ns={ns} onError={onError} />
        </td>
      </tr>
      {open && (
        <tr className="ns-details">
          <td>
            <WordSearch handle={ns.handle} />
          </td>
          <td colSpan={6}>
            <div className="ns-desc-full">{ns.description || <span className="muted">(no description)</span>}</div>
            <div className="row wrap">
              <RowTags ns={ns} known={known} onError={onError} />
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

/** "shared · ari, dana" on a namespace or room that has guests of other people. */
export function SharedMark({ people }: { people?: string[] }) {
  if (!people || people.length === 0) return null;
  return (
    <span className="shared-mark" title="other people have guest agents here">
      shared · {people.join(", ")}
    </span>
  );
}

/** Leaves a namespace shared with you: all your guest agents in it are revoked. */
function LeaveButton({ ns, onDone, onError }: { ns: NamespaceOut; onDone: () => void; onError: (exc: unknown) => void }) {
  const [busy, setBusy] = useState(false);
  const leave = async () => {
    const text = `Leave "${namespaceLabel(ns)}" of ${ns.owner}? All your guest agents in it are revoked. To come back you need a new invitation.`;
    if (!window.confirm(text)) return;
    setBusy(true);
    try {
      await opsApi.leave(ns.id);
      clearHumanTokens(); // the guest seat is revoked
      onDone();
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return <LeaveIconButton label="Leave this shared namespace" disabled={busy} onClick={leave} />;
}

function SharedRow({ ns, onLeft, onError }: { ns: NamespaceOut; onLeft: () => void; onError: (exc: unknown) => void }) {
  const link = href({ page: "ns", ns: ns.id, section: "agents" });
  return (
    <tr className="ns-row shared-row">
      <td className="ns-handle">
        <code>{ns.handle || ns.id}</code>
      </td>
      <td className="ns-main">
        <div className="ns-line">
          <span className="badge badge-shared">shared</span>
          <a className="ns-title-link" href={link} title={ns.title || `id ${ns.id}`}>
            {ns.title || <span className="muted">(no title)</span>}
          </a>
          {ns.description && (
            <span className="ns-desc" title={ns.description}>
              {ns.description}
            </span>
          )}
        </div>
      </td>
      <td>{ns.owner}</td>
      <td>{(ns.shared_rooms ?? []).map((r) => "#" + r).join(", ")}</td>
      <td className="row-actions">
        <LeaveButton ns={ns} onDone={onLeft} onError={onError} />
      </td>
    </tr>
  );
}

/** Namespaces of other people where you have a guest: read only, only the shared rooms. */
function SharedWithMe({ list, onLeft, onError }: { list: NamespaceOut[]; onLeft: () => void; onError: (exc: unknown) => void }) {
  if (list.length === 0) return null;
  return (
    <section className="shared-group">
      <h3>Shared with me</h3>
      <table className="table">
        <thead>
          <tr>
            <th>handle</th>
            <th>title</th>
            <th>owner</th>
            <th>rooms</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {list.map((ns) => (
            <SharedRow key={ns.id} ns={ns} onLeft={onLeft} onError={onError} />
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function NamespacesPage() {
  const { globalVersion } = useLive();
  const now = useNow();
  const { data, error, reload } = useAsync(() => opsApi.namespaces(), [], globalVersion);
  const [creating, setCreating] = useState(false);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [rowError, setRowError] = useState<unknown>(null);
  // Newest first; ISO times sort as text.
  const all = [...(data ?? [])].filter((ns) => !ns.shared).sort((a, b) => b.created_at.localeCompare(a.created_at));
  const sharedWithMe = (data ?? []).filter((ns) => ns.shared);
  const known = [...new Set(all.flatMap((ns) => ns.tags))].sort();
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = all.filter((ns) => words.every((w) => searchText(ns).includes(w)));
  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <div className="page">
      <h2>Namespaces</h2>
      <div className="row toolbar">
        <button type="button" className="add-button" title="new namespace" aria-label="new namespace" onClick={() => setCreating(true)}>
          +
        </button>
        <input
          className="grow"
          type="search"
          value={filter}
          placeholder="filter: title, description, tags"
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>
      {creating && <CreateNamespaceDialog known={known} onClose={() => setCreating(false)} />}
      <ErrorBox error={error} />
      <ErrorBox error={rowError} onClose={() => setRowError(null)} />
      <table className="table">
        <thead>
          <tr>
            <th>handle</th>
            <th>title</th>
            <th>created</th>
            <th title="active / total, humans and revoked agents not counted">agents</th>
            <th>rooms</th>
            <th>messages</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {shown.map((ns) => (
            <NamespaceRow
              key={ns.id}
              ns={ns}
              known={known}
              now={now}
              open={open.has(ns.id)}
              onToggle={() => toggle(ns.id)}
              onError={setRowError}
            />
          ))}
          {data && shown.length === 0 && (
            <tr>
              <td colSpan={7} className="muted">
                {all.length === 0 ? "no namespaces yet" : "no namespace matches the filter"}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      <SharedWithMe list={sharedWithMe} onLeft={reload} onError={setRowError} />
    </div>
  );
}

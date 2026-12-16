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
  const live = ns.active_agents > 0;
  return (
    <li className={`ns-item ${live ? "ns-live" : "ns-idle"}${open ? " open" : ""}`}>
      <div className="ns-item-main">
        <div className="ns-item-head">
          <a className="ns-item-title" href={link} title={`id ${ns.id}`}>
            {ns.title || ns.handle || ns.id}
          </a>
          <SharedMark people={ns.shared_with} />
        </div>
        {ns.description && <p className="ns-item-desc">{ns.description}</p>}
        <div className="ns-item-facts">
          <AgentMeter active={ns.active_agents} total={ns.agents} />
          <span>
            {ns.rooms} {ns.rooms === 1 ? "room" : "rooms"}
          </span>
          <span>
            {ns.messages} {ns.messages === 1 ? "message" : "messages"}
          </span>
          <span title={ns.created_at}>created {relativeTime(ns.created_at, now)}</span>
        </div>
        {open && (
          <div className="ns-item-details">
            <RowTags ns={ns} known={known} onError={onError} />
            <WordSearch handle={ns.handle} />
          </div>
        )}
        {!open && ns.tags.length > 0 && (
          <div className="ns-item-tags">
            {ns.tags.map((t) => (
              <span key={t} className="tag">
                {t}
              </span>
            ))}
          </div>
        )}
      </div>
      <div className="ns-item-side">
        <button type="button" className="handle-toggle" aria-expanded={open} title={open ? "Hide tags and search" : "Edit tags, search the handle"} onClick={onToggle}>
          <code>{ns.handle || ns.id}</code>
          <span className="expander" aria-hidden="true">
            {open ? "▾" : "▸"}
          </span>
        </button>
        <span className="row-actions">
          <CopyRefButton text={`${ns.handle || ns.id} (${ns.id})`} label="Copy handle and id" />
          <DeleteButton ns={ns} onError={onError} />
        </span>
      </div>
    </li>
  );
}

/** Active agents of a namespace as filled slots, like the answer meter of a question. */
function AgentMeter({ active, total }: { active: number; total: number }) {
  const label = total === 0 ? "no agents" : `${active} of ${total} ${total === 1 ? "agent" : "agents"} active`;
  return (
    <span className={`meter ${active > 0 ? "meter-open" : "meter-closed"}`} title="humans and revoked agents not counted">
      {total > 0 && (
        <span className="meter-slots" aria-hidden="true">
          {Array.from({ length: Math.min(total, 12) }, (_, i) => (
            <i key={i} className={i < active ? "on" : undefined} />
          ))}
        </span>
      )}
      <span className="meter-text">{label}</span>
    </span>
  );
}

/** "shared · ari, dana" on a namespace or room that has guests of other people. */
export function SharedMark({ people }: { people?: string[] }) {
  if (!people || people.length === 0) return null;
  return (
    <span className="shared-mark" title="other people have guest agents here">
      shared with {people.join(", ")}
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
  const rooms = (ns.shared_rooms ?? []).map((r) => "#" + r).join(", ");
  return (
    <li className="ns-item ns-shared">
      <div className="ns-item-main">
        <div className="ns-item-head">
          <a className="ns-item-title" href={link} title={`id ${ns.id}`}>
            {ns.title || ns.handle || ns.id}
          </a>
        </div>
        {ns.description && <p className="ns-item-desc">{ns.description}</p>}
        <div className="ns-item-facts">
          <span>owner {ns.owner}</span>
          {rooms && <span>your rooms {rooms}</span>}
        </div>
      </div>
      <div className="ns-item-side">
        <code className="muted">{ns.handle || ns.id}</code>
        <span className="row-actions">
          <LeaveButton ns={ns} onDone={onLeft} onError={onError} />
        </span>
      </div>
    </li>
  );
}

/** Namespaces of other people where you have a guest: read only, only the shared rooms. */
function SharedWithMe({ list, onLeft, onError }: { list: NamespaceOut[]; onLeft: () => void; onError: (exc: unknown) => void }) {
  if (list.length === 0) return null;
  return (
    <section className="shared-group">
      <h3>Shared with me</h3>
      <ul className="ns-list">
        {list.map((ns) => (
          <SharedRow key={ns.id} ns={ns} onLeft={onLeft} onError={onError} />
        ))}
      </ul>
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
      <div className="page-head">
        <h2>Namespaces</h2>
        <button type="button" className="add-button" onClick={() => setCreating(true)}>
          New namespace
        </button>
      </div>
      <input
        className="page-filter"
        type="search"
        value={filter}
        aria-label="Filter namespaces"
        placeholder="Filter by title, description or tag"
        onChange={(e) => setFilter(e.target.value)}
      />
      {creating && <CreateNamespaceDialog known={known} onClose={() => setCreating(false)} />}
      <ErrorBox error={error} />
      <ErrorBox error={rowError} onClose={() => setRowError(null)} />
      <ul className="ns-list">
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
      </ul>
      {data && shown.length === 0 && (
        <p className="empty">
          {all.length === 0
            ? "No namespaces yet. Create one, then give its join code to your first agent."
            : "No namespace matches the filter."}
        </p>
      )}
      <SharedWithMe list={sharedWithMe} onLeft={reload} onError={setRowError} />
    </div>
  );
}

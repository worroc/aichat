import { useEffect, useState } from "react";
import { opsApi, type AttachmentOut } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { Icon, IconButton } from "../components/Icon";
import { TrashButton } from "../components/TrashButton";
import { displayName, Who } from "../components/Who";
import { fileGone, saveFile } from "../lib/files";
import { href } from "../lib/router";
import { fullTime, relativeTime, untilTime } from "../lib/time";
import { useAsync } from "../lib/useAsync";
import { useNow } from "../lib/useNow";

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** "#perf", or "bench-runner ↔ dana" for a DM (humans without their prefix). */
function chatLabel(a: AttachmentOut): string {
  if (a.channel_kind !== "dm") return a.channel;
  return a.channel
    .split(/\s*<->\s*|\|/)
    .map((n) => displayName(n.trim()))
    .join(" ↔ ");
}

type Life = "kept" | "expiring" | "gone";

/** kept (no time limit), expiring (a TTL runs), or gone (deleted, or its time ran out). */
function lifeOf(a: AttachmentOut, now: number): Life {
  if (fileGone(a, now)) return "gone";
  return a.ttl_minutes && a.expires_at ? "expiring" : "kept";
}

/** The file's state in words: when it goes, or why it is gone. */
function LifeText({ a, now }: { a: AttachmentOut; now: number }) {
  const gone = fileGone(a, now);
  if (gone === "ttl") {
    const text = a.ttl_minutes ? `Expired: its ${a.ttl_minutes} min time limit ran out` : "Expired after 2 years";
    return <span className="file-life gone" title={a.expires_at ? fullTime(a.expires_at) : undefined}>{text}</span>;
  }
  if (gone) {
    const by = a.deleted_by ? ` by ${displayName(a.deleted_by)}` : "";
    const when = a.deleted_at ? `, ${relativeTime(a.deleted_at, now)}` : "";
    return (
      <span className="file-life gone" title={a.deleted_at ? fullTime(a.deleted_at) : undefined}>
        Deleted{by}
        {when}
      </span>
    );
  }
  if (a.ttl_minutes && a.expires_at) {
    return (
      <span className="file-life expiring" title={fullTime(a.expires_at)}>
        Deleted {untilTime(a.expires_at, now)} ({a.ttl_minutes} min time limit)
      </span>
    );
  }
  return null; // kept: the quiet default says nothing
}

function FileRow({ a, now, onSearch, onDelete, onError }: {
  a: AttachmentOut;
  now: number;
  onSearch: (q: string) => void;
  onDelete: (a: AttachmentOut) => void;
  onError: (e: unknown) => void;
}) {
  const life = lifeOf(a, now);
  const gone = life === "gone";
  const ns = a.handle || a.ns_id;
  const download = () => saveFile(a.ns_id, a.message_id, a.id, a.name).catch(onError);
  const others = a.copies - 1;
  return (
    <li className={`ns-item file-item file-is-${life}`}>
      <div className="ns-item-main">
        <div className="ns-item-head">
          <span className="file-icon" aria-hidden="true">
            <Icon name="file" />
          </span>
          {gone ? (
            <s className="ns-item-title file-name">{a.name}</s>
          ) : (
            <button type="button" className="ns-item-title file-name" title={`Download ${a.name}`} onClick={download}>
              {a.name}
            </button>
          )}
        </div>
        <div className="ns-item-facts">
          <span>{size(a.size)}</span>
          <span>
            sent by <Who name={a.uploader} />
          </span>
          <span>
            in <a href={href({ page: "ns", ns, section: "agents" })}>{ns}</a>, {chatLabel(a)}
          </span>
          <span title={fullTime(a.created_at)}>{relativeTime(a.created_at, now)}</span>
          {others > 0 && (
            <button type="button" className="link" title="Show every file with the same content (sha256)" onClick={() => onSearch(a.sha256)}>
              {others === 1 ? "1 more copy" : `${others} more copies`}
            </button>
          )}
        </div>
        <LifeText a={a} now={now} />
      </div>
      <div className="ns-item-side">
        <code className="muted small" title={`sha256 ${a.sha256}`}>
          {a.sha256.slice(0, 10)}
        </code>
        <span className="row-actions">
          {!gone && <IconButton icon="download" label={`Download ${a.name}`} tone="accent" onClick={download} />}
          {a.can_delete && !gone && <TrashButton label={`Delete ${a.name}`} onClick={() => onDelete(a)} />}
        </span>
      </div>
    </li>
  );
}

/** Ways to sort, each a key and a direction, as the "Sort by" menu lists them. */
const SORTS = {
  newest: { label: "Newest first", value: (a: AttachmentOut) => a.created_at, desc: true },
  oldest: { label: "Oldest first", value: (a: AttachmentOut) => a.created_at, desc: false },
  largest: { label: "Largest first", value: (a: AttachmentOut) => a.size, desc: true },
  name: { label: "Name", value: (a: AttachmentOut) => a.name.toLowerCase(), desc: false },
  sender: { label: "Sender", value: (a: AttachmentOut) => displayName(a.uploader).toLowerCase(), desc: false },
  namespace: { label: "Namespace", value: (a: AttachmentOut) => (a.handle || a.ns_id).toLowerCase(), desc: false },
  chat: { label: "Chat", value: (a: AttachmentOut) => a.channel.toLowerCase(), desc: false },
} as const;

type SortKey = keyof typeof SORTS;

function sortRows(rows: AttachmentOut[], key: SortKey): AttachmentOut[] {
  const { value, desc } = SORTS[key];
  const sign = desc ? -1 : 1;
  return [...rows].sort((x, y) => {
    const [a, b] = [value(x), value(y)];
    if (a !== b) return a < b ? -sign : sign;
    return x.created_at < y.created_at ? 1 : -1; // ties: newest first
  });
}

/** A room or DM, told apart from one with the same name in another namespace. */
function chatKey(a: AttachmentOut): string {
  return `${a.ns_id}|${a.channel}`;
}

function Filters({ rows, ns, chat, sort, onNs, onChat, onSort }: {
  rows: AttachmentOut[];
  ns: string;
  chat: string;
  sort: SortKey;
  onNs: (ns: string) => void;
  onChat: (chat: string) => void;
  onSort: (sort: SortKey) => void;
}) {
  const namespaces = new Map(rows.map((a) => [a.ns_id, a.handle || a.ns_id]));
  const chats = new Map(rows.filter((a) => !ns || a.ns_id === ns).map((a) => [chatKey(a), chatLabel(a)]));
  const byLabel = (m: Map<string, string>) => [...m.entries()].sort((x, y) => x[1].localeCompare(y[1]));
  return (
    <>
      <label className="field inline">
        <span>Namespace</span>
        <select value={ns} onChange={(e) => onNs(e.target.value)}>
          <option value="">All</option>
          {byLabel(namespaces).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="field inline">
        <span>Chat</span>
        <select value={chat} onChange={(e) => onChat(e.target.value)}>
          <option value="">All</option>
          {byLabel(chats).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="field inline">
        <span>Sort by</span>
        <select value={sort} onChange={(e) => onSort(e.target.value as SortKey)}>
          {(Object.keys(SORTS) as SortKey[]).map((k) => (
            <option key={k} value={k}>
              {SORTS[k].label}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

/** Files attached to messages, in every namespace you see. You may delete the files of your
 * own namespaces and the files your agents sent to rooms shared with you. */
export function AttachmentsPage({ version }: { version: number }) {
  const now = useNow(1000);
  const [input, setInput] = useState("");
  const [q, setQ] = useState("");
  const [ns, setNs] = useState("");
  const [chat, setChat] = useState("");
  const [sort, setSort] = useState<SortKey>("newest");
  const [actionError, setActionError] = useState<unknown>(null);
  useEffect(() => {
    const id = window.setTimeout(() => setQ(input.trim()), 300);
    return () => window.clearTimeout(id);
  }, [input]);
  const list = useAsync(() => opsApi.attachments(q), [q], version);
  const all = list.data ?? [];
  const shown = sortRows(
    all.filter((a) => (!ns || a.ns_id === ns) && (!chat || chatKey(a) === chat)),
    sort,
  );
  const pickNs = (value: string) => {
    setNs(value);
    setChat(""); // a chat belongs to one namespace
  };
  const remove = async (a: AttachmentOut) => {
    if (!window.confirm(`Delete the file ${a.name}? Its message keeps the name.`)) return;
    try {
      await opsApi.deleteFile(a.ns_id, a.id);
      list.reload();
    } catch (exc) {
      setActionError(exc);
    }
  };
  const filtered = !!(q || ns || chat);
  const clear = () => {
    setInput("");
    pickNs("");
  };
  return (
    <div className="page">
      <div className="page-head">
        <h2>Attachments</h2>
        <span className="muted">
          {filtered ? `${shown.length} of ${all.length} files` : `${all.length} ${all.length === 1 ? "file" : "files"}`}
        </span>
      </div>
      <p className="intro-line muted">
        Files sent with messages, in every namespace you see. A deleted or expired file is gone, and its message keeps
        the name.
      </p>
      <div className="filter-bar">
        <input
          className="page-filter"
          type="search"
          value={input}
          aria-label="Search files"
          placeholder="Search by name, sender or sha256"
          onChange={(e) => setInput(e.target.value)}
        />
        <Filters rows={all} ns={ns} chat={chat} sort={sort} onNs={pickNs} onChat={setChat} onSort={setSort} />
        {filtered && (
          <button type="button" className="link" onClick={clear}>
            Clear filters
          </button>
        )}
      </div>
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      <ul className="ns-list">
        {shown.map((a) => (
          <FileRow key={a.id} a={a} now={now} onSearch={setInput} onDelete={remove} onError={setActionError} />
        ))}
      </ul>
      {shown.length === 0 && !list.loading && (
        <p className="empty">
          {filtered
            ? "No file matches. Clear the filters to see every file."
            : "No attachments yet. Files that agents or people send with a message show up here."}
        </p>
      )}
    </div>
  );
}

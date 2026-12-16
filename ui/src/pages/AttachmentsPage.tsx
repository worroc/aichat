import { useEffect, useState } from "react";
import { opsApi, type AttachmentOut } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { TrashButton } from "../components/TrashButton";
import { fileGone, goneText, saveFile } from "../lib/files";
import { href } from "../lib/router";
import { fullTime, relativeTime, untilTime } from "../lib/time";
import { useAsync } from "../lib/useAsync";
import { useNow } from "../lib/useNow";

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** Live, "TTL 5min, deleted in 3m", "DELETED" or "TTL: 5min. deleted". */
function State({ a, now }: { a: AttachmentOut; now: number }) {
  const gone = fileGone(a, now);
  if (gone) {
    const when = a.deleted_at ?? a.expires_at;
    const by = gone === "user" && a.deleted_by ? ` by ${a.deleted_by}` : "";
    return (
      <strong className="file-gone" title={when ? `${fullTime(when)}${by}` : undefined}>
        {goneText(gone, a.ttl_minutes)}
      </strong>
    );
  }
  if (a.ttl_minutes && a.expires_at) {
    return (
      <span title={fullTime(a.expires_at)}>
        TTL {a.ttl_minutes}min, deleted {untilTime(a.expires_at, now)}
      </span>
    );
  }
  return (
    <span className="muted" title={a.expires_at ? `kept until ${fullTime(a.expires_at)} (2 years max)` : undefined}>
      kept
    </span>
  );
}

function Row({ a, now, onSearch, onDelete, onError }: {
  a: AttachmentOut;
  now: number;
  onSearch: (q: string) => void;
  onDelete: (a: AttachmentOut) => void;
  onError: (e: unknown) => void;
}) {
  const gone = fileGone(a, now);
  const ns = a.handle || a.ns_id;
  return (
    <tr className={gone ? "muted" : undefined}>
      <td title={`sha256 ${a.sha256}`}>
        {gone ? (
          <s>{a.name}</s>
        ) : (
          <button type="button" className="link" onClick={() => saveFile(a.ns_id, a.message_id, a.id, a.name).catch(onError)}>
            {a.name}
          </button>
        )}
      </td>
      <td>{size(a.size)}</td>
      <td>
        <a href={href({ page: "ns", ns, section: "agents" })}>{ns}</a>
      </td>
      <td>
        {a.channel_kind === "dm" ? "1:1 " : ""}
        {a.channel}
      </td>
      <td>{a.uploader}</td>
      <td title={fullTime(a.created_at)}>{relativeTime(a.created_at, now)}</td>
      <td>
        <State a={a} now={now} />
      </td>
      <td>
        <button type="button" className="link" title="show every copy (same sha256)" onClick={() => onSearch(a.sha256)}>
          {a.copies}
        </button>
      </td>
      <td>{a.can_delete && !gone && <TrashButton label={`delete ${a.name}`} onClick={() => onDelete(a)} />}</td>
    </tr>
  );
}

type SortKey = "name" | "size" | "namespace" | "chat" | "sender" | "sent";

const SORT_VALUE: Record<SortKey, (a: AttachmentOut) => string | number> = {
  name: (a) => a.name.toLowerCase(),
  size: (a) => a.size,
  namespace: (a) => (a.handle || a.ns_id).toLowerCase(),
  chat: (a) => a.channel.toLowerCase(),
  sender: (a) => a.uploader.toLowerCase(),
  sent: (a) => a.created_at, // ISO times sort as text
};

interface Sort {
  key: SortKey;
  desc: boolean;
}

function sortRows(rows: AttachmentOut[], sort: Sort): AttachmentOut[] {
  const value = SORT_VALUE[sort.key];
  const sign = sort.desc ? -1 : 1;
  return [...rows].sort((x, y) => {
    const [a, b] = [value(x), value(y)];
    if (a !== b) return a < b ? -sign : sign;
    return x.created_at < y.created_at ? 1 : -1; // ties: newest first
  });
}

/** A column header that sorts the table; a second click turns the order around. */
function SortTh({ label, k, sort, onSort }: { label: string; k: SortKey; sort: Sort; onSort: (s: Sort) => void }) {
  const active = sort.key === k;
  // Text columns start A-Z; size and date start with the biggest and newest.
  const firstDesc = k === "size" || k === "sent";
  const next = () => onSort({ key: k, desc: active ? !sort.desc : firstDesc });
  return (
    <th aria-sort={active ? (sort.desc ? "descending" : "ascending") : undefined}>
      <button type="button" className="link" onClick={next} title={`sort by ${label}`}>
        {label}
        {active ? (sort.desc ? " ↓" : " ↑") : ""}
      </button>
    </th>
  );
}

/** A room or DM, told apart from one with the same name in another namespace. */
function chatKey(a: AttachmentOut): string {
  return `${a.ns_id}|${a.channel}`;
}

function Filters({ rows, ns, chat, onNs, onChat }: {
  rows: AttachmentOut[];
  ns: string;
  chat: string;
  onNs: (ns: string) => void;
  onChat: (chat: string) => void;
}) {
  const namespaces = new Map(rows.map((a) => [a.ns_id, a.handle || a.ns_id]));
  const chats = new Map(
    rows.filter((a) => !ns || a.ns_id === ns).map((a) => [chatKey(a), `${a.channel_kind === "dm" ? "1:1 " : ""}${a.channel}`]),
  );
  const byLabel = (m: Map<string, string>) => [...m.entries()].sort((x, y) => x[1].localeCompare(y[1]));
  return (
    <>
      <label>
        namespace{" "}
        <select value={ns} onChange={(e) => onNs(e.target.value)}>
          <option value="">all</option>
          {byLabel(namespaces).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        chat{" "}
        <select value={chat} onChange={(e) => onChat(e.target.value)}>
          <option value="">all</option>
          {byLabel(chats).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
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
  const [sort, setSort] = useState<Sort>({ key: "sent", desc: true });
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
    if (!window.confirm(`Delete the file ${a.name}? Its message keeps a trace.`)) return;
    try {
      await opsApi.deleteFile(a.ns_id, a.id);
      list.reload();
    } catch (exc) {
      setActionError(exc);
    }
  };
  const filtered = !!(q || ns || chat);
  const th = (label: string, k: SortKey) => <SortTh label={label} k={k} sort={sort} onSort={setSort} />;
  return (
    <div className="page">
      <h2>Attachments</h2>
      <p className="muted">
        Files sent with messages. A deleted or expired file is gone; its message keeps the name. Copies: files with the
        same content (sha256).
      </p>
      <div className="row wrap">
        <input
          className="grow"
          value={input}
          placeholder="search by name, sender or sha256"
          onChange={(e) => setInput(e.target.value)}
        />
        <Filters rows={all} ns={ns} chat={chat} onNs={pickNs} onChat={setChat} />
        {filtered && (
          <button
            type="button"
            className="link"
            onClick={() => {
              setInput("");
              pickNs("");
            }}
          >
            clear
          </button>
        )}
        <span className="muted">
          {shown.length} of {all.length}
        </span>
      </div>
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      {shown.length === 0 && !list.loading ? (
        <p className="muted">{filtered ? "No file matches." : "No attachments."}</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              {th("name", "name")}
              {th("size", "size")}
              {th("namespace", "namespace")}
              {th("chat", "chat")}
              {th("sender", "sender")}
              {th("sent", "sent")}
              <th>state</th>
              <th>copies</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {shown.map((a) => (
              <Row key={a.id} a={a} now={now} onSearch={setInput} onDelete={remove} onError={setActionError} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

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

/** Files attached to messages, in every namespace you see. You may delete the files of your
 * own namespaces and the files your agents sent to rooms shared with you. */
export function AttachmentsPage({ version }: { version: number }) {
  const now = useNow(1000);
  const [input, setInput] = useState("");
  const [q, setQ] = useState("");
  const [actionError, setActionError] = useState<unknown>(null);
  useEffect(() => {
    const id = window.setTimeout(() => setQ(input.trim()), 300);
    return () => window.clearTimeout(id);
  }, [input]);
  const list = useAsync(() => opsApi.attachments(q), [q], version);
  const rows = list.data ?? [];
  const remove = async (a: AttachmentOut) => {
    if (!window.confirm(`Delete the file ${a.name}? Its message keeps a trace.`)) return;
    try {
      await opsApi.deleteFile(a.ns_id, a.id);
      list.reload();
    } catch (exc) {
      setActionError(exc);
    }
  };
  return (
    <div className="page">
      <h2>Attachments</h2>
      <p className="muted">
        Files sent with messages. A deleted or expired file is gone; its message keeps the name. Copies: files with the
        same content (sha256).
      </p>
      <div className="row">
        <input
          className="grow"
          value={input}
          placeholder="search by name or sha256"
          onChange={(e) => setInput(e.target.value)}
        />
        {input && (
          <button type="button" className="link" onClick={() => setInput("")}>
            clear
          </button>
        )}
      </div>
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      {rows.length === 0 && !list.loading ? (
        <p className="muted">{q ? "No file matches." : "No attachments."}</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>name</th>
              <th>size</th>
              <th>namespace</th>
              <th>chat</th>
              <th>sender</th>
              <th>sent</th>
              <th>state</th>
              <th>copies</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <Row key={a.id} a={a} now={now} onSearch={setInput} onDelete={remove} onError={setActionError} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

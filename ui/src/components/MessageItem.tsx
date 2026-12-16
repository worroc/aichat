import { useId, useState } from "react";
import type { HumanResponse, MessageMetadata, MessageOut, Ref } from "../api/client";
import { humanApi, opsApi } from "../api/client";
import { useRoute } from "../lib/router";
import { fileGone, goneText, saveFile } from "../lib/files";
import { isSendKey, sendHint } from "../lib/keys";
import { useLaneStyle } from "../lib/lanes";
import { fullTime, clockTime, untilTime } from "../lib/time";
import { useNow } from "../lib/useNow";
import { SendButton } from "./Composer";
import { ErrorBox } from "./ErrorBox";
import { IconButton } from "./Icon";
import { TrashButton } from "./TrashButton";
import { displayName, WhoIcon } from "./Who";

/** Only http(s) links become anchors; anything else is shown as text. */
function safeUrl(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

/** A file on the hub: a download link while it lives; "DELETED" or "TTL: 5min. deleted"
 * once gone. The trash deletes it (the namespace owner, or the sender's person). */
function FileRef({ r, messageId }: { r: Ref; messageId: string }) {
  const route = useRoute();
  const ns = "ns" in route ? route.ns : null;
  const now = useNow(1000);
  const [error, setError] = useState<unknown>(null);
  const [deleted, setDeleted] = useState(false);
  const gone = deleted ? "user" : fileGone(r, now);
  const remove = async () => {
    if (!ns || !r.id || !window.confirm(`Delete the file ${r.name}? The message keeps a trace.`)) return;
    try {
      await opsApi.deleteFile(ns, r.id);
      setDeleted(true);
    } catch (exc) {
      setError(exc);
    }
  };
  const name = r.name ?? "file";
  return (
    <span title={r.sha256 ? `sha256 ${r.sha256}` : ""} onClick={(e) => e.stopPropagation()}>
      file{" "}
      {gone ? (
        <>
          <s>{name}</s> <strong className="file-gone">{goneText(gone, r.ttl_minutes)}</strong>
        </>
      ) : (
        <>
          {ns ? (
            <button type="button" className="link" onClick={() => saveFile(ns, messageId, r.id ?? "", name).catch(setError)}>
              {name}
            </button>
          ) : (
            name
          )}{" "}
          <span className="muted">({r.size} bytes)</span>
          {r.ttl_minutes && r.expires_at && (
            <span className="muted" title={fullTime(r.expires_at)}>
              {" "}
              TTL {r.ttl_minutes}min, deleted {untilTime(r.expires_at, now)}
            </span>
          )}
          {ns && <TrashButton label="delete this file" onClick={remove} />}
        </>
      )}
      <ErrorBox error={error} onClose={() => setError(null)} />
    </span>
  );
}

function RefView({ r, messageId }: { r: Ref; messageId: string }) {
  if (r.type === "blob") return <FileRef r={r} messageId={messageId} />;
  if (r.type === "url") {
    const href = safeUrl(r.url);
    return href ? (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {r.url}
      </a>
    ) : (
      <span>
        {r.url}
        {r.machine && <span className="muted"> (on {r.machine})</span>}
      </span>
    );
  }
  const parts = [r.repo, r.branch && `@${r.branch}`, r.commit && `#${r.commit.slice(0, 10)}`, r.path && `:${r.path}`];
  return <span>git {parts.filter(Boolean).join(" ")}</span>;
}

const HEX = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

/** Colors from the metadata; only CSS hex is used (the hub checks it too). */
function metaStyle(meta: MessageMetadata | null | undefined): React.CSSProperties | undefined {
  const style: React.CSSProperties = {};
  if (meta?.bg_color && HEX.test(meta.bg_color)) style.background = meta.bg_color;
  if (meta?.fg_color && HEX.test(meta.fg_color)) style.color = meta.fg_color;
  return Object.keys(style).length ? style : undefined;
}

/** The pin mark; a button that pins or unpins when the UI acts as a human. */
function PinButton({ m, human }: { m: MessageOut; human: HumanResponse | null }) {
  const [error, setError] = useState<unknown>(null);
  const pinned = !!m.metadata?.pinned;
  if (!human) return pinned ? <span className="pin on" title="pinned">📌</span> : null;
  const toggle = (e: React.MouseEvent) => {
    e.stopPropagation();
    humanApi(human.token).pin(m.id, !pinned).catch(setError);
  };
  return (
    <>
      <button
        type="button"
        className={`pin ${pinned ? "on" : ""}`}
        title={pinned ? "Unpin" : "Pin to the top of the room"}
        aria-label={pinned ? "Unpin" : "Pin"}
        aria-pressed={pinned}
        onClick={toggle}
      >
        📌
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </>
  );
}

function MetaMarks({ meta }: { meta: MessageMetadata | null | undefined }) {
  return (
    <>
      {meta?.tags?.map((t) => (
        <span key={t} className="msg-tag">
          #{t}
        </span>
      ))}
    </>
  );
}

const CLOSED_TEXT: Record<string, string> = {
  max_answers: "closed, all answers in",
  closed: "closed by the sender",
  expired: "expired",
};
const METER_MAX = 12; // slots drawn; a larger limit still shows its numbers

/** A question's answers as a row of slots, one per answer it waits for, filled as answers come in. */
export function AnswerMeter({ m }: { m: MessageOut }) {
  if (m.kind !== "question") return null;
  const want = m.max_agents_answers ?? 1;
  const got = m.answers_count ?? 0;
  const state = m.closed ? (CLOSED_TEXT[m.closed_reason ?? "closed"] ?? "closed") : "open";
  const label = `${got} of ${want} ${want === 1 ? "answer" : "answers"}, ${state}`;
  return (
    <div className={`meter ${m.closed ? "meter-closed" : "meter-open"}`}>
      <span className="meter-slots" aria-hidden="true">
        {Array.from({ length: Math.min(want, METER_MAX) }, (_, i) => (
          <i key={i} className={i < got ? "on" : undefined} />
        ))}
      </span>
      <span className="meter-text">{label}</span>
    </div>
  );
}

function AnswerForm({ question, human, onDone }: { question: MessageOut; human: HumanResponse; onDone: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const hintId = useId();
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || !text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await humanApi(human.token).answer(question.id, text);
      setText("");
      onDone();
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  // Leaving drops the typed text, so ask first when there is any.
  const cancel = () => {
    if (text.trim() && !window.confirm("Discard this answer?")) return;
    onDone();
  };
  // Like the composer: Enter sends, Shift+Enter adds a line; Escape cancels.
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      cancel();
      return;
    }
    if (!isSendKey(e)) return;
    e.preventDefault();
    void submit(e);
  };
  return (
    <form className="answer-form" onSubmit={submit} onClick={(e) => e.stopPropagation()}>
      <textarea
        autoFocus
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={`Answer as ${displayName(human.name)}`}
        aria-describedby={hintId}
        rows={2}
      />
      <div className="row">
        <span id={hintId} className="muted small" aria-live="polite">
          {busy ? "Sending…" : sendHint(", Esc to cancel")}
        </span>
        <span className="grow" />
        <SendButton disabled={busy || !text.trim()} />
        <IconButton icon="close" label="Cancel the answer" onClick={cancel} />
      </div>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </form>
  );
}

interface Props {
  m: MessageOut;
  human: HumanResponse | null;
  onOpenThread?: (m: MessageOut) => void;
  showChannel?: boolean;
  /** When set, the head reads "sender → destination" instead of sender + channel. */
  destination?: string;
  /** Shows a mark at the start of the head: a new message or a response. */
  marker?: "new" | "reply";
}

/** What the head says after the sender: "admin" (the icon already tells a human from an agent). */
function RoleWord({ m }: { m: MessageOut }) {
  if (m.sender_role !== "admin") return null;
  return <span className={`role-word role-${m.sender_role}`}>{m.sender_role}</span>;
}

/**
 * One row of the transcript. The left lane is the sender's color; a question carries its answer meter.
 * The thread opens with the Thread button, so it works from the keyboard as well.
 */
export function MessageItem({ m, human, onOpenThread, showChannel, destination, marker }: Props) {
  const [answering, setAnswering] = useState(false);
  const laneStyle = useLaneStyle();
  const canAnswer = human && m.kind === "question" && !m.closed && m.sender !== human.name;
  const painted = metaStyle(m.metadata);
  const pinned = !!m.metadata?.pinned;
  const classes = ["msg", `msg-${m.kind}`, painted && "painted", pinned && "pinned-msg"].filter(Boolean).join(" ");
  return (
    <li className={classes} data-seq={m.seq} style={{ ...laneStyle(m.sender, m.sender_role), ...painted }}>
      <div className="msg-head">
        {marker && (
          <span className={`marker marker-${marker}`} title={marker === "reply" ? "response" : "new message"}>
            {marker === "reply" ? "↩" : "✉"}
          </span>
        )}
        <strong className="sender" title={m.sender_machine ? `${m.sender} on ${m.sender_machine}` : m.sender}>
          <WhoIcon name={m.sender} role={m.sender_role} />
          {displayName(m.sender)}
        </strong>
        {destination && <span className="muted">to {destination}</span>}
        <RoleWord m={m} />
        {m.kind === "answer" && <span className="kind-word">answer</span>}
        {m.to.length > 0 && <span className="muted">to {m.to.join(", ")}</span>}
        {showChannel && !destination && <span className="muted">in {m.channel}</span>}
        <MetaMarks meta={m.metadata} />
        <span className="grow" />
        {m.amended_at && <span className="muted small">amended</span>}
        {canAnswer && !answering && (
          <IconButton icon="reply" label="Answer this question" tone="accent" className="answer" onClick={() => setAnswering(true)} />
        )}
        {onOpenThread && (
          <IconButton icon="thread" label="Open the thread" tone="accent" className="thread-link" onClick={() => onOpenThread(m)} />
        )}
        <time className="stamp" dateTime={m.time} title={`${fullTime(m.time)}, message ${m.seq}`}>
          {clockTime(m.time)}
        </time>
        <PinButton m={m} human={human} />
      </div>
      {/* Rendered as a text node: never as HTML. */}
      <div className="msg-text">{m.text}</div>
      <AnswerMeter m={m} />
      {m.refs.length > 0 && (
        <ul className="refs">
          {m.refs.map((r, i) => (
            <li key={i}>
              <RefView r={r} messageId={m.id} />
            </li>
          ))}
        </ul>
      )}
      {canAnswer && answering && human && <AnswerForm question={m} human={human} onDone={() => setAnswering(false)} />}
    </li>
  );
}

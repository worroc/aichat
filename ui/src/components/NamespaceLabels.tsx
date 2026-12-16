import { useState } from "react";
import { opsApi, type NamespaceOut } from "../api/client";
import { useAsync } from "../lib/useAsync";
import { CopyButton } from "./CopyButton";
import { ErrorBox } from "./ErrorBox";
import { IconButton } from "./Icon";
import { TITLE_MAX } from "../lib/limits";

/** "neocloud-flex, design ab#1" -> ["neocloud-flex", "design", "ab#1"]; the hub checks and lowercases them. */
export function parseTags(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((t) => t.trim())
    .filter(Boolean);
}

export function TagChips({ tags }: { tags: string[] }) {
  return (
    <>
      {tags.map((t) => (
        <span key={t} className="tag">
          {t}
        </span>
      ))}
    </>
  );
}

/** "blue-raccoon — flex: plan the design"; the handle alone when there is no title. */
export function namespaceLabel(ns: NamespaceOut): string {
  const handle = ns.handle || ns.id;
  return ns.title ? `${handle} — ${ns.title}` : handle;
}

function LabelsView({ ns, onEdit }: { ns: NamespaceOut; onEdit: () => void }) {
  return (
    <>
      <div className="row wrap">
        <h2 className="ns-title">
          <code>{ns.handle || "-"}</code> {ns.title || <span className="muted">(no title)</span>}
        </h2>
        <TagChips tags={ns.tags} />
        <IconButton icon="edit" label="Edit the title, tags and description" tone="accent" onClick={onEdit} />
      </div>
      {ns.description && <div className="muted">{ns.description}</div>}
      <div className="muted small row">
        id <code title={ns.id}>{ns.id}</code> <CopyButton text={ns.id} label="Copy the namespace id" />
      </div>
    </>
  );
}

function LabelsForm({ ns, onDone }: { ns: NamespaceOut; onDone: () => void }) {
  const [title, setTitle] = useState(ns.title);
  const [tags, setTags] = useState(ns.tags.join(" "));
  const [description, setDescription] = useState(ns.description);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await opsApi.updateNamespace(ns.id, { title, tags: parseTags(tags), description });
      onDone();
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="row wrap" onSubmit={save}>
      <code>{ns.handle}</code>
      <label>
        title <input value={title} maxLength={TITLE_MAX} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label title="separate with spaces or commas">
        tags <input value={tags} onChange={(e) => setTags(e.target.value)} />
      </label>
      <label className="grow">
        description{" "}
        <input value={description} maxLength={200} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <button type="submit" disabled={busy}>
        Save
      </button>
      <button type="button" className="link" onClick={onDone}>
        cancel
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </form>
  );
}

/** The namespace page header: handle, title, tags, description; edits them in place (PATCH). */
export function NamespaceHeader({ ns, version }: { ns: string; version: number }) {
  const { data, error, reload } = useAsync(() => opsApi.namespace(ns), [ns], version);
  const [editing, setEditing] = useState(false);
  if (!data) return <ErrorBox error={error} />;
  const done = () => {
    setEditing(false);
    reload();
  };
  return (
    <header className="card ns-header">
      {editing ? <LabelsForm ns={data} onDone={done} /> : <LabelsView ns={data} onEdit={() => setEditing(true)} />}
    </header>
  );
}

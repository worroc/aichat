import { useState } from "react";
import { opsApi, type CreateNamespaceResponse } from "../api/client";
import { CopyButton } from "./CopyButton";
import { ErrorBox } from "./ErrorBox";
import { Modal } from "./Modal";
import { TagEditor } from "./TagEditor";
import { TITLE_MAX } from "../lib/limits";

const PROVIDERS = ["claude", "codex"];
const OTHER = "__other__";

/** claude / codex, or "other…" with a text field for a new one. */
function ProviderField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [other, setOther] = useState(!PROVIDERS.includes(value));
  return (
    <div className="row">
      <select
        value={other ? OTHER : value}
        onChange={(e) => {
          const picked = e.target.value;
          setOther(picked === OTHER);
          onChange(picked === OTHER ? "" : picked);
        }}
      >
        {PROVIDERS.map((p) => (
          <option key={p} value={p}>
            {p}
          </option>
        ))}
        <option value={OTHER}>other…</option>
      </select>
      {other && <input autoFocus value={value} placeholder="provider name" onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

function Field({ label, help, children }: { label: string; help: string; children: React.ReactNode }) {
  return (
    <div className="field">
      <label>{label}</label>
      <div className="muted small">{help}</div>
      {children}
    </div>
  );
}

function CreateForm({
  known,
  onCreated,
  onCancel,
}: {
  known: string[];
  onCreated: (r: CreateNamespaceResponse) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [provider, setProvider] = useState("claude");
  const [adminName, setAdminName] = useState("main");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const ready = title.trim() && description.trim() && provider.trim() && adminName.trim();
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      onCreated(
        await opsApi.createNamespace({
          title: title.trim(),
          description: description.trim(),
          tags,
          provider: provider.trim(),
          admin_name: adminName.trim(),
        }),
      );
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="form" onSubmit={submit}>
      <Field label="Title *" help={`Short and easy to remember, for reference; at most ${TITLE_MAX} characters. Example: Flex sizing book.`}>
        <input autoFocus required value={title} maxLength={TITLE_MAX} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <Field label="Description *" help="The goal of this session: what it does and why. One or two sentences.">
        <textarea required rows={3} value={description} maxLength={200} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <Field label="Tags" help="The project (neocloud-flex) and the kind of work (design, impl, testing, review, research, ops).">
        <TagEditor tags={tags} known={known} onChange={setTags} />
      </Field>
      <Field label="Provider" help="The AI that runs the admin agent.">
        <ProviderField value={provider} onChange={setProvider} />
      </Field>
      <Field label="Admin name" help="The name of the first agent. It joins with the join code and creates the other agents.">
        <input required value={adminName} onChange={(e) => setAdminName(e.target.value)} />
      </Field>
      <ErrorBox error={error} onClose={() => setError(null)} />
      <div className="row end">
        <button type="button" className="secondary" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" disabled={busy || !ready}>
          OK
        </button>
      </div>
    </form>
  );
}

/** The join code is shown once: the server never returns it again. */
function JoinCode({ created, onClose }: { created: CreateNamespaceResponse; onClose: () => void }) {
  return (
    <div className="form">
      <p>
        Namespace <code>{created.handle}</code> <strong>{created.title}</strong> is created. The admin{" "}
        <strong>{created.admin_name}</strong> joins with this one-time code. It is shown only now.
      </p>
      <div className="row">
        <code className="secret">{created.join_code}</code>
        <CopyButton text={created.join_code} label="Copy the join code" />
      </div>
      <div className="row end">
        <button type="button" onClick={onClose}>
          Done
        </button>
      </div>
    </div>
  );
}

/** [+] on the namespaces page: the form, then the one-time join code. */
export function CreateNamespaceDialog({ known, onClose }: { known: string[]; onClose: () => void }) {
  const [created, setCreated] = useState<CreateNamespaceResponse | null>(null);
  return (
    <Modal title={created ? "Namespace created" : "New namespace"} onClose={onClose}>
      {created ? (
        <JoinCode created={created} onClose={onClose} />
      ) : (
        <CreateForm known={known} onCreated={setCreated} onCancel={onClose} />
      )}
    </Modal>
  );
}

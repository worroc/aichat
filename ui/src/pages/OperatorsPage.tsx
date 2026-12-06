import { useState } from "react";
import { opsApi, type CreateOperatorResponse } from "../api/client";
import { CopyButton } from "../components/CopyButton";
import { ErrorBox } from "../components/ErrorBox";
import { useAsync } from "../lib/useAsync";
import { TrashButton } from "../components/TrashButton";

/** Same rule as the server (operators.py NAME_RE). */
const NAME_PATTERN = "[a-z0-9][a-z0-9_.\\-]{0,31}";

function AddOperator({ onCreated }: { onCreated: (r: CreateOperatorResponse) => void }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onCreated(await opsApi.createOperator(name.trim()));
      setName("");
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="card row wrap" onSubmit={submit}>
      <label>
        name{" "}
        <input
          value={name}
          pattern={NAME_PATTERN}
          title="a-z, 0-9, '_', '.', '-'; max 32; starts with a letter or digit"
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <button type="submit" disabled={busy || !name.trim()}>
        Add operator
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </form>
  );
}

/** The key is shown once: the hub keeps only its hash. */
function NewKey({ created, onClose }: { created: CreateOperatorResponse; onClose: () => void }) {
  return (
    <div className="card highlight">
      <p>
        Operator key for <strong>{created.name}</strong>. Copy it now and give it over a private channel.{" "}
        <strong>It cannot be shown again.</strong> They put it in <code>~/.config/aichat/operator_key</code> or{" "}
        <code>$AICHAT_OPERATOR_KEY</code>, or sign in to this UI with it.
      </p>
      <div className="row">
        <code className="secret">{created.key}</code>
        <CopyButton text={created.key} />
        <button className="link" onClick={onClose}>
          done
        </button>
      </div>
    </div>
  );
}

function RevokeButton({ name, onDone, onError }: { name: string; onDone: () => void; onError: (exc: unknown) => void }) {
  const [busy, setBusy] = useState(false);
  const revoke = async () => {
    if (!window.confirm(`Revoke the operator key of ${name}? It stops working at once.`)) return;
    setBusy(true);
    try {
      await opsApi.removeOperator(name);
      onDone();
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <TrashButton label="Revoke key" disabled={busy} onClick={revoke} />
  );
}

export function OperatorsPage() {
  const me = useAsync(() => opsApi.whoami(), []);
  const list = useAsync(() => opsApi.operators(), []);
  const [created, setCreated] = useState<CreateOperatorResponse | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const isMain = me.data?.main === true;
  const onCreated = (r: CreateOperatorResponse) => {
    setCreated(r);
    list.reload();
  };
  return (
    <div className="page">
      <h2>Operators</h2>
      <p className="muted">
        Personal operator keys, one per person, so nobody needs the main key. Signed in as{" "}
        <strong>{me.data ? (me.data.main ? "the main key" : me.data.operator) : "…"}</strong>.
      </p>
      <ErrorBox error={me.error} />
      {me.data && !isMain && (
        <p className="card">Read only: only the main operator key may add or revoke operator keys.</p>
      )}
      {isMain && (created ? <NewKey created={created} onClose={() => setCreated(null)} /> : <AddOperator onCreated={onCreated} />)}
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      <table className="table">
        <thead>
          <tr>
            <th>name</th>
            {isMain && <th></th>}
          </tr>
        </thead>
        <tbody>
          {(list.data ?? []).map((o) => (
            <tr key={o.name}>
              <td>
                {o.name}
                {me.data && !me.data.main && me.data.operator === o.name && <span className="muted"> (you)</span>}
              </td>
              {isMain && (
                <td>
                  <RevokeButton name={o.name} onDone={list.reload} onError={setActionError} />
                </td>
              )}
            </tr>
          ))}
          {list.data && list.data.length === 0 && (
            <tr>
              <td colSpan={2} className="muted">
                no personal operator keys yet
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

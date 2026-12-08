import { useState } from "react";
import { opsApi, KEY_NAME_PATTERN, type CreateKeyResponse } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { NewSecret } from "../components/NewSecret";
import { TrashButton } from "../components/TrashButton";
import { relativeTime } from "../lib/time";
import { useAsync } from "../lib/useAsync";
import { useNow } from "../lib/useNow";

function AddKey({ onCreated }: { onCreated: (r: CreateKeyResponse) => void }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onCreated(await opsApi.addKey(name.trim()));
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
        key name{" "}
        <input
          value={name}
          placeholder="laptop"
          pattern={KEY_NAME_PATTERN}
          title="letters, 0-9, '_', '.', '-'; max 32; saved in lowercase"
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <button type="submit" disabled={busy || !name.trim()}>
        Add key
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </form>
  );
}

/** Your own keys: one per machine is a good habit; the last one cannot be revoked. */
export function KeysPage() {
  const now = useNow();
  const me = useAsync(() => opsApi.whoami(), []);
  const list = useAsync(() => opsApi.keys(), []);
  const [created, setCreated] = useState<CreateKeyResponse | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const keys = list.data ?? [];
  const revoke = async (name: string) => {
    const self = me.data?.key === name ? " This is the key you are signed in with: you will be signed out." : "";
    if (!window.confirm(`Revoke key ${name}? It stops working at once.${self}`)) return;
    try {
      await opsApi.removeKey(name);
      list.reload();
    } catch (exc) {
      setActionError(exc);
    }
  };
  return (
    <div className="page">
      <h2>My keys</h2>
      <p className="muted">Your operator keys. Use one key per machine, so you can revoke one without the others.</p>
      {created ? (
        <NewSecret
          title={
            <>
              New key <strong>{created.name}</strong>.
            </>
          }
          secret={created.key}
          onClose={() => setCreated(null)}
        />
      ) : (
        <AddKey
          onCreated={(r) => {
            setCreated(r);
            list.reload();
          }}
        />
      )}
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      <table className="table">
        <thead>
          <tr>
            <th>name</th>
            <th>created</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => (
            <tr key={k.name}>
              <td>
                {k.name}
                {me.data?.key === k.name && <span className="muted"> (this browser)</span>}
              </td>
              <td title={k.created_at}>{relativeTime(k.created_at, now)}</td>
              <td className="row-actions">
                <TrashButton
                  label={keys.length === 1 ? "The last key cannot be revoked" : `Revoke key ${k.name}`}
                  disabled={keys.length === 1}
                  onClick={() => revoke(k.name)}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

import { useState } from "react";
import {
  opsApi,
  PERSON_NAME_PATTERN,
  type CreatePersonResponse,
} from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { NewSecret } from "../components/NewSecret";
import { TrashButton } from "../components/TrashButton";
import { useAsync } from "../lib/useAsync";

const NAME_HELP =
  "a-z, 0-9, '_', '.', '-'; max 32; starts with a letter or digit";

function AddPerson({
  onCreated,
}: {
  onCreated: (r: CreatePersonResponse) => void;
}) {
  const [name, setName] = useState("");
  const [keyName, setKeyName] = useState("default");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onCreated(
        await opsApi.addPerson(name.trim(), keyName.trim() || "default"),
      );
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
          pattern={PERSON_NAME_PATTERN}
          title={NAME_HELP}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        first key name{" "}
        <input
          value={keyName}
          pattern={PERSON_NAME_PATTERN}
          title={NAME_HELP}
          onChange={(e) => setKeyName(e.target.value)}
        />
      </label>
      <button type="submit" disabled={busy || !name.trim()}>
        Add person
      </button>
      <ErrorBox error={error} onClose={() => setError(null)} />
    </form>
  );
}

/** Ask before a remove. With namespaces, the name must be typed: they are deleted forever. */
function confirmRemove(name: string, owned: number): boolean {
  if (owned === 0)
    return window.confirm(
      `Remove ${name}? Their keys stop working at once. They own no namespace.`,
    );
  const text =
    `${name} owns ${owned} namespace${owned === 1 ? "" : "s"}. Removing ${name} deletes ` +
    `${owned === 1 ? "it" : "all of them"} FOREVER, with every agent, room and message. This cannot be undone.\n\n` +
    `Lost keys? Cancel and use "reset key" instead.\n\nType ${name} to remove:`;
  return window.prompt(text)?.trim() === name;
}

function RemoveButton(props: {
  name: string;
  owned: number;
  onDone: () => void;
  onError: (exc: unknown) => void;
}) {
  const { name, onDone, onError } = props;
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    if (!confirmRemove(name, props.owned)) return;
    setBusy(true);
    try {
      await opsApi.removePerson(name);
      onDone();
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <TrashButton label={`Remove ${name}`} disabled={busy} onClick={remove} />
  );
}

function ResetButton(props: {
  name: string;
  onDone: (r: CreatePersonResponse) => void;
  onError: (exc: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const reset = async () => {
    const text =
      `Reset the keys of ${props.name}? All their keys stop working at once, and you get one new key to give them. ` +
      "Their namespaces stay. The reset is written to the audit log of their namespaces.";
    if (!window.confirm(text)) return;
    setBusy(true);
    try {
      props.onDone(await opsApi.resetPerson(props.name));
    } catch (exc) {
      props.onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <button
      type="button"
      className="link small"
      disabled={busy}
      onClick={reset}
      title="for a person who lost their keys"
    >
      reset key
    </button>
  );
}

/** The main key's only page: add and remove people. It never sees their namespaces. */
export function PeoplePage() {
  const list = useAsync(() => opsApi.people(), []);
  const [created, setCreated] = useState<CreatePersonResponse | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const onCreated = (r: CreatePersonResponse) => {
    setCreated(r);
    list.reload();
  };
  return (
    <div className="page">
      <h2>People</h2>
      <p className="muted">
        Each person signs in with their own key and sees only their own
        namespaces. The main key manages people only: it sees no namespace. Lost
        keys? Use <strong>reset key</strong>, not remove: remove deletes
        everything the person owns.
      </p>
      {created ? (
        <NewSecret
          title={
            <>
              Key <strong>{created.key_name}</strong> of{" "}
              <strong>{created.name}</strong>. Give it to them over a private
              channel.
            </>
          }
          secret={created.key}
          onClose={() => setCreated(null)}
        />
      ) : (
        <AddPerson onCreated={onCreated} />
      )}
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      <table className="table">
        <thead>
          <tr>
            <th>name</th>
            <th>namespaces</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {(list.data ?? []).map((p) => (
            <tr key={p.name}>
              <td>{p.name}</td>
              <td>{p.namespaces ?? 0}</td>
              <td className="row-actions">
                <ResetButton
                  name={p.name}
                  onDone={onCreated}
                  onError={setActionError}
                />{" "}
                <RemoveButton
                  name={p.name}
                  owned={p.namespaces ?? 0}
                  onDone={list.reload}
                  onError={setActionError}
                />
              </td>
            </tr>
          ))}
          {list.data && list.data.length === 0 && (
            <tr>
              <td colSpan={3} className="muted">
                nobody yet
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

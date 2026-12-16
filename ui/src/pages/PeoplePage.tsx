import { useState } from "react";
import {
  KEY_NAME_PATTERN,
  opsApi,
  PERSON_NAME_PATTERN,
  type CreatePersonResponse,
  type OperatorWhoAmI,
  type PersonOut,
  type PersonRole,
} from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { NewSecret } from "../components/NewSecret";
import { IconButton } from "../components/Icon";
import { TrashButton } from "../components/TrashButton";
import { useAsync } from "../lib/useAsync";

const KEY_HELP = "letters, 0-9, '_', '.', '-'; max 32; saved in lowercase";
const NAME_HELP = "a-z, 0-9, '_', '.', '-'; max 32; starts with a letter or digit";

type OnError = (exc: unknown) => void;

/** Runs one action with a busy flag; errors go to the page's error box. */
function useAction(onError: OnError) {
  const [busy, setBusy] = useState(false);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (exc) {
      onError(exc);
    } finally {
      setBusy(false);
    }
  };
  return { busy, run };
}

function AddPerson({ onCreated, onError }: { onCreated: (r: CreatePersonResponse) => void; onError: OnError }) {
  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [keyName, setKeyName] = useState("default");
  const { busy, run } = useAction(onError);
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const body = {
        name: name.trim(),
        key_name: keyName.trim() || "default",
        display_name: displayName,
        email,
      };
      onCreated(await opsApi.addPerson(body));
      setName("");
      setDisplayName("");
      setEmail("");
    });
  };
  return (
    <form className="card add-person" onSubmit={submit}>
      <h3>Add a person</h3>
      <div className="field-row">
        <label className="field">
          <span>Name</span>
          <input
            value={name}
            required
            pattern={PERSON_NAME_PATTERN}
            title={NAME_HELP}
            placeholder="antonio"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Display name</span>
          <input value={displayName} placeholder="Antonio Rossi" onChange={(e) => setDisplayName(e.target.value)} />
        </label>
        <label className="field">
          <span>Email</span>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span>First key name</span>
          <input value={keyName} pattern={KEY_NAME_PATTERN} title={KEY_HELP} onChange={(e) => setKeyName(e.target.value)} />
        </label>
        <button type="submit" disabled={busy || !name.trim()}>
          Add person
        </button>
      </div>
    </form>
  );
}

/** Ask before a remove. With namespaces, the name must be typed: they are deleted forever. */
function confirmRemove(name: string, owned: number): boolean {
  if (owned === 0) return window.confirm(`Remove ${name}? Their keys stop working at once. They own no namespace.`);
  const text =
    `${name} owns ${owned} namespace${owned === 1 ? "" : "s"}. Removing ${name} deletes ` +
    `${owned === 1 ? "it" : "all of them"} FOREVER, with every agent, room and message. This cannot be undone.\n\n` +
    `Lost keys? Cancel and use "reset key" instead.\n\nType ${name} to remove:`;
  return window.prompt(text)?.trim() === name;
}

const RESET_TEXT = (name: string) =>
  `Reset the keys of ${name}? All their keys stop working at once, and you get one new key to give them. ` +
  "Their namespaces stay. The reset is written to the audit log of their namespaces.";

const RESET_SELF_TEXT =
  "Reset your own keys? All your keys stop working at once, on every machine. This tab switches to the " +
  "new key. Copy it when it is shown: it is shown once. Lost it? Ask another admin to reset your keys.";

const ROLE_HELP: Record<PersonRole, string> = {
  admin: "adds, edits, resets and removes people",
  audit: "reads the people log",
};

/** The main key ticks a role on or off; everyone else sees only who has it. */
function RoleCell({ person: p, role, me, onChanged, onError }: Omit<RowProps, "onKey"> & { role: PersonRole }) {
  const { busy, run } = useAction(onError);
  const toggle = () =>
    run(async () => {
      await opsApi.setRoles(p.name, { [role]: !p[role] });
      onChanged();
    });
  if (!me.main) return <td>{p[role] && <span className="role-word">{role}</span>}</td>;
  return (
    <td>
      <input
        type="checkbox"
        checked={!!p[role]}
        disabled={busy}
        onChange={toggle}
        title={ROLE_HELP[role]}
        aria-label={`${role} for ${p.name}`}
      />
    </td>
  );
}

interface RowProps {
  person: PersonOut;
  me: OperatorWhoAmI;
  onChanged: () => void;
  onKey: (r: CreatePersonResponse) => void;
  onError: OnError;
}

function PersonRow({ person: p, me, onChanged, onKey, onError }: RowProps) {
  const manages = !!me.admin;
  const self = me.person === p.name;
  const [editing, setEditing] = useState(false);
  const [displayName, setDisplayName] = useState(p.display_name ?? "");
  const [email, setEmail] = useState(p.email ?? "");
  const { busy, run } = useAction(onError);
  const save = () =>
    run(async () => {
      await opsApi.updatePerson(p.name, { display_name: displayName, email });
      setEditing(false);
      onChanged();
    });
  const reset = () =>
    window.confirm(self ? RESET_SELF_TEXT : RESET_TEXT(p.name)) &&
    run(async () => {
      onKey(await opsApi.resetPerson(p.name));
    });
  const remove = () =>
    confirmRemove(p.name, p.namespaces ?? 0) &&
    run(async () => {
      await opsApi.removePerson(p.name);
      onChanged();
    });
  return (
    <tr className={self ? "you-row" : undefined}>
      <td>
        <strong className="person-name">{p.name}</strong>
        {self && <span className="you-word">you</span>}
      </td>
      <td>
        {editing ? (
          <input aria-label="Display name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        ) : (
          p.display_name
        )}
      </td>
      <td>
        {editing ? (
          <input aria-label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        ) : (
          p.email && <a href={`mailto:${p.email}`}>{p.email}</a>
        )}
      </td>
      {manages && <td>{p.namespaces ?? 0}</td>}
      <RoleCell person={p} role="admin" me={me} onChanged={onChanged} onError={onError} />
      <RoleCell person={p} role="audit" me={me} onChanged={onChanged} onError={onError} />
      {manages && (
        <td className="row-actions">
          {editing ? (
            <>
              <IconButton icon="check" label={`Save ${p.name}`} tone="primary" disabled={busy} onClick={save} />
              <IconButton icon="close" label="Cancel editing" onClick={() => setEditing(false)} />
            </>
          ) : (
            <IconButton
              icon="edit"
              label={`Edit ${p.name}`}
              tone="accent"
              onClick={() => {
                setDisplayName(p.display_name ?? "");
                setEmail(p.email ?? "");
                setEditing(true);
              }}
            />
          )}
          <IconButton
            icon="key"
            label={self ? "Reset your key: replace all your keys with one new key" : `Reset the key of ${p.name}, who lost their keys`}
            tone="accent"
            disabled={busy}
            onClick={reset}
          />
          {!self && <TrashButton label={`Remove ${p.name}`} disabled={busy} onClick={remove} />}
        </td>
      )}
    </tr>
  );
}

function Intro({ me }: { me: OperatorWhoAmI }) {
  if (me.main)
    return (
      <p className="muted">
        Each person signs in with their own key and sees only their own namespaces. The main key manages people only: it
        sees no namespace. Tick <strong>admin</strong> to let a person manage people too, and <strong>audit</strong> to
        let a person read the people log; the two are independent. Lost keys? Use <strong>reset key</strong>, not
        remove: remove deletes everything the person owns.
      </p>
    );
  if (me.admin)
    return (
      <p className="muted">
        You are an admin: you add, edit, reset and remove people. You may reset your own keys, but not remove yourself.
        You still see only your own namespaces. Lost keys? Use <strong>reset key</strong>, not remove: remove deletes
        everything the person owns.
      </p>
    );
  return <p className="muted">The people on this hub: whom you can invite to a room.</p>;
}

/** People: everyone sees the list; the main key and admins manage it. */
export function PeoplePage({
  me,
  onOwnKey,
}: {
  me: OperatorWhoAmI;
  onOwnKey?: (key: string, keyName: string) => void;
}) {
  const list = useAsync(() => opsApi.people(), []);
  const [created, setCreated] = useState<CreatePersonResponse | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const manages = !!me.admin;
  const onKey = (r: CreatePersonResponse) => {
    if (r.name === me.person) onOwnKey?.(r.key, r.key_name); // the old key is dead: switch first
    setCreated(r);
    list.reload();
  };
  const columns = manages ? 7 : 5;
  return (
    <div className="page">
      <h2>People</h2>
      <div className="intro">
        <Intro me={me} />
      </div>
      {created ? (
        <NewSecret
          title={
            <>
              {created.name === me.person ? (
                <>
                  Your new key <strong>{created.key_name}</strong>. This tab uses it now. Copy it for your other
                  machines: your old keys stopped.
                </>
              ) : (
                <>
                  Key <strong>{created.key_name}</strong> of <strong>{created.name}</strong>. Give it to them over a
                  private channel.
                </>
              )}
            </>
          }
          secret={created.key}
          onClose={() => setCreated(null)}
        />
      ) : (
        manages && <AddPerson onCreated={onKey} onError={setActionError} />
      )}
      <ErrorBox error={list.error} />
      <ErrorBox error={actionError} onClose={() => setActionError(null)} />
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Display name</th>
            <th>Email</th>
            {manages && <th>Namespaces</th>}
            <th title={ROLE_HELP.admin}>Admin</th>
            <th title={ROLE_HELP.audit}>Audit</th>
            {manages && (
              <th>
                <span className="visually-hidden">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {(list.data ?? []).map((p) => (
            <PersonRow key={p.name} person={p} me={me} onChanged={list.reload} onKey={onKey} onError={setActionError} />
          ))}
          {list.data && list.data.length === 0 && (
            <tr>
              <td colSpan={columns} className="muted">
                {manages ? "No people yet. Add the first person above." : "No people yet."}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

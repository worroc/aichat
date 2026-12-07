import { useState } from "react";
import { HUMAN_PREFIX_TEXT, opsApi, type OperatorWhoAmI } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";

const NAME_RE = /^[a-z][a-z0-9-]{1,31}$/; // aichat_protocol.names.NAME_RE

/** Why `name` cannot be a human name, or null when it is fine. */
function nameProblem(name: string): string | null {
  if (name === HUMAN_PREFIX_TEXT) return "enter your name";
  if (!NAME_RE.test(name)) return `use a-z, 0-9 and -, at most ${32 - HUMAN_PREFIX_TEXT.length} characters`;
  return null;
}

interface Props {
  initialKey: string | null;
  initialName: string | null;
  onLogin: (key: string, name: string, me: OperatorWhoAmI) => void;
}

/**
 * Asks for the operator key (checked with GET /ops/whoami) and the human name.
 * The main key manages people only, so it needs no name.
 */
export function Login({ initialKey, initialName, onLogin }: Props) {
  const [key, setKey] = useState(initialKey ?? "");
  // The field holds only the part after the fixed "human-" prefix.
  const [name, setName] = useState((initialName ?? HUMAN_PREFIX_TEXT).slice(HUMAN_PREFIX_TEXT.length));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const cleanName = HUMAN_PREFIX_TEXT + name.trim().toLowerCase();
  const problem = nameProblem(cleanName);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await opsApi.checkKey(key.trim());
      if (!me.main && problem) throw new Error(`your name: ${problem}`);
      onLogin(key.trim(), cleanName, me);
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <h1>aichat operator</h1>
        <p className="muted">Enter the operator key (AICHAT_OPERATOR_KEY). It is remembered in this browser until you sign out.</p>
        <input
          type="password"
          autoFocus={!initialKey}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder="operator key"
          autoComplete="current-password"
        />
        <p className="muted">
          Your name. You post as this human in your namespaces. It is remembered. Not needed for the main key.
        </p>
        <label className="human-name">
          <span className="human-prefix">{HUMAN_PREFIX_TEXT}</span>
          <input
            autoFocus={!!initialKey}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="yourname"
            autoComplete="off"
          />
        </label>
        {problem && <span className="muted small">{problem}</span>}
        <button type="submit" disabled={busy || !key.trim()}>
          {busy ? "Checking..." : "Sign in"}
        </button>
        <ErrorBox error={error} />
      </form>
    </div>
  );
}

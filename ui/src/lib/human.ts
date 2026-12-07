// The human the UI acts as.
// - The name is asked once at login and kept in localStorage (it is not a secret).
// - The token is per namespace, made on demand and kept in sessionStorage.
import { useEffect, useState } from "react";
import { opsApi, type HumanResponse } from "../api/client";

const NAME_KEY = "aichat.humanName";
const tokenKey = (ns: string) => `aichat.human.${ns}`;

export function getHumanName(): string | null {
  try {
    return localStorage.getItem(NAME_KEY);
  } catch {
    return null;
  }
}

export function setHumanName(name: string | null): void {
  try {
    if (name) localStorage.setItem(NAME_KEY, name);
    else localStorage.removeItem(NAME_KEY);
  } catch {
    // Storage blocked: the name lives only in memory for this page.
  }
}

/** Forgets every cached human token: on sign in, sign out, and after leaving a shared namespace. */
export function clearHumanTokens(): void {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith("aichat.human.")) sessionStorage.removeItem(key);
    }
  } catch {
    // Storage blocked: nothing is cached.
  }
}

/** Forgets the cached token of one namespace (it got 401). */
export function forgetHuman(ns: string): void {
  try {
    sessionStorage.removeItem(tokenKey(ns));
  } catch {
    // Storage blocked: nothing is cached.
  }
}

/** The cached token for `ns`, only when it was made for `name`; a guest seat's name is picked by the hub. */
function load(ns: string, name: string, guest: boolean): HumanResponse | null {
  const raw = sessionStorage.getItem(tokenKey(ns));
  if (!raw) return null;
  try {
    const human = JSON.parse(raw) as HumanResponse;
    return guest || human.name === name ? human : null;
  } catch {
    return null;
  }
}

function save(ns: string, human: HumanResponse): void {
  sessionStorage.setItem(tokenKey(ns), JSON.stringify(human));
}

interface Result {
  ns: string;
  name: string;
  human: HumanResponse | null;
  error: unknown;
}

/**
 * Acts as `name` in `ns`: uses the cached token or asks the hub for one.
 * `guest`: the namespace is shared with you (the hub gives your guest seat, whatever the name);
 * null while that is not known yet (nothing is asked then).
 */
export function useHuman(
  ns: string,
  name: string,
  guest: boolean | null,
): { human: HumanResponse | null; error: unknown } {
  const [result, setResult] = useState<Result>(() => ({ ns, name, human: null, error: null }));

  useEffect(() => {
    if (guest === null) return;
    const cached = load(ns, name, guest);
    setResult({ ns, name, human: cached, error: null });
    if (cached) return;
    let live = true;
    opsApi.createHuman(ns, name).then(
      (human) => {
        save(ns, human);
        if (live) setResult({ ns, name, human, error: null });
      },
      (error: unknown) => {
        if (live) setResult({ ns, name, human: null, error });
      },
    );
    return () => {
      live = false;
    };
  }, [ns, name, guest]);

  const current = result.ns === ns && result.name === name;
  return { human: current ? result.human : null, error: current ? result.error : null };
}

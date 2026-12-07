// The "shared room" mark: a share icon (three linked dots). The title says with whom.

export function SharedIcon({ title }: { title: string }) {
  return (
    <span className="shared-icon" title={title} aria-label={title} role="img">
      <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">
        <circle cx="12" cy="3.5" r="2" fill="currentColor" />
        <circle cx="4" cy="8" r="2" fill="currentColor" />
        <circle cx="12" cy="12.5" r="2" fill="currentColor" />
        <path d="M5.8 7 10.2 4.5M5.8 9 10.2 11.5" stroke="currentColor" strokeWidth="1.4" fill="none" />
      </svg>
    </span>
  );
}

/** The icon's title for a room: "shared with ari, bob" (owner) or "shared by ilya" (guest). */
export function sharedTitle(c: { shared_with?: string[]; owner?: string }): string | null {
  if (c.owner) return `shared by ${c.owner}`;
  if (c.shared_with && c.shared_with.length > 0) return `shared with ${c.shared_with.join(", ")}`;
  return null;
}

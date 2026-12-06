/** Under an expanded handle: each word with a search icon that opens a Google search in a new tab. */
export function WordSearch({ handle }: { handle: string }) {
  const words = handle.split("-").filter((w) => /^[a-z]+$/.test(w)).slice(0, 2);
  return (
    <div className="word-search">
      {words.map((w) => (
        <a
          key={w}
          className="word-search-link"
          href={`https://www.google.com/search?q=${encodeURIComponent(w)}`}
          target="_blank"
          rel="noopener noreferrer"
          title={`search "${w}" on Google`}
        >
          {w}
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="M16.5 16.5L21 21" />
          </svg>
        </a>
      ))}
    </div>
  );
}

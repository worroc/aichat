/** A handle (`deep-penguin`) whose words are Google search links, with a dashed underline; the
 * dashes and any other part stay plain text. */
export function HandleWords({ handle }: { handle: string }) {
  const parts = handle.split(/(-)/);
  return (
    <code className="handle-words">
      {parts.map((part, i) =>
        /^[a-z]+$/.test(part) ? (
          <a
            key={i}
            className="word-link"
            href={`https://www.google.com/search?q=${encodeURIComponent(part)}`}
            target="_blank"
            rel="noopener noreferrer"
            title={`search "${part}" on Google`}
          >
            {part}
          </a>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </code>
  );
}

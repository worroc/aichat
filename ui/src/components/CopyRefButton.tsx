import { useState } from "react";

/** An icon button that copies text (e.g. "aqua-crane (uuid)") to paste into a chat; a check mark shows it worked. */
export function CopyRefButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      window.prompt("Copy this:", text);
    }
  };
  const tip = copied ? "copied" : `${label}: ${text}`;
  return (
    <button type="button" className={copied ? "icon-button copy done" : "icon-button copy"} title={tip} aria-label={label} onClick={copy}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {copied ? (
          <path d="M5 12l5 5 9-10" />
        ) : (
          <>
            <rect x="9" y="9" width="12" height="12" rx="2" />
            <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
          </>
        )}
      </svg>
    </button>
  );
}

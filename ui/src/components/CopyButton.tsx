import { useState } from "react";
import { IconButton } from "./Icon";

/** Copies a value; the icon turns into a check mark for a moment to show it worked. */
export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      window.prompt("Copy this value:", text);
    }
  };
  return (
    <IconButton
      icon={copied ? "check" : "copy"}
      label={copied ? "Copied" : label}
      tone="accent"
      className={copied ? "copy done" : "copy"}
      onClick={copy}
    />
  );
}

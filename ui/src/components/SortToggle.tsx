import { IconButton } from "./Icon";

/** Flips a message list between newest first and oldest first; the icon shows the current order. */
export function SortToggle({ newestFirst, onChange }: { newestFirst: boolean; onChange: (newestFirst: boolean) => void }) {
  const label = newestFirst ? "Newest first: show oldest first" : "Oldest first: show newest first";
  return (
    <IconButton
      icon={newestFirst ? "newestFirst" : "oldestFirst"}
      label={label}
      tone="accent"
      onClick={() => onChange(!newestFirst)}
    />
  );
}

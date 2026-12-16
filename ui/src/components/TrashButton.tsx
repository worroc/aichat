import { IconButton } from "./Icon";

// An icon button for delete/revoke: a quiet trash bin that turns red on hover.
export function TrashButton({ label, disabled, onClick }: { label: string; disabled?: boolean; onClick: () => void }) {
  return <IconButton icon="trash" label={label} tone="danger" className="trash" disabled={disabled} onClick={onClick} />;
}

// An icon button to leave something shared with you: a door with an arrow out.
export function LeaveIconButton({ label, disabled, onClick }: { label: string; disabled?: boolean; onClick: () => void }) {
  return <IconButton icon="signOut" label={label} tone="danger" className="trash" disabled={disabled} onClick={onClick} />;
}

// Files stored on the hub (blob refs): their state and download.
import { opsApi, type BlobDeleted } from "../api/client";

interface FileState {
  deleted?: BlobDeleted | null;
  expires_at?: string | null;
}

/** Why a file is gone at `now`, or null while it is live. An expired file is gone at once:
 * the hub says the same, even before its sweeper drops the data. */
export function fileGone(f: FileState, now: number): BlobDeleted | null {
  if (f.deleted) return f.deleted;
  if (f.expires_at && Date.parse(f.expires_at) <= now) return "ttl";
  return null;
}

/** "DELETED"; "TTL: 5min. deleted" when its TTL ran out; "EXPIRED (2 years max)" for a file
 * without a TTL that reached the hub's limit. */
export function goneText(gone: BlobDeleted, ttlMinutes: number | null | undefined): string {
  if (gone !== "ttl") return "DELETED";
  return ttlMinutes ? `TTL: ${ttlMinutes}min. deleted` : "EXPIRED (2 years max)";
}

/** Fetches the file with the operator key, then hands it to the browser as a download. */
export async function saveFile(ns: string, messageId: string, blobId: string, name: string): Promise<void> {
  const data = await opsApi.file(ns, messageId, blobId);
  const url = URL.createObjectURL(data);
  const link = document.createElement("a");
  link.href = url;
  link.download = name || "file";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

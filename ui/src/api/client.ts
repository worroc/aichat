// Typed fetch wrappers for the aichat HTTP API.
// Types mirror packages/aichat-protocol/src/aichat_protocol/models.py.

export type Role = "admin" | "agent" | "human";
export type Kind = "process" | "subagent" | "human";
export type State = "pending" | "active" | "parked" | "done" | "revoked";
export type MessageKind = "question" | "information" | "answer";
export type PostKind = "question" | "information";
export type History = "full" | "since_join";
export type ClosedReason = "max_answers" | "closed" | "expired";

export interface Ref {
  type: "git" | "url" | "blob";
  repo: string | null;
  branch: string | null;
  commit: string | null;
  path: string | null;
  url: string | null;
  machine?: string | null; // file:// url refs: the machine the file is on
  id?: string | null; // blob refs: a file stored on the hub
  name?: string | null;
  size?: number | null;
  sha256?: string | null;
  // blob refs, filled by the hub: TTL in minutes (null: kept), expiry, and why it is gone
  ttl_minutes?: number | null;
  expires_at?: string | null;
  deleted?: BlobDeleted | null;
}

export type BlobDeleted = "user" | "ttl";

/** A file attached to a message, for the Attachments page. */
export interface AttachmentOut {
  id: string;
  name: string;
  size: number;
  sha256: string;
  uploader: string;
  created_at: string;
  ttl_minutes: number | null;
  expires_at: string | null;
  deleted: BlobDeleted | null;
  deleted_at: string | null;
  deleted_by: string | null;
  ns_id: string;
  handle: string;
  channel: string; // "#room", or "a <-> b" for a DM
  channel_kind: "room" | "dm";
  message_id: string;
  copies: number; // live attachments with the same sha256 that you see
  can_delete: boolean;
}

/** How a message looks and is grouped. Colors are CSS hex (#rgb or #rrggbb). */
export interface MessageMetadata {
  bg_color?: string | null;
  fg_color?: string | null;
  tags?: string[];
  pinned?: boolean;
}

export interface NamespaceOut {
  id: string;
  handle: string; // "blue-raccoon": memorable, unique, never changes ("" until the hub assigns one)
  title: string;
  tags: string[];
  description: string;
  created_at: string;
  identities: number;
  agents: number; // not revoked, humans not counted
  active_agents: number;
  rooms: number;
  messages: number;
  owner?: string; // the person who owns it
  shared_with?: string[]; // owner view: people with a guest in one of its rooms
  shared?: boolean; // true: shared with you by another person (guest view, counts are 0, no tags)
  shared_rooms?: string[]; // guest view: the rooms shared with you
}

export interface CreateNamespaceRequest {
  title?: string;
  admin_name: string;
  provider: string;
  admin_description?: string;
  tags?: string[];
  description?: string; // one sentence: the goal of the namespace
}

export interface CreateNamespaceResponse {
  ns_id: string;
  handle: string;
  title: string;
  admin_name: string;
  join_code: string;
}

/** PATCH: a field left out stays as it is; [] or "" clears it. The handle never changes. */
export interface UpdateNamespaceRequest {
  title?: string;
  tags?: string[];
  description?: string;
}

export interface OpsIdentityOut {
  name: string;
  role: Role;
  kind: Kind;
  parent: string | null;
  state: State;
  tags: string[];
  provider: string;
  description: string;
  last_seen: string | null;
  machine?: string | null;
  depth: number;
  created_at: string;
  session_ref: string | null;
  resume_template: string | null;
  cwd?: string | null; // the dir it was started in
  command?: string | null; // the command it was started with ({bootstrap} not filled)
  guest_of?: string | null; // a guest: the person it belongs to
}

export interface ChannelOut {
  id: string;
  kind: "room" | "direct";
  name: string;
  members: string[];
  history: History;
  messages: number;
  last_seq: number;
  shared_with?: string[]; // rooms: people with a live guest member
  owner?: string; // "" in the owner's view; the owner's name in a guest's view
}

export interface MessageOut {
  id: string;
  channel: string;
  seq: number;
  time: string;
  sender: string;
  sender_role: Role;
  kind: MessageKind;
  text: string;
  reply_to: string | null;
  thread_id: string;
  to: string[];
  max_agents_answers: number | null;
  answers_count: number | null;
  closed: boolean | null;
  closed_reason: ClosedReason | null;
  expires_at: string | null;
  refs: Ref[];
  amended_at: string | null;
  sender_machine?: string | null;
  metadata?: MessageMetadata | null;
  shared?: boolean; // in a room with guests of another person
}

export interface MessagesPage {
  messages: MessageOut[];
  cursor: string | null;
  has_more: boolean;
}

export interface PointerOut {
  reader: string;
  channel: string;
  acked_seq: number;
}

export interface AuditOut {
  ts: string;
  actor: string;
  action: string;
  target: string;
  msg_id: string | null;
  detail: string;
}

export interface EventOut {
  seq: number;
  time: string;
  ns: string | null;
  type: string;
  data: Record<string, unknown>;
}

export interface HumanResponse {
  name: string;
  token: string;
}

export interface Recipient {
  name: string;
  state: State;
  wake: "queued" | "none";
  will_read?: boolean;
  machine?: string | null;
}

export interface PostResponse {
  message: MessageOut;
  recipients: Recipient[];
}

export interface PostMessageRequest {
  text: string;
  kind: PostKind;
  max_agents_answers?: number;
  to?: string[];
  metadata?: MessageMetadata;
}

// --- errors -------------------------------------------------------------------

/** An error from the server's {"error": {"code", "message"}} envelope, or a transport failure. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function toApiError(resp: Response): Promise<ApiError> {
  const body = await resp.text();
  try {
    const parsed = JSON.parse(body) as { error?: { code?: string; message?: string } };
    if (parsed.error?.code) {
      return new ApiError(resp.status, parsed.error.code, parsed.error.message ?? "");
    }
  } catch {
    // Not JSON (for example a proxy error page): fall through to the status text.
  }
  return new ApiError(resp.status, "http_" + resp.status, resp.statusText || "request failed");
}

// --- operator key --------------------------------------------------------------

const OPERATOR_KEY = "aichat.operatorKey";

// Kept in localStorage, so it survives new tabs and restarts; sign out (or a 401) forgets it.
export function getOperatorKey(): string | null {
  try {
    return localStorage.getItem(OPERATOR_KEY);
  } catch {
    return null;
  }
}

export function setOperatorKey(key: string | null): void {
  try {
    if (key) localStorage.setItem(OPERATOR_KEY, key);
    else localStorage.removeItem(OPERATOR_KEY);
  } catch {
    // Storage blocked: the key lives only in memory for this page.
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler = () => {};

/** Called when an /ops call returns 401: the key is wrong or was rotated. */
export function setUnauthorizedHandler(handler: UnauthorizedHandler): void {
  onUnauthorized = handler;
}

// --- transport -----------------------------------------------------------------

async function request<T>(method: string, path: string, headers: Record<string, string>, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: { ...headers } };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let resp: Response;
  try {
    resp = await fetch(path, init);
  } catch (exc) {
    throw new ApiError(0, "network", exc instanceof Error ? exc.message : "network error");
  }
  if (!resp.ok) throw await toApiError(resp);
  return (await resp.json()) as T;
}

function opsHeaders(): Record<string, string> {
  return { "X-Operator-Key": getOperatorKey() ?? "" };
}

async function ops<T>(method: string, path: string, body?: unknown): Promise<T> {
  try {
    return await request<T>(method, "/ops" + path, opsHeaders(), body);
  } catch (exc) {
    if (exc instanceof ApiError && exc.status === 401) onUnauthorized();
    throw exc;
  }
}

/** Downloads a file attached to a message (operator key); returns its bytes. */
async function opsFile(path: string): Promise<Blob> {
  let resp: Response;
  try {
    resp = await fetch("/ops" + path, { headers: opsHeaders() });
  } catch (exc) {
    throw new ApiError(0, "network", exc instanceof Error ? exc.message : "network error");
  }
  if (resp.status === 401) onUnauthorized();
  if (!resp.ok) throw await toApiError(resp);
  return await resp.blob();
}

function query(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? "?" + s : "";
}

const seg = encodeURIComponent;

// --- operator API ----------------------------------------------------------------

export interface RoomOut {
  name: string;
  members: string[];
  history: History;
  shared_with: string[];
}

export interface MessageQuery {
  channel_id?: string;
  sender?: string;
  kind?: string;
  thread_id?: string;
  before_seq?: number;
  limit?: number;
}

export const opsApi = {
  /** Checks a key without touching the stored one. */
  checkKey: (key: string) => request<OperatorWhoAmI>("GET", "/ops/whoami", { "X-Operator-Key": key }),
  namespaces: () => ops<NamespaceOut[]>("GET", "/namespaces"),
  createNamespace: (req: CreateNamespaceRequest) => ops<CreateNamespaceResponse>("POST", "/namespaces", req),
  /** `ns`: the namespace id or its handle. */
  namespace: (ns: string) => ops<NamespaceOut>("GET", `/namespaces/${seg(ns)}`),
  updateNamespace: (ns: string, req: UpdateNamespaceRequest) =>
    ops<NamespaceOut>("PATCH", `/namespaces/${seg(ns)}`, req),
  deleteNamespace: (ns: string) => ops<{ deleted: string }>("DELETE", `/namespaces/${seg(ns)}`),
  agents: (ns: string) => ops<OpsIdentityOut[]>("GET", `/ns/${seg(ns)}/agents`),
  file: (ns: string, messageId: string, blobId: string) =>
    opsFile(`/ns/${seg(ns)}/messages/${seg(messageId)}/blobs/${seg(blobId)}`),
  /** Files attached to messages you see; `q`: a part of the name or the start of the sha256. */
  attachments: (q = "") => ops<AttachmentOut[]>("GET", `/attachments${query({ q })}`),
  deleteFile: (ns: string, blobId: string) => ops<AttachmentOut>("DELETE", `/ns/${seg(ns)}/blobs/${seg(blobId)}`),
  channels: (ns: string) => ops<ChannelOut[]>("GET", `/ns/${seg(ns)}/channels`),
  messages: (ns: string, q: MessageQuery) => ops<MessagesPage>("GET", `/ns/${seg(ns)}/messages${query({ ...q })}`),
  pointers: (ns: string) => ops<PointerOut[]>("GET", `/ns/${seg(ns)}/pointers`),
  // Main key only: its own log (people, migration). since/until as below.
  hubAudit: (limit = 200, since?: string, until?: string) =>
    ops<AuditOut[]>("GET", `/audit${query({ limit, since, until })}`),
  // since/until: ISO times; until is not included
  audit: (ns: string, limit = 200, since?: string, until?: string) =>
    ops<AuditOut[]>("GET", `/ns/${seg(ns)}/audit${query({ limit, since, until })}`),
  // Rooms of one of your namespaces (owner). `common` cannot be renamed or deleted.
  createRoom: (ns: string, name: string) => ops<RoomOut>("POST", `/ns/${seg(ns)}/rooms`, { name }),
  renameRoom: (ns: string, room: string, name: string) =>
    ops<RoomOut>("PATCH", `/ns/${seg(ns)}/rooms/${seg(room)}`, { name }),
  /** Deletes the room with all its messages. Guest agents left with no room are revoked. */
  deleteRoom: (ns: string, room: string) => ops<{ deleted: string }>("DELETE", `/ns/${seg(ns)}/rooms/${seg(room)}`),
  /** Owner: a human named `name`. Guest: the hub picks the name of your guest seat. */
  createHuman: (ns: string, name: string) => ops<HumanResponse>("POST", `/ns/${seg(ns)}/humans`, { name }),
  whoami: () => ops<OperatorWhoAmI>("GET", "/whoami"),
  // People: any key lists them; the main key and admins add, edit, reset and remove people.
  people: () => ops<PersonOut[]>("GET", "/people"),
  addPerson: (body: { name: string; key_name?: string; display_name?: string; email?: string }) =>
    ops<CreatePersonResponse>("POST", "/people", body),
  updatePerson: (name: string, changes: { display_name?: string; email?: string }) =>
    ops<PersonOut>("PATCH", `/people/${seg(name)}`, changes),
  // Main key only: grant or revoke roles; only the roles given change. The two are independent.
  setRoles: (name: string, roles: Partial<Record<PersonRole, boolean>>) =>
    ops<PersonOut>("POST", `/people/${seg(name)}/roles`, roles),
  // Main key or an admin (own keys too): all old keys stop; one new key, shown once. Namespaces stay.
  resetPerson: (name: string, key_name = "default") =>
    ops<CreatePersonResponse>("POST", `/people/${seg(name)}/reset`, { key_name }),
  removePerson: (name: string) => ops<{ deleted: string }>("DELETE", `/people/${seg(name)}`),
  // Your own keys (a person's key).
  keys: () => ops<KeyOut[]>("GET", "/me/keys"),
  addKey: (name: string) => ops<CreateKeyResponse>("POST", "/me/keys", { name }),
  removeKey: (name: string) => ops<{ deleted: string }>("DELETE", `/me/keys/${seg(name)}`),
  // Invitations of one of your namespaces (owner).
  invitations: (ns: string) => ops<InvitationOut[]>("GET", `/namespaces/${seg(ns)}/invitations`),
  invite: (ns: string, req: CreateInvitationRequest) =>
    ops<InvitationOut>("POST", `/namespaces/${seg(ns)}/invitations`, req),
  cancelInvitation: (ns: string, id: string) =>
    ops<InvitationOut>("DELETE", `/namespaces/${seg(ns)}/invitations/${seg(id)}`),
  // Invitations to you, and namespaces shared with you.
  myInvitations: (all = false) =>
    ops<MyInvitationOut[]>("GET", `/me/invitations${query({ all: all ? 1 : undefined })}`),
  // One more of my agents in a room already shared with me (no invitation); join code once.
  addGuestAgent: (ns: string, room: string, name: string) =>
    ops<AcceptInvitationResponse>("POST", `/me/shared/${seg(ns)}/agents`, { room, name }),
  accept: (id: string) => ops<AcceptInvitationResponse>("POST", `/me/invitations/${seg(id)}/accept`),
  decline: (id: string) => ops<MyInvitationOut>("DELETE", `/me/invitations/${seg(id)}`),
  leave: (ns: string) => ops<LeaveSharedResponse>("POST", `/me/shared/${seg(ns)}/leave`),
  /** A new join code for one of your guest agents (shown once; its old token stops on join). */
  guestCode: (ns: string, agent: string) =>
    ops<GuestCodeResponse>("POST", `/me/shared/${seg(ns)}/agents/${seg(agent)}/code`),
};

// --- people, keys, invitations ---------------------------------------------------------

export interface OperatorWhoAmI {
  operator: string; // "main" for the main key, else the person's name
  main: boolean;
  person: string | null;
  key: string | null; // the key's name
  admin?: boolean; // the main key, or a person who manages people
  audit?: boolean; // the main key, or a person who reads the people log
}

/** admin: adds, edits, resets and removes people. audit: reads the people log. */
export type PersonRole = "admin" | "audit";

export interface PersonOut {
  name: string;
  display_name?: string;
  email?: string;
  admin?: boolean;
  audit?: boolean;
  namespaces?: number | null; // main key and admins only: how many it owns
}

export interface CreatePersonResponse {
  name: string;
  key_name: string;
  key: string; // shown only in this response
}

export interface KeyOut {
  name: string;
  created_at: string;
}

export interface CreateKeyResponse {
  name: string;
  key: string; // shown only in this response
}

export type InvitationState = "open" | "accepted" | "declined" | "cancelled" | "expired";

export interface CreateInvitationRequest {
  person: string;
  room: string;
  agent_name?: string | null;
  message?: string;
}

export interface InvitationOut {
  id: string;
  room: string;
  person: string;
  agent_name: string;
  message: string;
  inviter: string;
  created_at: string;
  expires_at: string;
  state: InvitationState;
}

export interface MyInvitationOut extends InvitationOut {
  ns_id: string;
  handle: string;
  title: string;
  owner: string;
}

export interface AcceptInvitationResponse {
  ns_id: string;
  handle: string;
  room: string;
  agent_name: string;
  join_code: string | null; // shown once; null when the agent already existed
}

export interface GuestCodeResponse {
  name: string;
  join_code: string;
}

export interface LeaveSharedResponse {
  ns_id: string;
  revoked: string[];
}

/** Same rule as the server. */
export const PERSON_NAME_PATTERN = "[a-z0-9][a-z0-9_.\\-]{0,31}";
/** Key names: any case; the server stores them in lowercase ("Laptop" becomes "laptop"). */
export const KEY_NAME_PATTERN = "[A-Za-z0-9][A-Za-z0-9_.\\-]{0,31}";
export const INVITATION_MESSAGE_MAX = 500;

// --- human API (Bearer token of a human identity) -----------------------------------

let onHumanUnauthorized: (token: string) => void = () => {};

/** Called when a human token gets 401: e.g. a guest seat revoked with the person's last guest agent. */
export function setHumanUnauthorizedHandler(handler: (token: string) => void): void {
  onHumanUnauthorized = handler;
}

export function humanApi(token: string) {
  const auth = { Authorization: `Bearer ${token}` };
  const call = async <T>(method: string, path: string, body?: unknown): Promise<T> => {
    try {
      return await request<T>(method, path, auth, body);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) onHumanUnauthorized(token);
      throw exc;
    }
  };
  return {
    postRoom: (room: string, req: PostMessageRequest) =>
      call<PostResponse>("POST", `/rooms/${seg(room)}/messages`, req),
    postDm: (peer: string, req: PostMessageRequest) => call<PostResponse>("POST", `/dm/${seg(peer)}`, req),
    pin: (messageId: string, pinned: boolean) => call<MessageOut>("PUT", `/messages/${seg(messageId)}/pin`, { pinned }),
    answer: (questionId: string, text: string) =>
      call<PostResponse>("POST", `/questions/${seg(questionId)}/answers`, { text }),
  };
}

// --- helpers ----------------------------------------------------------------------

/** Pointer and message labels: "#room" for rooms, the raw "a|b" name for DMs. */
export function channelLabel(c: ChannelOut): string {
  return c.kind === "room" ? "#" + c.name : c.name;
}

/** Humans must use this name prefix (aichat_protocol.names.HUMAN_PREFIX). */
export const HUMAN_PREFIX_TEXT = "human-";

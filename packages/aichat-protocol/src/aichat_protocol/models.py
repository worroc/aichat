"""Pydantic request/response models: the wire contract of the HTTP API."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Role = Literal["admin", "agent", "human"]
Kind = Literal["process", "subagent", "human"]
State = Literal["pending", "active", "parked", "done", "revoked"]
SelfState = Literal["active", "parked", "done"]
MessageKind = Literal["question", "information", "answer"]
PostKind = Literal["question", "information"]
History = Literal["full", "since_join"]
ClosedReason = Literal["max_answers", "closed", "expired"]
BlobDeleted = Literal["user", "ttl"]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorBody(BaseModel):
    error: ErrorDetail


# --- references -----------------------------------------------------------


class Ref(BaseModel):
    type: Literal["git", "url", "blob"]
    repo: str | None = None
    branch: str | None = None
    commit: str | None = None
    path: str | None = None
    url: str | None = None
    # A file:// url ref: the machine the file is on. The hub sets it from the sender.
    machine: str | None = None
    # A blob ref (a file stored on the hub): its id. The hub fills name, size and sha256.
    id: str | None = None
    name: str | None = None
    size: int | None = None
    sha256: str | None = None
    # Blob refs, filled by the hub when it shows a message: the file's own TTL (minutes;
    # None: none set), when it expires (its TTL, else two years after the upload: no file is
    # kept longer), and why it is gone ("user": deleted, "ttl": expired).
    ttl_minutes: int | None = None
    expires_at: datetime | None = None
    deleted: BlobDeleted | None = None


# --- message metadata -------------------------------------------------------

COLOR_PATTERN = r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$"  # CSS hex only: safe to use as a style
MAX_TAGS = 16
Tag = Annotated[str, Field(min_length=1, max_length=32)]


class MessageMetadata(BaseModel):
    """How a message looks and is grouped. The hub stores it and sends it back as is."""

    bg_color: str | None = Field(default=None, pattern=COLOR_PATTERN)
    fg_color: str | None = Field(default=None, pattern=COLOR_PATTERN)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    pinned: bool = False


class PinRequest(BaseModel):
    pinned: bool


class BlobOut(BaseModel):
    id: str
    name: str
    size: int
    sha256: str
    ttl_minutes: int | None = None
    expires_at: datetime | None = None


class AttachmentOut(BaseModel):
    """A file attached to a message, for the operator's Attachments page."""

    id: str
    name: str
    size: int
    sha256: str
    uploader: str
    created_at: datetime
    ttl_minutes: int | None
    expires_at: datetime | None
    deleted: BlobDeleted | None
    deleted_at: datetime | None
    deleted_by: str | None
    ns_id: str
    handle: str
    channel: str  # "#room" or "a<->b" for a DM
    channel_kind: Literal["room", "dm"]
    message_id: str
    copies: int  # attachments with the same sha256 the caller sees (this one included)
    can_delete: bool


# --- identities -----------------------------------------------------------


class IdentityOut(BaseModel):
    name: str
    role: Role
    kind: Kind
    parent: str | None
    state: State
    tags: list[str]
    provider: str
    description: str
    last_seen: datetime | None
    depends_on: list[str] = Field(default_factory=list)
    machine: str | None = None  # the host the agent last called from (None: unknown, old client)
    guest_of: str | None = None  # a guest: the person (operator account) it belongs to


class RoomOut(BaseModel):
    name: str
    members: list[str]
    history: History
    shared_with: list[str] = Field(default_factory=list)  # persons with a guest in the room


class MeResponse(BaseModel):
    ns: str  # the caller's namespace id (never its title), for UI links
    name: str
    role: Role
    kind: Kind
    parent: str | None
    depth: int
    state: State
    tags: list[str]
    provider: str
    machine: str | None = None
    guest_of: str | None = None  # set for a guest: the person it belongs to
    contacts: list[IdentityOut]
    rooms: list[RoomOut]
    children: list[str]


class StateRequest(BaseModel):
    state: SelfState
    session_ref: str | None = None
    resume_template: str | None = None


class LaunchRequest(BaseModel):
    """How to reinstate this agent's session. A field left out (None) keeps its value."""

    session_ref: str | None = None
    resume_template: str | None = None
    cwd: str | None = Field(default=None, max_length=4096)
    command: str | None = Field(default=None, max_length=8192)


class LaunchOut(BaseModel):
    name: str
    machine: str | None
    session_ref: str | None
    resume_template: str | None
    cwd: str | None
    command: str | None


class StateResponse(IdentityOut):
    # Agents that still depend on this one. Non-empty when `done` was asked for
    # and the hub parked the agent instead; the hub closes it when they finish.
    held_by: list[str] = Field(default_factory=list)


# --- onboarding / admin ---------------------------------------------------


NS_TITLE_MAX = 200
NS_DESCRIPTION_MAX = 200
NS_MAX_TAGS = 10
NS_TAG_MAX = 32
NS_TAG_PATTERN = r"^[a-z0-9#._-]+$"  # after trim + lowercase


class CreateNamespaceRequest(BaseModel):
    title: str = Field(default="", max_length=NS_TITLE_MAX)
    admin_name: str = "main"
    provider: str = "unknown"
    admin_description: str = ""  # the admin agent's description (agents can see it)
    # Operator-only, like the title: never sent to agents. The hub checks and normalises them.
    tags: list[str] = Field(default_factory=list)
    description: str = ""  # one short sentence: the goal of the namespace


class CreateNamespaceResponse(BaseModel):
    ns_id: str
    handle: str = ""
    title: str
    admin_name: str
    join_code: str


class UpdateNamespaceRequest(BaseModel):
    """PATCH: a field left out (None) stays as it is; [] or "" clears it. The handle never changes."""

    title: str | None = Field(default=None, max_length=NS_TITLE_MAX)
    tags: list[str] | None = None
    description: str | None = None


class JoinRequest(BaseModel):
    code: str
    machine: str | None = Field(default=None, max_length=128)


class JoinResponse(BaseModel):
    name: str
    token: str
    role: Role
    kind: Kind


class CreateAgentRequest(BaseModel):
    name: str | None = None
    name_prefix: str | None = None
    kind: Literal["process", "subagent"] = "process"
    contacts: list[str] = Field(default_factory=list)
    rooms: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    provider: str = "unknown"
    description: str = ""
    session_ref: str | None = None
    resume_template: str | None = None
    # Experts this agent may ask. They stay reachable (parked, not done) until it is done.
    depends_on: list[str] = Field(default_factory=list)


class CreateAgentResponse(BaseModel):
    name: str
    join_code: str
    kind: Kind
    parent: str
    contacts: list[str]
    rooms: list[str]
    tags: list[str]
    depends_on: list[str] = Field(default_factory=list)


class AddGuestAgentRequest(BaseModel):
    """One more of my agents in a room another person shared with me."""

    room: str
    name: str


class RejoinResponse(BaseModel):
    name: str
    join_code: str


class CreateRoomRequest(BaseModel):
    name: str
    members: list[str] = Field(default_factory=list)
    history: History = "full"


class RenameRoomRequest(BaseModel):
    name: str  # the new room name


class ContactRequest(BaseModel):
    a: str
    b: str


class HumanRequest(BaseModel):
    name: str


class HumanResponse(BaseModel):
    name: str
    token: str


# --- messages -------------------------------------------------------------


class PostMessageRequest(BaseModel):
    text: str
    kind: PostKind = "information"
    max_agents_answers: int | None = Field(default=None, ge=1)
    to: list[str] = Field(default_factory=list)
    reply_to: str | None = None
    refs: list[Ref] = Field(default_factory=list)
    expires_in: float | None = Field(default=None, gt=0)
    wake: bool = False  # room information: also wake parked members (DMs and questions always do)
    metadata: MessageMetadata | None = None


class AnswerRequest(BaseModel):
    text: str
    refs: list[Ref] = Field(default_factory=list)


class MessageOut(BaseModel):
    id: str
    channel: str
    seq: int
    time: datetime
    sender: str
    sender_role: Role
    kind: MessageKind
    text: str
    reply_to: str | None
    thread_id: str
    to: list[str]
    max_agents_answers: int | None
    answers_count: int | None
    closed: bool | None
    closed_reason: ClosedReason | None
    expires_at: datetime | None
    refs: list[Ref]
    amended_at: datetime | None
    sender_machine: str | None = None
    metadata: MessageMetadata | None = None
    shared: bool = False  # posted in a shared room: guests of other persons read it


class Recipient(BaseModel):
    name: str
    state: State
    wake: Literal["queued", "none"]
    will_read: bool = True  # False when the recipient is done: nobody will read it
    machine: str | None = None


class PostResponse(BaseModel):
    message: MessageOut
    recipients: list[Recipient]


class MessagesPage(BaseModel):
    messages: list[MessageOut]
    cursor: str | None = None
    has_more: bool = False


class AckRequest(BaseModel):
    cursor: str


class AckResponse(BaseModel):
    acked: dict[str, int]


class AnswersResponse(BaseModel):
    question: MessageOut
    answers: list[MessageOut]
    closed: bool
    closed_reason: ClosedReason | None
    pending_wake: list[str]
    timed_out: bool


class ThreadResponse(BaseModel):
    messages: list[MessageOut]


class DirectoryResponse(BaseModel):
    identities: list[IdentityOut]


# --- query API: rooms and agents -------------------------------------------


class RoomMemberOut(BaseModel):
    name: str
    role: Role
    kind: Kind
    state: State
    tags: list[str]
    guest_of: str | None = None


class RoomInfoOut(BaseModel):
    """A room with its members (``GET /rooms``, ``GET /rooms/{room}``)."""

    name: str
    history: History
    created_at: datetime
    last_message_at: datetime | None
    members: list[RoomMemberOut]
    shared_with: list[str] = Field(default_factory=list)  # persons with a guest in the room


class RoomsResponse(BaseModel):
    rooms: list[RoomInfoOut]


class AgentOut(IdentityOut):
    """An agent in ``GET /agents``. ``rooms``: only the rooms the caller may read.

    ``launch`` (how to reinstate it) is filled only for the caller itself and for the admin.
    """

    depth: int
    created_at: datetime
    rooms: list[str]
    launch: LaunchOut | None = None


class AgentsResponse(BaseModel):
    agents: list[AgentOut]


# --- events / operator ----------------------------------------------------


class EventOut(BaseModel):
    seq: int
    time: datetime
    ns: str | None
    type: str
    data: dict


class NamespaceOut(BaseModel):
    id: str
    handle: str = ""  # "blue-raccoon": memorable, unique per hub; "" only until the hub assigns one
    title: str
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    created_at: datetime
    identities: int
    agents: int = 0  # agents that are not revoked; humans not counted
    active_agents: int = 0  # of those, the ones in state "active"
    rooms: int
    messages: int
    owner: str = ""  # the person who owns it
    # Owner view: persons that have a guest in one of its rooms.
    shared_with: list[str] = Field(default_factory=list)
    # Guest view (a namespace another person shared with the caller): shared is true,
    # shared_rooms names the caller's shared rooms; tags are [] and the counts 0.
    shared: bool = False
    shared_rooms: list[str] = Field(default_factory=list)


class OpsIdentityOut(IdentityOut):
    depth: int
    created_at: datetime
    session_ref: str | None
    resume_template: str | None
    cwd: str | None = None
    command: str | None = None


class OpsRoomOut(RoomInfoOut):
    ns: str


class OpsAgentOut(OpsIdentityOut):
    ns: str
    rooms: list[str]


class CommonBackfillOut(BaseModel):
    """One namespace of ``POST /ops/common/backfill``."""

    ns: str
    created: bool  # the room did not exist before
    added: list[str]


class ChannelOut(BaseModel):
    id: str
    kind: Literal["room", "direct"]
    name: str
    members: list[str]
    history: History
    messages: int
    last_seq: int
    shared_with: list[str] = Field(default_factory=list)  # rooms: persons with a guest in it
    owner: str = ""  # set only in a guest's view: the person who owns the namespace


class PointerOut(BaseModel):
    reader: str
    channel: str
    acked_seq: int


class AuditOut(BaseModel):
    ts: datetime
    actor: str
    action: str
    target: str
    msg_id: str | None
    detail: str


# --- people and operator keys -------------------------------------------

PERSON_NAME_PATTERN = r"^[a-z0-9][a-z0-9_.-]{0,31}$"
KEY_NAME_PATTERN = PERSON_NAME_PATTERN  # checked after lowercasing: "Laptop" is stored as "laptop"
INVITATION_MESSAGE_MAX = 500
DISPLAY_NAME_MAX = 64
EMAIL_MAX = 254
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"  # a simple check; "" clears the email


class PersonOut(BaseModel):
    """An operator account. Keys are never listed here."""

    name: str
    display_name: str = ""  # e.g. "Antonio Rossi": how agents find the person
    email: str = ""  # for notifications sent by a person's own session (Teams, mail)
    admin: bool = False  # may add, edit, reset and remove people
    audit: bool = False  # may read the people log (GET /ops/audit)
    namespaces: int | None = None  # main key and admins only: owned namespaces (remove deletes them)


class CreatePersonRequest(BaseModel):
    name: str
    key_name: str = "default"
    display_name: str = ""
    email: str = ""


class UpdatePersonRequest(BaseModel):
    """Only the fields given change. Roles are not here: only the main key grants them."""

    display_name: str | None = None
    email: str | None = None


class SetRolesRequest(BaseModel):
    """Main key only. Only the roles given change; the two are independent."""

    admin: bool | None = None  # add, edit, reset and remove people
    audit: bool | None = None  # read the people log


class ResetPersonKeysRequest(BaseModel):
    key_name: str = "default"  # the name of the one new key


class CreatePersonResponse(BaseModel):
    name: str
    key_name: str
    key: str  # shown only in this response; the hub keeps only its hash


class KeyOut(BaseModel):
    name: str
    created_at: datetime


class CreateKeyRequest(BaseModel):
    name: str


class CreateKeyResponse(BaseModel):
    name: str
    key: str  # shown only in this response


class OperatorWhoAmI(BaseModel):
    operator: str  # "main" for the main key, else the person's name
    main: bool  # the main key manages people only; it sees no namespace
    person: str | None = None  # the person, None for the main key
    key: str | None = None  # the name of the key used, None for the main key
    admin: bool = False  # the main key, or a person with admin rights: may manage people
    audit: bool = False  # the main key, or a person with the audit role: may read the people log


# --- invitations -----------------------------------------------------------

InvitationState = Literal["open", "accepted", "declined", "cancelled", "expired"]


class CreateInvitationRequest(BaseModel):
    person: str
    room: str
    agent_name: str | None = None  # default "<person>-guest"
    message: str = Field(default="", max_length=INVITATION_MESSAGE_MAX)


class InvitationOut(BaseModel):
    """An invitation as the namespace owner (or the inviting admin agent) sees it."""

    id: str
    room: str
    person: str
    agent_name: str
    message: str
    inviter: str
    created_at: datetime
    expires_at: datetime
    state: InvitationState


class MyInvitationOut(BaseModel):
    """An invitation as the invited person sees it: nothing else of the namespace."""

    id: str
    ns_id: str
    handle: str
    title: str
    owner: str
    room: str
    agent_name: str
    message: str
    inviter: str
    created_at: datetime
    expires_at: datetime
    state: InvitationState


class AcceptInvitationResponse(BaseModel):
    ns_id: str
    handle: str
    room: str
    agent_name: str
    join_code: str | None  # None: the guest agent existed already and was only added to the room


class LeaveSharedResponse(BaseModel):
    ns_id: str
    revoked: list[str]

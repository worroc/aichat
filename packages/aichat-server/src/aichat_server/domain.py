"""Domain objects. Frozen dataclasses, independent of the HTTP schemas."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from aichat_protocol.errors import ErrorCode


class Role(StrEnum):
    ADMIN = "admin"
    AGENT = "agent"
    HUMAN = "human"


class Kind(StrEnum):
    PROCESS = "process"
    SUBAGENT = "subagent"
    HUMAN = "human"


class State(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    PARKED = "parked"
    DONE = "done"
    REVOKED = "revoked"


class ChannelKind(StrEnum):
    ROOM = "room"
    DIRECT = "direct"


class History(StrEnum):
    FULL = "full"
    SINCE_JOIN = "since_join"


class MsgKind(StrEnum):
    QUESTION = "question"
    INFORMATION = "information"
    ANSWER = "answer"


class CredKind(StrEnum):
    TOKEN = "token"
    JOIN = "join"


class Closed(StrEnum):
    MAX_ANSWERS = "max_answers"
    CLOSED = "closed"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Namespace:
    id: str
    created_at: datetime
    title: str = ""
    handle: str = ""  # "blue-raccoon": memorable, unique per hub, never changes ("" until assigned)
    tags: tuple[str, ...] = ()
    description: str = ""
    owner: str = ""  # the person who created it; "" = legacy, hidden from every operator


@dataclass(frozen=True, slots=True)
class Identity:
    ns: str
    uid: str
    name: str
    role: Role
    kind: Kind
    parent: str | None
    depth: int
    state: State
    tags: frozenset[str]
    provider: str
    description: str
    session_ref: str | None
    resume_template: str | None
    created_at: datetime
    last_seen: datetime | None = None
    depends_on: frozenset[str] = frozenset()  # experts this agent may ask
    # It asked for `done` once: its own work is finished. Only such an agent is
    # closed by the hub; one parked while waiting for an answer is left alone.
    done_requested: bool = False
    machine: str | None = None  # the host it last called from; None: unknown (old client)
    cwd: str | None = None  # the dir it was started in (for reinstating it)
    command: str | None = None  # the command it was started with (for reinstating it)
    guest_of: str | None = None  # a guest: the person (operator account) it belongs to

    @property
    def guest(self) -> bool:
        return self.guest_of is not None

    @property
    def revoked(self) -> bool:
        return self.state is State.REVOKED

    @property
    def closed(self) -> bool:
        """Finished for good: it will never read or answer again."""
        return self.state in {State.DONE, State.REVOKED}


class InvitationState(StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Person:
    """An operator account. Not stored in any namespace."""

    name: str
    created_at: datetime
    display_name: str = ""
    email: str = ""
    admin: bool = False  # may add, edit, reset and remove people; only the main key grants it
    audit: bool = False  # may read the people log; only the main key grants it (independent of admin)


@dataclass(frozen=True, slots=True)
class OperatorKey:
    """One of a person's operator keys. Only the sha256 of the key is kept."""

    hash: str
    person: str
    name: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Invitation:
    """An invitation for ``person`` to put a guest agent into ``room`` of namespace ``ns``."""

    id: str
    ns: str
    room: str
    person: str
    agent_name: str
    message: str
    inviter: str  # a person name, or the name of the admin agent that invited
    created_at: datetime
    expires_at: datetime
    state: InvitationState = InvitationState.OPEN

    def current(self, at: datetime) -> "Invitation":
        """The invitation with an open one past its time shown as expired."""
        if self.state is InvitationState.OPEN and self.expires_at <= at:
            return replace(self, state=InvitationState.EXPIRED)
        return self


@dataclass(frozen=True, slots=True)
class Credential:
    hash: str
    ns: str
    name: str
    kind: CredKind
    created_at: datetime
    expires_at: datetime | None
    used_at: datetime | None = None
    revoked: bool = False


@dataclass(frozen=True, slots=True)
class Channel:
    ns: str
    id: str
    kind: ChannelKind
    name: str
    history: History
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Membership:
    ns: str
    channel_id: str
    name: str
    joined_seq: int
    # the global event seq when the member joined: a guest sees no older event of the room
    joined_event: int = 0


@dataclass(frozen=True, slots=True)
class Ref:
    type: str
    repo: str | None = None
    branch: str | None = None
    commit: str | None = None
    path: str | None = None
    url: str | None = None
    machine: str | None = None  # file:// url refs: the machine the file is on
    id: str | None = None  # blob refs: the blob id; name, size and sha256 describe it
    name: str | None = None
    size: int | None = None
    sha256: str | None = None

    @property
    def is_file(self) -> bool:
        return self.type == "url" and urlparse(self.url or "").scheme.lower() == "file"

    @property
    def is_blob(self) -> bool:
        return self.type == "blob"


BLOB_MAX_AGE = timedelta(days=730)  # no file is kept longer: two years


class BlobGone(StrEnum):
    """Why a blob's content is gone: deleted by a person, or its TTL ran out."""

    USER = "user"
    TTL = "ttl"


@dataclass(frozen=True, slots=True)
class Blob:
    """A file stored on the hub (``aichat send --attach``). ``data`` is the content.

    One blob per upload. It belongs to at most one message (``message_id``, set when the
    message is posted). A deleted or expired blob keeps its metadata (a tombstone); only
    ``data`` is dropped.
    """

    ns: str
    id: str
    name: str
    size: int
    sha256: str
    uploader: str
    created_at: datetime
    data: bytes = b""
    expires_at: datetime | None = None  # its own TTL; None: kept for BLOB_MAX_AGE
    deleted_at: datetime | None = None
    deleted_reason: BlobGone | None = None
    deleted_by: str | None = None
    message_id: str | None = None
    channel_id: str | None = None

    @property
    def expiry(self) -> datetime:
        """When the content goes: its TTL, else ``BLOB_MAX_AGE`` after the upload."""
        return self.expires_at or self.created_at + BLOB_MAX_AGE

    def gone(self, at: datetime) -> BlobGone | None:
        """Why the content is gone at ``at``, or None while it is live. An expired blob is
        gone at once, even before the sweeper drops its data."""
        if self.deleted_reason is not None:
            return self.deleted_reason
        return BlobGone.TTL if self.expiry <= at else None

    @property
    def ttl_minutes(self) -> int | None:
        if self.expires_at is None:
            return None
        return round((self.expires_at - self.created_at).total_seconds() / 60)


@dataclass(frozen=True, slots=True)
class MessageMetadata:
    bg_color: str | None = None
    fg_color: str | None = None
    tags: tuple[str, ...] = ()
    pinned: bool = False


@dataclass(frozen=True, slots=True)
class NewMessage:
    channel_id: str
    sender: str
    sender_role: Role
    kind: MsgKind
    text: str
    reply_to: str | None = None
    thread_id: str | None = None  # None: the message starts its own thread
    to: frozenset[str] = frozenset()
    max_agents_answers: int | None = None
    expires_at: datetime | None = None
    refs: tuple[Ref, ...] = ()
    sender_machine: str | None = None
    metadata: MessageMetadata | None = None


@dataclass(frozen=True, slots=True)
class Message:
    ns: str
    id: str
    channel_id: str
    seq: int
    time: datetime
    sender: str
    sender_role: Role
    kind: MsgKind
    text: str
    reply_to: str | None
    thread_id: str
    to: frozenset[str]
    max_agents_answers: int | None
    expires_at: datetime | None
    refs: tuple[Ref, ...]
    closed_reason: Closed | None = None
    amended_at: datetime | None = None
    sender_machine: str | None = None
    metadata: MessageMetadata | None = None

    @property
    def size(self) -> int:
        return len(self.text.encode())


@dataclass(frozen=True, slots=True)
class MessageFilter:
    channel_id: str | None = None
    sender: str | None = None
    exclude_sender: str | None = None
    kind: MsgKind | None = None
    thread_id: str | None = None
    reply_to: str | None = None
    after_seq: int | None = None
    before_seq: int | None = None
    limit: int = 100
    newest: bool = False  # take the newest `limit` matches (for history paging)


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    ns: str
    actor: str
    key: str
    body_hash: str
    result: dict[str, Any]
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AuditEntry:
    ts: datetime
    ns: str
    actor: str
    action: str
    target: str = ""
    msg_id: str | None = None
    request_id: str | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Event:
    seq: int
    time: datetime
    ns: str | None
    type: str
    data: dict[str, Any] = field(default_factory=dict)


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def not_found(what: str) -> DomainError:
    return DomainError(ErrorCode.NOT_FOUND, f"{what} not found")


def forbidden(message: str) -> DomainError:
    return DomainError(ErrorCode.FORBIDDEN, message)


def invalid(message: str) -> DomainError:
    return DomainError(ErrorCode.INVALID, message)


def unauthorized(message: str = "invalid or revoked credentials") -> DomainError:
    return DomainError(ErrorCode.UNAUTHORIZED, message)

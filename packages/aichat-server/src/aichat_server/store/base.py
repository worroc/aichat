"""Storage interfaces.

Rules every backend must follow (checked by ``tests/contract``):

* Every method takes the namespace id ``ns`` as its first argument, so a
  route bug cannot read another namespace. The only exceptions are listed
  in ``NS_EXEMPT``.
* ``messages.add`` assigns ``id``, ``seq`` (per channel, strictly
  increasing, no gaps) and ``time`` atomically.
* ``messages.add_answer`` checks the answer cap and the
  one-answer-per-author rule atomically, and closes the question when the
  cap is reached.
* ``pointers.advance`` never moves a pointer backwards.
* ``blobs.add`` stores a content once per namespace: a blob with a
  ``sha256`` that is already stored returns the stored blob (its id).
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any, Protocol

from ..domain import (
    AuditEntry,
    Blob,
    Channel,
    ChannelKind,
    Closed,
    Credential,
    Event,
    IdempotencyRecord,
    Identity,
    Membership,
    Message,
    MessageFilter,
    MessageMetadata,
    Namespace,
    NewMessage,
)

# (repository attribute, method) pairs that are allowed to skip `ns`.
NS_EXEMPT = frozenset(
    {
        ("namespaces", "add"),
        ("namespaces", "get"),
        ("namespaces", "list"),
        ("namespaces", "replace"),
        ("credentials", "resolve"),
        ("events", "list_all"),
        ("idempotency", "purge_expired"),
    }
)


class NamespaceRepo(Protocol):
    async def add(self, namespace: Namespace) -> None: ...
    async def get(self, ns_id: str) -> Namespace | None: ...
    async def list(self) -> list[Namespace]: ...
    async def replace(self, namespace: Namespace) -> None: ...  # raises not_found


class IdentityRepo(Protocol):
    async def add(self, ns: str, identity: Identity) -> None: ...  # raises already_exists
    async def get(self, ns: str, name: str) -> Identity | None: ...
    async def list(self, ns: str) -> list[Identity]: ...
    async def replace(self, ns: str, identity: Identity) -> None: ...


class CredentialRepo(Protocol):
    async def add(self, ns: str, credential: Credential) -> None: ...
    async def resolve(self, secret_hash: str) -> Credential | None: ...
    async def replace(self, ns: str, credential: Credential) -> None: ...
    async def list_for(self, ns: str, name: str) -> list[Credential]: ...


class ContactRepo(Protocol):
    async def add(self, ns: str, a: str, b: str) -> None: ...
    async def remove(self, ns: str, a: str, b: str) -> None: ...
    async def list(self, ns: str, name: str) -> set[str]: ...
    async def are_contacts(self, ns: str, a: str, b: str) -> bool: ...


class ChannelRepo(Protocol):
    async def add(self, ns: str, channel: Channel) -> None: ...  # raises already_exists
    async def get(self, ns: str, channel_id: str) -> Channel | None: ...
    async def get_room(self, ns: str, name: str) -> Channel | None: ...
    async def list(self, ns: str, kind: ChannelKind | None = None) -> list[Channel]: ...


class MembershipRepo(Protocol):
    async def add(self, ns: str, membership: Membership) -> None: ...
    async def remove(self, ns: str, channel_id: str, name: str) -> None: ...
    async def get(self, ns: str, channel_id: str, name: str) -> Membership | None: ...
    async def list_for_channel(self, ns: str, channel_id: str) -> list[Membership]: ...
    async def list_for_member(self, ns: str, name: str) -> list[Membership]: ...


class MessageRepo(Protocol):
    async def add(self, ns: str, new: NewMessage) -> Message: ...
    async def add_answer(self, ns: str, new: NewMessage) -> Message: ...
    async def replace(self, ns: str, message: Message) -> None: ...
    async def close(self, ns: str, message_id: str, reason: Closed) -> Message: ...
    async def set_metadata(
        self, ns: str, message_id: str, metadata: MessageMetadata | None
    ) -> Message: ...
    async def get(self, ns: str, message_id: str) -> Message | None: ...
    async def search(self, ns: str, flt: MessageFilter) -> list[Message]: ...
    async def answers_to(self, ns: str, question_id: str) -> list[Message]: ...
    async def thread(self, ns: str, thread_id: str) -> list[Message]: ...
    async def last_seq(self, ns: str, channel_id: str) -> int: ...
    async def usage(self, ns: str) -> tuple[int, int]: ...  # (count, bytes)


class BlobRepo(Protocol):
    async def add(self, ns: str, blob: Blob) -> Blob: ...  # same sha256 in ns: returns the stored one
    async def get(self, ns: str, blob_id: str) -> Blob | None: ...  # metadata only, data is b""
    async def read(self, ns: str, blob_id: str) -> Blob | None: ...  # with data
    async def usage(self, ns: str) -> int: ...  # total bytes


class PointerRepo(Protocol):
    async def get(self, ns: str, reader: str, channel_id: str) -> int: ...
    async def advance(self, ns: str, reader: str, channel_id: str, seq: int) -> int: ...
    async def list(self, ns: str) -> list[tuple[str, str, int]]: ...


class IdempotencyRepo(Protocol):
    async def get(self, ns: str, actor: str, key: str) -> IdempotencyRecord | None: ...
    async def put(self, ns: str, record: IdempotencyRecord) -> None: ...
    async def purge_expired(self, now: datetime) -> int: ...


class AuditRepo(Protocol):
    async def add(self, ns: str, entry: AuditEntry) -> None: ...
    async def list(self, ns: str, limit: int = 200) -> list[AuditEntry]: ...


class EventRepo(Protocol):
    async def add(self, ns: str | None, type_: str, data: dict[str, Any]) -> Event: ...
    async def list(self, ns: str, after_seq: int, limit: int = 200) -> list[Event]: ...
    async def list_all(self, after_seq: int, limit: int = 200) -> list[Event]: ...


class Store(Protocol):
    namespaces: NamespaceRepo
    identities: IdentityRepo
    credentials: CredentialRepo
    contacts: ContactRepo
    channels: ChannelRepo
    memberships: MembershipRepo
    messages: MessageRepo
    blobs: BlobRepo
    pointers: PointerRepo
    idempotency: IdempotencyRepo
    audit: AuditRepo
    events: EventRepo

    async def open(self) -> None: ...
    async def close(self) -> None: ...

    async def delete_namespace(self, ns: str) -> None:
        """Remove the namespace and everything stored in it."""
        ...

    def tx(self) -> AbstractAsyncContextManager[None]:
        """Group several writes. Callers validate first, then write."""
        ...


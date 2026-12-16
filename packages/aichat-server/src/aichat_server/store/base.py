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
* ``blobs.add`` stores one blob per upload, even when the same content is
  already stored. ``blobs.attach`` sets the blob's message only when it has
  none (compare and set). ``blobs.delete`` and ``blobs.purge_expired`` drop
  the content and keep the metadata; the first reason given wins.
* ``invitations.set_state`` changes the state only when the stored state
  is the expected one, atomically (compare and set), so two accepts of
  one invitation cannot both win.
* People and operator keys are global: they belong to no namespace.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any, Protocol

from ..domain import (
    AuditEntry,
    Blob,
    BlobGone,
    Channel,
    ChannelKind,
    Closed,
    Credential,
    Event,
    IdempotencyRecord,
    Identity,
    Invitation,
    InvitationState,
    Membership,
    Message,
    MessageFilter,
    MessageMetadata,
    Namespace,
    NewMessage,
    OperatorKey,
    Person,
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
        ("events", "delete_global_for_owner"),
        ("events", "last_seq"),
        ("idempotency", "purge_expired"),
        ("people", "add"),
        ("people", "get"),
        ("people", "list"),
        ("people", "replace"),
        ("people", "delete"),
        ("operator_keys", "add"),
        ("operator_keys", "find"),
        ("operator_keys", "list_for"),
        ("operator_keys", "delete"),
        ("invitations", "list_for_person"),
        ("invitations", "delete_for_person"),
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
    async def add(self, ns: str, blob: Blob) -> Blob: ...  # returns the metadata (data b"")
    async def get(self, ns: str, blob_id: str) -> Blob | None: ...  # metadata only, data is b""
    async def read(self, ns: str, blob_id: str) -> Blob | None: ...  # with data (b"" once dropped)
    async def list(self, ns: str) -> list[Blob]: ...  # metadata only, oldest first
    async def usage(self, ns: str) -> int: ...  # bytes of content still stored
    async def attach(
        self, ns: str, blob_id: str, message_id: str, channel_id: str
    ) -> bool: ...  # False when missing or already attached to another message
    async def delete(
        self, ns: str, blob_id: str, reason: BlobGone, by: str | None, at: datetime
    ) -> Blob | None: ...  # drops the data, keeps the metadata; None when missing
    async def purge_expired(
        self, ns: str, now: datetime, created_before: datetime
    ) -> int: ...  # expires_at <= now, or no expires_at and created before; how many it dropped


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
    async def list(
        self, ns: str, limit: int = 200, since: datetime | None = None, until: datetime | None = None
    ) -> list[AuditEntry]: ...  # the newest ``limit`` with since <= ts < until (UTC), oldest first


class EventRepo(Protocol):
    async def add(self, ns: str | None, type_: str, data: dict[str, Any]) -> Event: ...
    async def list(self, ns: str, after_seq: int, limit: int = 200) -> list[Event]: ...
    async def list_all(self, after_seq: int, limit: int = 200) -> list[Event]: ...
    # global events (ns None) whose data["owner"] == owner; returns how many
    async def delete_global_for_owner(self, owner: str) -> int: ...
    async def last_seq(self) -> int: ...  # the highest seq ever given (0 if none)


class PersonRepo(Protocol):
    async def add(self, person: Person) -> None: ...  # raises already_exists
    async def get(self, name: str) -> Person | None: ...
    async def list(self) -> list[Person]: ...  # sorted by name
    async def replace(self, person: Person) -> None: ...  # raises not_found
    async def delete(self, name: str) -> None: ...  # the person only, not the keys


class OperatorKeyRepo(Protocol):
    async def add(self, key: OperatorKey) -> None: ...  # raises already_exists for (person, name)
    async def find(self, key_hash: str) -> OperatorKey | None: ...
    async def list_for(self, person: str) -> list[OperatorKey]: ...  # sorted by name
    async def delete(self, person: str, name: str) -> None: ...


class InvitationRepo(Protocol):
    async def add(self, ns: str, invitation: Invitation) -> None: ...
    async def get(self, ns: str, invitation_id: str) -> Invitation | None: ...
    async def list(self, ns: str) -> list[Invitation]: ...  # oldest first
    async def list_for_person(self, person: str) -> list[Invitation]: ...  # oldest first
    async def delete_for_person(self, person: str) -> None: ...  # in every namespace
    async def set_state(
        self, ns: str, invitation_id: str, expected: InvitationState, state: InvitationState
    ) -> bool: ...  # False when missing or not in ``expected``
    async def delete(
        self, ns: str, invitation_id: str, expected: InvitationState
    ) -> bool: ...  # compare and delete: False when missing or not in ``expected``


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
    people: PersonRepo
    operator_keys: OperatorKeyRepo
    invitations: InvitationRepo

    async def open(self) -> None: ...
    async def close(self) -> None: ...

    async def delete_namespace(self, ns: str) -> None:
        """Remove the namespace and everything stored in it (invitations too)."""
        ...

    async def rename_room(self, ns: str, channel_id: str, name: str) -> None:
        """Rename a room and move its invitations to the new name, atomically.
        Raises ``already_exists`` when another room has ``name``, ``not_found`` when
        the room is missing."""
        ...

    async def delete_room(self, ns: str, channel_id: str) -> None:
        """Remove a room with its memberships, messages, pointers, invitations and the
        blobs attached to its messages, atomically. A missing room is a no-op."""
        ...

    def tx(self) -> AbstractAsyncContextManager[None]:
        """Group several writes. Callers validate first, then write."""
        ...


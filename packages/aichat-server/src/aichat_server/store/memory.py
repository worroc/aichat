"""In-memory store.

Every method runs without awaiting inside, so under asyncio each call is
atomic by itself. ``tx()`` serialises multi-step writes from the service
layer. There is no rollback: the service validates before it writes.
State lives only as long as the process.
"""

from __future__ import annotations

import asyncio
import bisect
import itertools
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from aichat_protocol.errors import ErrorCode

from ..domain import (
    AuditEntry,
    Blob,
    BlobGone,
    Channel,
    ChannelKind,
    Closed,
    Credential,
    DomainError,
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
    not_found,
)


def _now() -> datetime:
    return datetime.now(UTC)


class MemoryNamespaces:
    def __init__(self) -> None:
        self._items: dict[str, Namespace] = {}

    async def add(self, namespace: Namespace) -> None:
        self._items[namespace.id] = namespace

    async def get(self, ns_id: str) -> Namespace | None:
        return self._items.get(ns_id)

    async def list(self) -> list[Namespace]:
        return sorted(self._items.values(), key=lambda n: n.created_at)

    async def replace(self, namespace: Namespace) -> None:
        if namespace.id not in self._items:
            raise not_found("namespace")
        self._items[namespace.id] = namespace

    def _drop(self, ns: str) -> None:
        self._items.pop(ns, None)


def _drop_keys(items: dict, ns: str) -> None:
    """Remove entries whose key is a tuple that starts with ``ns``."""
    for key in [k for k in items if k[0] == ns]:
        del items[key]


class MemoryIdentities:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Identity] = {}

    async def add(self, ns: str, identity: Identity) -> None:
        key = (ns, identity.name)
        if key in self._items:
            raise DomainError(ErrorCode.ALREADY_EXISTS, f"name {identity.name!r} is taken")
        self._items[key] = identity

    async def get(self, ns: str, name: str) -> Identity | None:
        return self._items.get((ns, name))

    async def list(self, ns: str) -> list[Identity]:
        return [i for (n, _), i in self._items.items() if n == ns]

    async def replace(self, ns: str, identity: Identity) -> None:
        if (ns, identity.name) not in self._items:
            raise not_found("identity")
        self._items[(ns, identity.name)] = identity

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)


class MemoryCredentials:
    def __init__(self) -> None:
        self._items: dict[str, Credential] = {}

    async def add(self, ns: str, credential: Credential) -> None:
        self._items[credential.hash] = replace(credential, ns=ns)

    async def resolve(self, secret_hash: str) -> Credential | None:
        return self._items.get(secret_hash)

    async def replace(self, ns: str, credential: Credential) -> None:
        current = self._items.get(credential.hash)
        if current is None or current.ns != ns:
            raise not_found("credential")
        self._items[credential.hash] = credential

    async def list_for(self, ns: str, name: str) -> list[Credential]:
        return [c for c in self._items.values() if c.ns == ns and c.name == name]

    def _drop(self, ns: str) -> None:
        for key in [k for k, c in self._items.items() if c.ns == ns]:
            del self._items[key]


class MemoryContacts:
    def __init__(self) -> None:
        self._edges: defaultdict[str, defaultdict[str, set[str]]] = defaultdict(
            lambda: defaultdict(set)
        )

    async def add(self, ns: str, a: str, b: str) -> None:
        if a == b:
            return
        self._edges[ns][a].add(b)
        self._edges[ns][b].add(a)

    async def remove(self, ns: str, a: str, b: str) -> None:
        self._edges[ns][a].discard(b)
        self._edges[ns][b].discard(a)

    async def list(self, ns: str, name: str) -> set[str]:
        return set(self._edges[ns].get(name, ()))

    async def are_contacts(self, ns: str, a: str, b: str) -> bool:
        return b in self._edges[ns].get(a, ())

    def _drop(self, ns: str) -> None:
        self._edges.pop(ns, None)


class MemoryChannels:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Channel] = {}
        self._rooms: dict[tuple[str, str], str] = {}

    async def add(self, ns: str, channel: Channel) -> None:
        if (ns, channel.id) in self._items:
            raise DomainError(ErrorCode.ALREADY_EXISTS, "channel exists")
        if channel.kind is ChannelKind.ROOM:
            if (ns, channel.name) in self._rooms:
                raise DomainError(ErrorCode.ALREADY_EXISTS, f"room {channel.name!r} exists")
            self._rooms[(ns, channel.name)] = channel.id
        self._items[(ns, channel.id)] = channel

    async def get(self, ns: str, channel_id: str) -> Channel | None:
        return self._items.get((ns, channel_id))

    async def get_room(self, ns: str, name: str) -> Channel | None:
        channel_id = self._rooms.get((ns, name))
        return None if channel_id is None else self._items.get((ns, channel_id))

    async def list(self, ns: str, kind: ChannelKind | None = None) -> list[Channel]:
        return [
            c
            for (n, _), c in self._items.items()
            if n == ns and (kind is None or c.kind is kind)
        ]

    def _rename(self, ns: str, channel_id: str, name: str) -> Channel:
        room = self._items.get((ns, channel_id))
        if room is None or room.kind is not ChannelKind.ROOM:
            raise not_found("room")
        taken = self._rooms.get((ns, name))
        if taken is not None and taken != channel_id:
            raise DomainError(ErrorCode.ALREADY_EXISTS, f"room {name!r} exists")
        del self._rooms[(ns, room.name)]
        self._rooms[(ns, name)] = channel_id
        self._items[(ns, channel_id)] = replace(room, name=name)
        return room

    def _drop_one(self, ns: str, channel_id: str) -> Channel | None:
        """Remove one room. Not a room (a DM) or missing: nothing happens."""
        channel = self._items.get((ns, channel_id))
        if channel is None or channel.kind is not ChannelKind.ROOM:
            return None
        del self._items[(ns, channel_id)]
        self._rooms.pop((ns, channel.name), None)
        return channel

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)
        _drop_keys(self._rooms, ns)


class MemoryMemberships:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], Membership] = {}

    async def add(self, ns: str, membership: Membership) -> None:
        key = (ns, membership.channel_id, membership.name)
        self._items.setdefault(key, replace(membership, ns=ns))

    async def remove(self, ns: str, channel_id: str, name: str) -> None:
        self._items.pop((ns, channel_id, name), None)

    async def get(self, ns: str, channel_id: str, name: str) -> Membership | None:
        return self._items.get((ns, channel_id, name))

    async def list_for_channel(self, ns: str, channel_id: str) -> list[Membership]:
        return [m for (n, c, _), m in self._items.items() if n == ns and c == channel_id]

    async def list_for_member(self, ns: str, name: str) -> list[Membership]:
        return [m for (n, _, who), m in self._items.items() if n == ns and who == name]

    def _drop_channel(self, ns: str, channel_id: str) -> None:
        for key in [k for k in self._items if k[:2] == (ns, channel_id)]:
            del self._items[key]

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)


class MemoryMessages:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Message] = {}
        self._by_channel: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        self._answers: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        self._threads: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        self._usage: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])

    async def add(self, ns: str, new: NewMessage) -> Message:
        return self._insert(ns, new)

    async def add_answer(self, ns: str, new: NewMessage) -> Message:
        question = self._items.get((ns, new.reply_to or ""))
        if question is None:
            raise not_found("question")
        if question.closed_reason is not None:
            raise DomainError(ErrorCode.QUESTION_CLOSED, "question is closed")
        answers = [self._items[(ns, i)] for i in self._answers[(ns, question.id)]]
        if any(a.sender == new.sender for a in answers):
            raise DomainError(ErrorCode.ALREADY_ANSWERED, "you already answered; use amend")
        message = self._insert(ns, new)
        self._answers[(ns, question.id)].append(message.id)
        if question.max_agents_answers and len(answers) + 1 >= question.max_agents_answers:
            self._items[(ns, question.id)] = replace(question, closed_reason=Closed.MAX_ANSWERS)
        return message

    def _insert(self, ns: str, new: NewMessage) -> Message:
        ids = self._by_channel[(ns, new.channel_id)]
        seq = len(ids) + 1
        message_id = str(uuid.uuid4())
        message = Message(
            ns=ns,
            id=message_id,
            channel_id=new.channel_id,
            seq=seq,
            time=_now(),
            sender=new.sender,
            sender_role=new.sender_role,
            kind=new.kind,
            text=new.text,
            reply_to=new.reply_to,
            thread_id=new.thread_id or message_id,
            to=new.to,
            max_agents_answers=new.max_agents_answers,
            expires_at=new.expires_at,
            refs=new.refs,
            sender_machine=new.sender_machine,
            metadata=new.metadata,
        )
        self._items[(ns, message_id)] = message
        ids.append(message_id)
        self._threads[(ns, message.thread_id)].append(message_id)
        usage = self._usage[ns]
        usage[0] += 1
        usage[1] += message.size
        return message

    async def replace(self, ns: str, message: Message) -> None:
        old = self._items.get((ns, message.id))
        if old is None:
            raise not_found("message")
        self._usage[ns][1] += message.size - old.size
        self._items[(ns, message.id)] = message

    async def close(self, ns: str, message_id: str, reason: Closed) -> Message:
        message = self._items.get((ns, message_id))
        if message is None:
            raise not_found("message")
        if message.closed_reason is None:
            message = replace(message, closed_reason=reason)
            self._items[(ns, message_id)] = message
        return message

    async def set_metadata(self, ns: str, message_id: str, metadata: MessageMetadata | None) -> Message:
        message = self._items.get((ns, message_id))
        if message is None:
            raise not_found("message")
        message = replace(message, metadata=metadata)
        self._items[(ns, message_id)] = message
        return message

    async def get(self, ns: str, message_id: str) -> Message | None:
        return self._items.get((ns, message_id))

    async def search(self, ns: str, flt: MessageFilter) -> list[Message]:
        candidates = self._candidates(ns, flt)
        matches = [m for m in candidates if _matches(m, flt)]
        if flt.newest:
            return matches[-flt.limit :] if flt.limit else []
        return matches[: flt.limit]

    def _candidates(self, ns: str, flt: MessageFilter) -> list[Message]:
        if flt.channel_id is not None:
            ids = self._by_channel.get((ns, flt.channel_id), [])
            lo = flt.after_seq or 0
            hi = len(ids) if flt.before_seq is None else max(flt.before_seq - 1, 0)
            return [self._items[(ns, i)] for i in ids[lo:hi]]
        if flt.thread_id is not None:
            ids = self._threads.get((ns, flt.thread_id), [])
            return [self._items[(ns, i)] for i in ids]
        found = [m for (n, _), m in self._items.items() if n == ns]
        return sorted(found, key=lambda m: (m.time, m.seq))

    async def answers_to(self, ns: str, question_id: str) -> list[Message]:
        return [self._items[(ns, i)] for i in self._answers.get((ns, question_id), [])]

    async def thread(self, ns: str, thread_id: str) -> list[Message]:
        found = [self._items[(ns, i)] for i in self._threads.get((ns, thread_id), [])]
        return sorted(found, key=lambda m: m.seq)

    async def last_seq(self, ns: str, channel_id: str) -> int:
        return len(self._by_channel.get((ns, channel_id), []))

    async def usage(self, ns: str) -> tuple[int, int]:
        count, size = self._usage.get(ns, [0, 0])
        return count, size

    def _drop_channel(self, ns: str, channel_id: str) -> None:
        """Remove every message of one channel, with its index entries and usage."""
        ids = set(self._by_channel.pop((ns, channel_id), []))
        usage = self._usage[ns]
        for message_id in ids:
            message = self._items.pop((ns, message_id))
            usage[0] -= 1
            usage[1] -= message.size
        for index in (self._answers, self._threads):
            self._drop_ids(index, ns, ids)

    @staticmethod
    def _drop_ids(index: defaultdict[tuple[str, str], list[str]], ns: str, ids: set[str]) -> None:
        for key in [k for k in index if k[0] == ns]:
            kept = [i for i in index[key] if i not in ids]
            if kept:
                index[key] = kept
            else:
                del index[key]

    def _drop(self, ns: str) -> None:
        for items in (self._items, self._by_channel, self._answers, self._threads):
            _drop_keys(items, ns)
        self._usage.pop(ns, None)


def _matches(m: Message, flt: MessageFilter) -> bool:
    checks = (
        flt.sender is None or m.sender == flt.sender,
        flt.exclude_sender is None or m.sender != flt.exclude_sender,
        flt.kind is None or m.kind is flt.kind,
        flt.thread_id is None or m.thread_id == flt.thread_id,
        flt.reply_to is None or m.reply_to == flt.reply_to,
        flt.after_seq is None or flt.channel_id is not None or m.seq > flt.after_seq,
        flt.before_seq is None or flt.channel_id is not None or m.seq < flt.before_seq,
    )
    return all(checks)


class MemoryBlobs:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Blob] = {}

    async def add(self, ns: str, blob: Blob) -> Blob:
        self._items[(ns, blob.id)] = replace(blob, ns=ns)
        return replace(blob, ns=ns, data=b"")

    async def get(self, ns: str, blob_id: str) -> Blob | None:
        blob = self._items.get((ns, blob_id))
        return None if blob is None else replace(blob, data=b"")

    async def read(self, ns: str, blob_id: str) -> Blob | None:
        return self._items.get((ns, blob_id))

    async def list(self, ns: str) -> list[Blob]:
        found = [replace(b, data=b"") for (n, _), b in self._items.items() if n == ns]
        return sorted(found, key=lambda b: (b.created_at, b.id))

    async def usage(self, ns: str) -> int:
        return sum(len(b.data) for (n, _), b in self._items.items() if n == ns)

    async def attach(self, ns: str, blob_id: str, message_id: str, channel_id: str) -> bool:
        blob = self._items.get((ns, blob_id))
        if blob is None or blob.message_id not in {None, message_id}:
            return False
        self._items[(ns, blob_id)] = replace(blob, message_id=message_id, channel_id=channel_id)
        return True

    async def delete(
        self, ns: str, blob_id: str, reason: BlobGone, by: str | None, at: datetime
    ) -> Blob | None:
        blob = self._items.get((ns, blob_id))
        if blob is None:
            return None
        if blob.deleted_reason is None:
            blob = replace(blob, data=b"", deleted_at=at, deleted_reason=reason, deleted_by=by)
            self._items[(ns, blob_id)] = blob
        return replace(blob, data=b"")

    async def purge_expired(self, ns: str, now: datetime, created_before: datetime) -> int:
        expired = [
            b for (n, _), b in self._items.items()
            if n == ns and b.deleted_reason is None and _expired(b, now, created_before)
        ]
        for blob in expired:
            await self.delete(ns, blob.id, BlobGone.TTL, None, blob.expires_at or now)
        return len(expired)

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)

    def _drop_channel(self, ns: str, channel_id: str) -> None:
        for key in [k for k, b in self._items.items() if k[0] == ns and b.channel_id == channel_id]:
            del self._items[key]


def _expired(blob: Blob, now: datetime, created_before: datetime) -> bool:
    if blob.expires_at is not None:
        return blob.expires_at <= now
    return blob.created_at <= created_before


class MemoryPointers:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], int] = {}

    async def get(self, ns: str, reader: str, channel_id: str) -> int:
        return self._items.get((ns, reader, channel_id), 0)

    async def advance(self, ns: str, reader: str, channel_id: str, seq: int) -> int:
        key = (ns, reader, channel_id)
        value = max(self._items.get(key, 0), seq)
        self._items[key] = value
        return value

    async def list(self, ns: str) -> list[tuple[str, str, int]]:
        return [(r, c, s) for (n, r, c), s in self._items.items() if n == ns]

    def _drop_channel(self, ns: str, channel_id: str) -> None:
        for key in [k for k in self._items if k[0] == ns and k[2] == channel_id]:
            del self._items[key]

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)


class MemoryIdempotency:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], IdempotencyRecord] = {}

    async def get(self, ns: str, actor: str, key: str) -> IdempotencyRecord | None:
        record = self._items.get((ns, actor, key))
        if record is not None and record.expires_at <= _now():
            return None
        return record

    async def put(self, ns: str, record: IdempotencyRecord) -> None:
        self._items[(ns, record.actor, record.key)] = record

    async def purge_expired(self, now: datetime) -> int:
        expired = {k for k, r in self._items.items() if r.expires_at <= now}
        for key in expired:
            del self._items[key]
        return len(expired)

    def _drop(self, ns: str) -> None:
        _drop_keys(self._items, ns)


class MemoryAudit:
    def __init__(self) -> None:
        self._items: defaultdict[str, list[AuditEntry]] = defaultdict(list)

    async def add(self, ns: str, entry: AuditEntry) -> None:
        self._items[ns].append(entry)

    async def list(
        self, ns: str, limit: int = 200, since: datetime | None = None, until: datetime | None = None
    ) -> list[AuditEntry]:
        found = [e for e in self._items.get(ns, []) if _in_range(e.ts, since, until)]
        return found[-limit:]

    def _drop(self, ns: str) -> None:
        self._items.pop(ns, None)


class MemoryEvents:
    def __init__(self) -> None:
        self._items: list[Event] = []
        self._seqs: list[int] = []
        self._counter = itertools.count(1)
        self._last = 0

    async def add(self, ns: str | None, type_: str, data: dict[str, Any]) -> Event:
        self._last = next(self._counter)
        event = Event(seq=self._last, time=_now(), ns=ns, type=type_, data=data)
        self._items.append(event)
        self._seqs.append(event.seq)
        return event

    async def list(self, ns: str, after_seq: int, limit: int = 200) -> list[Event]:
        start = bisect.bisect_right(self._seqs, after_seq)
        return [e for e in self._items[start:] if e.ns == ns][:limit]

    async def list_all(self, after_seq: int, limit: int = 200) -> list[Event]:
        start = bisect.bisect_right(self._seqs, after_seq)
        return self._items[start : start + limit]

    async def last_seq(self) -> int:
        return self._last

    async def delete_global_for_owner(self, owner: str) -> int:
        before = len(self._items)
        self._items = [e for e in self._items if not _global_of(e, owner)]
        self._seqs = [e.seq for e in self._items]
        return before - len(self._items)

    def _drop(self, ns: str) -> None:
        self._items = [e for e in self._items if e.ns != ns]
        self._seqs = [e.seq for e in self._items]


def _global_of(event: Event, owner: str) -> bool:
    return event.ns is None and event.data.get("owner") == owner


class MemoryPeople:
    def __init__(self) -> None:
        self._items: dict[str, Person] = {}

    async def add(self, person: Person) -> None:
        if person.name in self._items:
            raise DomainError(ErrorCode.ALREADY_EXISTS, f"person {person.name!r} exists")
        self._items[person.name] = person

    async def get(self, name: str) -> Person | None:
        return self._items.get(name)

    async def list(self) -> list[Person]:
        return sorted(self._items.values(), key=lambda p: p.name)

    async def replace(self, person: Person) -> None:
        if person.name not in self._items:
            raise not_found("person")
        self._items[person.name] = person

    async def delete(self, name: str) -> None:
        self._items.pop(name, None)


class MemoryOperatorKeys:
    def __init__(self) -> None:
        self._items: dict[str, OperatorKey] = {}

    async def add(self, key: OperatorKey) -> None:
        taken = any(k.person == key.person and k.name == key.name for k in self._items.values())
        if taken or key.hash in self._items:
            raise DomainError(ErrorCode.ALREADY_EXISTS, f"key {key.name!r} exists")
        self._items[key.hash] = key

    async def find(self, key_hash: str) -> OperatorKey | None:
        return self._items.get(key_hash)

    async def list_for(self, person: str) -> list[OperatorKey]:
        found = [k for k in self._items.values() if k.person == person]
        return sorted(found, key=lambda k: k.name)

    async def delete(self, person: str, name: str) -> None:
        for digest in [h for h, k in self._items.items() if k.person == person and k.name == name]:
            del self._items[digest]


class MemoryInvitations:
    def __init__(self) -> None:
        self._items: dict[str, Invitation] = {}

    async def add(self, ns: str, invitation: Invitation) -> None:
        if invitation.id in self._items:
            raise DomainError(ErrorCode.ALREADY_EXISTS, "invitation exists")
        self._items[invitation.id] = replace(invitation, ns=ns)

    async def get(self, ns: str, invitation_id: str) -> Invitation | None:
        found = self._items.get(invitation_id)
        return found if found is not None and found.ns == ns else None

    async def list(self, ns: str) -> list[Invitation]:
        return _oldest_first(i for i in self._items.values() if i.ns == ns)

    async def list_for_person(self, person: str) -> list[Invitation]:
        return _oldest_first(i for i in self._items.values() if i.person == person)

    async def delete_for_person(self, person: str) -> None:
        for key in [k for k, i in self._items.items() if i.person == person]:
            del self._items[key]

    async def set_state(
        self, ns: str, invitation_id: str, expected: InvitationState, state: InvitationState
    ) -> bool:
        found = await self.get(ns, invitation_id)
        if found is None or found.state is not expected:
            return False
        self._items[invitation_id] = replace(found, state=state)
        return True

    async def delete(self, ns: str, invitation_id: str, expected: InvitationState) -> bool:
        found = await self.get(ns, invitation_id)
        if found is None or found.state is not expected:
            return False
        del self._items[invitation_id]
        return True

    def _rename_room(self, ns: str, old: str, new: str) -> None:
        for key, inv in list(self._items.items()):
            if inv.ns == ns and inv.room == old:
                self._items[key] = replace(inv, room=new)

    def _drop_room(self, ns: str, room: str) -> None:
        for key in [k for k, i in self._items.items() if i.ns == ns and i.room == room]:
            del self._items[key]

    def _drop(self, ns: str) -> None:
        for key in [k for k, i in self._items.items() if i.ns == ns]:
            del self._items[key]


def _oldest_first(items) -> list[Invitation]:
    return sorted(items, key=lambda i: (i.created_at, i.id))


class MemoryStore:
    def __init__(self) -> None:
        self.namespaces = MemoryNamespaces()
        self.identities = MemoryIdentities()
        self.credentials = MemoryCredentials()
        self.contacts = MemoryContacts()
        self.channels = MemoryChannels()
        self.memberships = MemoryMemberships()
        self.messages = MemoryMessages()
        self.blobs = MemoryBlobs()
        self.pointers = MemoryPointers()
        self.idempotency = MemoryIdempotency()
        self.audit = MemoryAudit()
        self.events = MemoryEvents()
        self.people = MemoryPeople()
        self.operator_keys = MemoryOperatorKeys()
        self.invitations = MemoryInvitations()
        self._lock = asyncio.Lock()

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def delete_namespace(self, ns: str) -> None:
        repos = (
            self.identities, self.credentials, self.contacts, self.channels, self.memberships,
            self.messages, self.blobs, self.pointers, self.idempotency, self.audit, self.events,
            self.invitations, self.namespaces,
        )
        for repo in repos:
            repo._drop(ns)

    async def rename_room(self, ns: str, channel_id: str, name: str) -> None:
        old = self.channels._rename(ns, channel_id, name)
        self.invitations._rename_room(ns, old.name, name)

    async def delete_room(self, ns: str, channel_id: str) -> None:
        room = self.channels._drop_one(ns, channel_id)
        if room is None:
            return
        self.memberships._drop_channel(ns, channel_id)
        self.messages._drop_channel(ns, channel_id)
        self.pointers._drop_channel(ns, channel_id)
        self.blobs._drop_channel(ns, channel_id)
        self.invitations._drop_room(ns, room.name)

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[None]:
        async with self._lock:
            yield


def _in_range(ts: datetime, since: datetime | None, until: datetime | None) -> bool:
    return (since is None or ts >= since) and (until is None or ts < until)

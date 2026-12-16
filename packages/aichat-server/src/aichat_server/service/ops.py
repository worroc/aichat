"""Operator views of namespaces, and event streams.

Every method that takes a namespace asks ``OpsAccess`` first: the owner sees
everything, a guest person only its shared rooms, anyone else ``not_found``.
"""

from dataclasses import replace
from datetime import UTC, datetime

from aichat_protocol import models as wire

from ..domain import (
    Channel,
    ChannelKind,
    Event,
    Identity,
    Message,
    MessageFilter,
    MsgKind,
    Namespace,
    Role,
    State,
    invalid,
    not_found,
)
from ..notify import OPS_TOPIC, events_topic, reader_topic
from ..security import Operator, Principal
from ..store.base import Store
from .access import NsView, OpsAccess, label, shared_with
from .common import CommonRoom
from .context import Ctx
from .namespaces import assign_missing_handles, updated
from .present import (
    NamespaceCounts,
    Presenter,
    guest_namespace_out,
    namespace_out,
    ops_identity_out,
)

WAKE_EVENT = "wake_needed"
NAMESPACE_DELETED = "namespace_deleted"
# Events a guest person sees, for its shared rooms only, and only from its join on:
# messages above its history floor, room events (data "room" = the room name) above its
# event floor.
GUEST_EVENTS = {
    "message", "room_created", "room_renamed", "member_added", "member_removed", "blob_deleted",
}


def event_out(event: Event) -> wire.EventOut:
    return wire.EventOut(seq=event.seq, time=event.time, ns=event.ns, type=event.type, data=event.data)


class OpsService:
    def __init__(
        self, ctx: Ctx, presenter: Presenter, common: CommonRoom, access: OpsAccess
    ) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.presenter = presenter
        self.common = common
        self.access = access

    # --- namespaces -------------------------------------------------------------------

    async def namespaces(self, op: Operator) -> list[wire.NamespaceOut]:
        """Owned namespaces first, then the ones other persons shared with the caller."""
        return [await self._namespace_out(v) for v in await self.access.all_views(op)]

    async def namespace(self, op: Operator, ns_ref: str) -> wire.NamespaceOut:
        return await self._namespace_out(await self.access.view(op, ns_ref))

    async def _namespace_out(self, view: NsView) -> wire.NamespaceOut:
        if not view.owner:
            return guest_namespace_out(view.namespace, await self._room_names(view))
        ns = view.namespace
        count, _ = await self.store.messages.usage(ns.id)
        identities = await self.store.identities.list(ns.id)
        agents = _agents(identities)
        rooms = await self.store.channels.list(ns.id, ChannelKind.ROOM)
        counts = NamespaceCounts(
            identities=len(identities),
            agents=len(agents),
            active_agents=sum(1 for i in agents if i.state is State.ACTIVE),
            rooms=len(rooms),
            messages=count,
        )
        persons = {i.guest_of for i in identities if i.guest_of and not i.revoked}
        return namespace_out(ns, counts, sorted(persons))

    async def _room_names(self, view: NsView) -> list[str]:
        names: list[str] = []
        for channel_id in view.rooms:
            channel = await self.store.channels.get(view.id, channel_id)
            if channel is not None:
                names.append(channel.name)
        return sorted(names)

    async def update_namespace(
        self, op: Operator, ns_ref: str, req: wire.UpdateNamespaceRequest
    ) -> wire.NamespaceOut:
        """Change title, tags or description; validate everything, then write once."""
        view = await self.access.view(op, ns_ref)
        view.require_owner()
        async with self.store.tx():
            current = await self.store.namespaces.get(view.id)
            if current is None:
                raise not_found("namespace")
            changed = updated(current, req)
            await self.store.namespaces.replace(changed)
        await self.ctx.audit(changed.id, op.name, "namespace.update", changed.handle)
        await self.ctx.emit(changed.id, "namespace_updated", {"ns": changed.id, "handle": changed.handle})
        return await self._namespace_out(NsView(namespace=changed, view=view.view, person=view.person))

    async def assign_missing_handles(self) -> list[str]:
        """Give old namespaces a handle (run at hub start). Returns the new handles."""
        return [n.handle for n in await assign_missing_handles(self.store)]

    async def delete_namespace(self, op: Operator, ns_ref: str) -> str:
        """Remove the namespace with all its agents, rooms, messages and tokens. Returns its id."""
        view = await self.access.view(op, ns_ref)
        view.require_owner()
        return await self.remove_namespace(view.namespace)

    async def remove_namespace(self, namespace: Namespace) -> str:
        """Delete without an access check (the caller checked): the owner, or a removed person."""
        ns_id = namespace.id
        names = {i.name for i in await self.store.identities.list(ns_id)}
        async with self.store.tx():
            await self.store.delete_namespace(ns_id)
        data = {"ns": ns_id, "owner": namespace.owner}  # no title: global events outlive the ns
        await self.ctx.emit(None, NAMESPACE_DELETED, data)
        await self._wake_deleted(ns_id, names)
        return ns_id

    async def _wake_deleted(self, ns_id: str, names: set[str]) -> None:
        """Running waits re-probe at once and fail auth instead of idling to timeout."""
        for name in names:
            await self.ctx.notifier.publish(reader_topic(ns_id, name))
        await self.ctx.notifier.publish(events_topic(ns_id))

    # --- inside one namespace -------------------------------------------------------------

    async def identities(self, op: Operator, ns_ref: str) -> list[wire.OpsIdentityOut]:
        """The owner sees all; a guest the members of its shared rooms. Launch data (session,
        cwd, command) only for the owner's own identities: never a guest's, never to a guest."""
        view = await self.access.view(op, ns_ref)
        items = await self.store.identities.list(view.id)
        shown: set[str] | None = None
        if not view.owner:
            shown = await self._members_of(view.id, view.rooms)
            items = [i for i in items if i.name in shown]
        ordered = sorted(items, key=lambda i: i.created_at)
        return [ops_identity_out(i, launch=view.owner and not i.guest, visible=shown) for i in ordered]

    async def _members_of(self, ns: str, channel_ids: frozenset[str]) -> set[str]:
        names: set[str] = set()
        for channel_id in channel_ids:
            names |= {m.name for m in await self.store.memberships.list_for_channel(ns, channel_id)}
        return names

    async def channels(self, op: Operator, ns_ref: str) -> list[wire.ChannelOut]:
        view = await self.access.view(op, ns_ref)
        out: list[wire.ChannelOut] = []
        for channel in await self.store.channels.list(view.id):
            if view.sees(channel):
                out.append(await self._channel_out(view, channel))
        return sorted(out, key=lambda c: (c.kind, c.name))

    async def _channel_out(self, view: NsView, channel: Channel) -> wire.ChannelOut:
        members = await self.store.memberships.list_for_channel(view.id, channel.id)
        last = await self.store.messages.last_seq(view.id, channel.id)
        persons = await shared_with(self.store, view.id, channel.id) if channel.kind is ChannelKind.ROOM else []
        return wire.ChannelOut(
            id=channel.id,
            kind=channel.kind.value,
            name=channel.name,
            members=sorted(m.name for m in members),
            history=channel.history.value,
            messages=last,
            last_seq=last,
            shared_with=persons,
            owner="" if view.owner else view.namespace.owner,
        )

    async def messages(
        self,
        op: Operator,
        ns_ref: str,
        *,
        channel_id: str | None,
        sender: str | None,
        kind: str | None,
        thread_id: str | None,
        before_seq: int | None,
        limit: int,
    ) -> wire.MessagesPage:
        view = await self.access.view(op, ns_ref)
        limit = max(1, min(limit, self.ctx.settings.max_limit))
        flt = MessageFilter(
            channel_id=channel_id,
            sender=sender,
            kind=MsgKind(kind) if kind else None,
            thread_id=thread_id,
            before_seq=before_seq,
            limit=limit + 1,
            newest=True,
        )
        found = await self._search(view, flt)
        has_more = len(found) > limit
        shown = found[1:] if has_more else found
        return wire.MessagesPage(
            messages=await self.presenter.messages(shown, None), has_more=has_more
        )

    async def _search(self, view: NsView, flt: MessageFilter) -> list[Message]:
        """The owner searches the namespace; a guest each shared room, merged (newest last)."""
        if view.owner:
            return await self.store.messages.search(view.id, flt)
        if flt.channel_id is not None:
            if flt.channel_id not in view.rooms:
                raise not_found("channel")
            return await self.store.messages.search(view.id, _above(flt, flt.channel_id, view))
        found: list[Message] = []
        for channel_id in sorted(view.rooms):
            found.extend(await self.store.messages.search(view.id, _above(flt, channel_id, view)))
        found.sort(key=lambda m: (m.time, m.seq))
        return found[-flt.limit :] if flt.newest else found[: flt.limit]

    async def questions(self, op: Operator, ns_ref: str, limit: int) -> list[wire.MessageOut]:
        view = await self.access.view(op, ns_ref)
        flt = MessageFilter(kind=MsgKind.QUESTION, limit=limit, newest=True)
        return await self.presenter.messages(await self._search(view, flt), None)

    async def pointers(self, op: Operator, ns_ref: str) -> list[wire.PointerOut]:
        ns = (await self.access.owner_view(op, ns_ref)).id
        out: list[wire.PointerOut] = []
        for reader, channel_id, seq in await self.store.pointers.list(ns):
            channel = await self.store.channels.get(ns, channel_id)
            name = label(channel, None) if channel else channel_id
            out.append(wire.PointerOut(reader=reader, channel=name, acked_seq=seq))
        return sorted(out, key=lambda x: (x.channel, x.reader))

    async def audit(
        self, op: Operator, ns_ref: str, limit: int, since: datetime | None = None, until: datetime | None = None
    ) -> list[wire.AuditOut]:
        """The newest ``limit`` entries with since <= time < until; a time without a zone is UTC."""
        ns = (await self.access.owner_view(op, ns_ref)).id
        return await read_audit(self.store, ns, limit, since, until)

    async def backfill_common(self, op: Operator, ns_ref: str | None) -> list[wire.CommonBackfillOut]:
        """Create the ``common`` room where it is missing and add every live agent (not guests).

        For namespaces made before the hub created it. Safe to run again. Owned namespaces only.
        """
        if ns_ref:
            view = await self.access.view(op, ns_ref)
            view.require_owner()
            ids = [view.id]
        else:
            ids = [n.id for n in await self.access.owned(op)]
        return [await self._backfill_one(op, ns) for ns in ids]

    async def _backfill_one(self, op: Operator, ns: str) -> wire.CommonBackfillOut:
        names = {i.name for i in _agents(await self.store.identities.list(ns)) if not i.guest}
        room, created = await self.common.ensure(ns)
        async with self.store.tx():
            added = await self.common.add(room, names)
        await self.common.announce(ns, created, added)
        if created or added:
            await self.ctx.audit(ns, op.name, "room.backfill", "common", detail=",".join(sorted(added)))
        return wire.CommonBackfillOut(ns=ns, created=created, added=sorted(added))

    # --- operator event stream -------------------------------------------------------------

    async def ops_events(
        self, op: Operator, after: int, limit: int = 200
    ) -> tuple[list[wire.EventOut], int]:
        """Events the caller may see, and the last seq scanned (the stream's next cursor).

        Owned namespaces: all their events. Shared namespaces: only events about the
        caller's shared rooms. ``namespace_deleted``: only for its owner. Main key: none.
        """
        if op.person is None:
            return [], after
        scope = await _Scope.build(self.access, op)
        found: list[wire.EventOut] = []
        cursor = after
        while len(found) < limit:
            batch = await self.store.events.list_all(cursor, limit)
            if not batch:
                break
            for event in batch:
                cursor = event.seq
                if scope.shows(event):
                    found.append(event_out(event))
                if len(found) >= limit:
                    break
            if len(batch) < limit:
                break
        return found, cursor

    def ops_topic(self) -> str:
        return OPS_TOPIC

    # --- wake events for supervisors (token callers) ------------------------------------------

    async def wake_events(self, p: Principal, after: int, limit: int = 200) -> tuple[list[wire.EventOut], int]:
        """Wake events for the caller's children (all of them for the admin).

        Returns (events, last_seen_seq) so the stream can skip non-matching
        events without re-reading them.
        """
        await self.ctx.identity(p)
        events = await self.store.events.list(p.ns, after, limit)
        last = events[-1].seq if events else after
        mine = [
            event_out(e)
            for e in events
            if e.type == WAKE_EVENT and (p.is_admin or e.data.get("parent") == p.name)
        ]
        return mine, last

    def wake_topic(self, p: Principal) -> str:
        return events_topic(p.ns)


class _Scope:
    """Which events one operator person may see, computed once per fetch."""

    def __init__(
        self, person: str, owned: set[str], names: dict[str, dict[str, str]],
        views: dict[str, NsView],
    ) -> None:
        self.person = person
        self.owned = owned
        self.names = names  # guest ns -> {shared room name: room id}
        self.views = views  # guest ns -> the caller's view (rooms and floors)

    @classmethod
    async def build(cls, access: OpsAccess, op: Operator) -> "_Scope":
        owned = {n.id for n in await access.owned(op)}
        names: dict[str, dict[str, str]] = {}
        views = {v.id: v for v in await access.shared(op)}
        for view in views.values():
            names[view.id] = {}
            for channel_id in view.rooms:
                channel = await access.store.channels.get(view.id, channel_id)
                if channel is not None:
                    names[view.id][channel.name] = channel.id
        return cls(op.name, owned, names, views)

    def shows(self, event: Event) -> bool:
        if event.ns is None:
            return event.type == NAMESPACE_DELETED and event.data.get("owner") == self.person
        if event.ns in self.owned:
            return True
        view = self.views.get(event.ns)
        if view is None or event.type not in GUEST_EVENTS:
            return False
        if event.type in {"message", "blob_deleted"}:  # both point to one message: its floor
            channel_id = str(event.data.get("channel_id", ""))
            seq = int(event.data.get("seq") or 0)
            return channel_id in view.rooms and seq > view.floor(channel_id)
        channel_id = self.names[event.ns].get(str(event.data.get("room", "")))
        return channel_id is not None and event.seq > view.event_floor(channel_id)


def _above(flt: MessageFilter, channel_id: str, view: NsView) -> MessageFilter:
    """The filter for one shared room, above the guest's history floor there."""
    floor = max(flt.after_seq or 0, view.floor(channel_id))
    return replace(flt, channel_id=channel_id, after_seq=floor or None)


def _agents(identities: list[Identity]) -> list[Identity]:
    """The agents of a namespace: not humans, not revoked."""
    return [i for i in identities if i.role is not Role.HUMAN and i.state is not State.REVOKED]


def _utc(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


async def read_audit(
    store: Store, ns: str, limit: int, since: datetime | None, until: datetime | None
) -> list[wire.AuditOut]:
    """One audit log, newest ``limit`` in [since, until), oldest first. No access check."""
    since, until = _utc(since), _utc(until)
    if since is not None and until is not None and since >= until:
        raise invalid("since must be before until")
    entries = await store.audit.list(ns, limit, since, until)
    return [
        wire.AuditOut(
            ts=e.ts, actor=e.actor, action=e.action, target=e.target, msg_id=e.msg_id, detail=e.detail,
        )
        for e in entries
    ]

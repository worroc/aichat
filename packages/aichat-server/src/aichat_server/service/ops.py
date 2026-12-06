"""Operator views across namespaces, and event streams."""

from aichat_protocol import models as wire

from ..domain import ChannelKind, Event, Identity, MessageFilter, MsgKind, Namespace, Role, State
from ..notify import OPS_TOPIC, events_topic, reader_topic
from ..security import Principal
from .access import label
from .common import CommonRoom
from .context import Ctx
from .namespaces import assign_missing_handles, resolve, updated
from .present import NamespaceCounts, Presenter, namespace_out, ops_identity_out

WAKE_EVENT = "wake_needed"


def event_out(event: Event) -> wire.EventOut:
    return wire.EventOut(seq=event.seq, time=event.time, ns=event.ns, type=event.type, data=event.data)


class OpsService:
    def __init__(self, ctx: Ctx, presenter: Presenter, common: CommonRoom) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.presenter = presenter
        self.common = common

    async def _ns(self, ns_ref: str) -> str:
        """The id of the namespace with this id or handle."""
        return (await resolve(self.store, ns_ref)).id

    async def namespaces(self) -> list[wire.NamespaceOut]:
        return [await self._namespace_out(ns) for ns in await self.store.namespaces.list()]

    async def namespace(self, ns_ref: str) -> wire.NamespaceOut:
        return await self._namespace_out(await resolve(self.store, ns_ref))

    async def _namespace_out(self, ns: Namespace) -> wire.NamespaceOut:
        count, _ = await self.store.messages.usage(ns.id)
        identities = await self.store.identities.list(ns.id)
        agents = _agents(identities)
        counts = NamespaceCounts(
            identities=len(identities),
            agents=len(agents),
            active_agents=sum(1 for i in agents if i.state is State.ACTIVE),
            rooms=len(await self.store.channels.list(ns.id, ChannelKind.ROOM)),
            messages=count,
        )
        return namespace_out(ns, counts)

    async def update_namespace(
        self, ns_ref: str, req: wire.UpdateNamespaceRequest
    ) -> wire.NamespaceOut:
        """Change title, tags or description; validate everything, then write once."""
        async with self.store.tx():
            changed = updated(await resolve(self.store, ns_ref), req)
            await self.store.namespaces.replace(changed)
        await self.ctx.audit(changed.id, "operator", "namespace.update", changed.handle)
        await self.ctx.emit(changed.id, "namespace_updated", {"ns": changed.id, "handle": changed.handle})
        return await self._namespace_out(changed)

    async def assign_missing_handles(self) -> list[str]:
        """Give old namespaces a handle (run at hub start). Returns the new handles."""
        return [n.handle for n in await assign_missing_handles(self.store)]

    async def delete_namespace(self, ns_ref: str) -> str:
        """Remove the namespace with all its agents, rooms, messages and tokens. Returns its id."""
        namespace = await resolve(self.store, ns_ref)
        ns_id = namespace.id
        names = {i.name for i in await self.store.identities.list(ns_id)}
        async with self.store.tx():
            await self.store.delete_namespace(ns_id)
        await self.ctx.emit(None, "namespace_deleted", {"ns": ns_id, "title": namespace.title})
        await self._wake_deleted(ns_id, names)
        return ns_id

    async def _wake_deleted(self, ns_id: str, names: set[str]) -> None:
        """Running waits re-probe at once and fail auth instead of idling to timeout."""
        for name in names:
            await self.ctx.notifier.publish(reader_topic(ns_id, name))
        await self.ctx.notifier.publish(events_topic(ns_id))

    async def identities(self, ns_id: str) -> list[wire.OpsIdentityOut]:
        ns = await self._ns(ns_id)
        items = await self.store.identities.list(ns)
        return [ops_identity_out(i) for i in sorted(items, key=lambda i: i.created_at)]

    async def channels(self, ns_id: str) -> list[wire.ChannelOut]:
        ns = await self._ns(ns_id)
        out: list[wire.ChannelOut] = []
        for channel in await self.store.channels.list(ns):
            members = await self.store.memberships.list_for_channel(ns, channel.id)
            last = await self.store.messages.last_seq(ns, channel.id)
            out.append(
                wire.ChannelOut(
                    id=channel.id,
                    kind=channel.kind.value,
                    name=channel.name,
                    members=sorted(m.name for m in members),
                    history=channel.history.value,
                    messages=last,
                    last_seq=last,
                )
            )
        return sorted(out, key=lambda c: (c.kind, c.name))

    async def messages(
        self,
        ns_id: str,
        *,
        channel_id: str | None,
        sender: str | None,
        kind: str | None,
        thread_id: str | None,
        before_seq: int | None,
        limit: int,
    ) -> wire.MessagesPage:
        ns = await self._ns(ns_id)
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
        found = await self.store.messages.search(ns, flt)
        has_more = len(found) > limit
        shown = found[1:] if has_more else found
        return wire.MessagesPage(
            messages=await self.presenter.messages(shown, None), has_more=has_more
        )

    async def questions(self, ns_id: str, limit: int) -> list[wire.MessageOut]:
        ns = await self._ns(ns_id)
        flt = MessageFilter(kind=MsgKind.QUESTION, limit=limit, newest=True)
        return await self.presenter.messages(await self.store.messages.search(ns, flt), None)

    async def pointers(self, ns_id: str) -> list[wire.PointerOut]:
        ns = await self._ns(ns_id)
        out: list[wire.PointerOut] = []
        for reader, channel_id, seq in await self.store.pointers.list(ns):
            channel = await self.store.channels.get(ns, channel_id)
            name = label(channel, None) if channel else channel_id
            out.append(wire.PointerOut(reader=reader, channel=name, acked_seq=seq))
        return sorted(out, key=lambda x: (x.channel, x.reader))

    async def audit(self, ns_id: str, limit: int) -> list[wire.AuditOut]:
        ns = await self._ns(ns_id)
        entries = await self.store.audit.list(ns, limit)
        return [
            wire.AuditOut(
                ts=e.ts, actor=e.actor, action=e.action, target=e.target,
                msg_id=e.msg_id, detail=e.detail,
            )
            for e in entries
        ]

    async def backfill_common(self, ns_id: str | None) -> list[wire.CommonBackfillOut]:
        """Create the ``common`` room where it is missing and add every live agent.

        For namespaces made before the hub created it. Safe to run again.
        """
        ids = [await self._ns(ns_id)] if ns_id else [n.id for n in await self.store.namespaces.list()]
        return [await self._backfill_one(ns) for ns in ids]

    async def _backfill_one(self, ns: str) -> wire.CommonBackfillOut:
        names = {i.name for i in _agents(await self.store.identities.list(ns))}
        room, created = await self.common.ensure(ns)
        async with self.store.tx():
            added = await self.common.add(room, names)
        await self.common.announce(ns, created, added)
        if created or added:
            await self.ctx.audit(ns, "operator", "room.backfill", "common", detail=",".join(sorted(added)))
        return wire.CommonBackfillOut(ns=ns, created=created, added=sorted(added))

    # --- streams --------------------------------------------------------------------

    async def ops_events(self, after: int, limit: int = 200) -> list[wire.EventOut]:
        return [event_out(e) for e in await self.store.events.list_all(after, limit)]

    def ops_topic(self) -> str:
        return OPS_TOPIC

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


def _agents(identities: list[Identity]) -> list[Identity]:
    """The agents of a namespace: not humans, not revoked."""
    return [i for i in identities if i.role is not Role.HUMAN and i.state is not State.REVOKED]

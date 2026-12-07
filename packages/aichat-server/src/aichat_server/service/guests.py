"""Guests: identities in a namespace that belong to another person.

A person gets a guest agent by accepting an invitation to one room. The
person's guest human seat (one per namespace, for its UI) is a member of
exactly the rooms of the person's live guest agents: ``sync_seat`` keeps it
so after every change of those rooms. Guests never join ``common``.
"""

from dataclasses import replace

from ..domain import ChannelKind, Identity, Membership, Role, State
from ..notify import reader_topic
from ..store.base import Store
from .access import guest_rooms, live_guests
from .context import Ctx


async def revoke_one(store: Store, ident: Identity) -> None:
    """Revoke an identity and all its credentials. Memberships stay (history)."""
    await store.identities.replace(ident.ns, replace(ident, state=State.REVOKED))
    for cred in await store.credentials.list_for(ident.ns, ident.name):
        if not cred.revoked:
            await store.credentials.replace(ident.ns, replace(cred, revoked=True))


class Guests:
    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.store = ctx.store

    async def seat(self, ns: str, person: str) -> Identity | None:
        """The person's live guest human seat in this namespace, if any."""
        humans = [i for i in await live_guests(self.store, ns, person) if i.role is Role.HUMAN]
        return humans[0] if humans else None

    async def sync_seat(self, ns: str, person: str) -> Identity | None:
        """Make the seat a member of exactly the rooms of the person's guest agents.
        With no live guest agent left, revoke the seat. Returns the live seat, if any."""
        seat = await self.seat(ns, person)
        if seat is None:
            return None
        guests = await live_guests(self.store, ns, person)
        if not any(g.role is Role.AGENT for g in guests):
            await self._retire(seat)
            return None
        wanted = set(await guest_rooms(self.store, ns, person))
        current = await self._room_ids(ns, seat.name)
        for channel_id in wanted - current:
            joined = await self.store.messages.last_seq(ns, channel_id)
            membership = Membership(
                ns=ns, channel_id=channel_id, name=seat.name, joined_seq=joined,
                joined_event=await self.store.events.last_seq(),
            )
            await self.store.memberships.add(ns, membership)
        for channel_id in current - wanted:
            await self.store.memberships.remove(ns, channel_id, seat.name)
        await self.ctx.notifier.publish(reader_topic(ns, seat.name))
        return seat

    async def _retire(self, seat: Identity) -> None:
        async with self.store.tx():
            await revoke_one(self.store, seat)
        await self.ctx.notifier.publish(reader_topic(seat.ns, seat.name))
        await self.ctx.audit(seat.ns, "hub", "guest.revoke", seat.guest_of or "", detail=seat.name)
        await self.ctx.emit(seat.ns, "agent_revoked", {"names": [seat.name]})

    async def sync_for(self, ns: str, names: set[str]) -> None:
        """After a room change of these identities: re-sync the seats of their persons."""
        persons: set[str] = set()
        for name in names:
            ident = await self.store.identities.get(ns, name)
            if ident is not None and ident.guest_of:
                persons.add(ident.guest_of)
        for person in sorted(persons):
            await self.sync_seat(ns, person)

    async def _room_ids(self, ns: str, name: str) -> set[str]:
        ids: set[str] = set()
        for membership in await self.store.memberships.list_for_member(ns, name):
            channel = await self.store.channels.get(ns, membership.channel_id)
            if channel is not None and channel.kind is ChannelKind.ROOM:
                ids.add(channel.id)
        return ids

    async def revoke_all(self, ns: str, person: str, actor: str) -> list[str]:
        """Revoke every guest identity of ``person`` in ``ns``. Returns their names."""
        victims = await live_guests(self.store, ns, person)
        async with self.store.tx():
            for ident in victims:
                await revoke_one(self.store, ident)
        names = sorted(v.name for v in victims)
        for name in names:
            await self.ctx.notifier.publish(reader_topic(ns, name))
        if names:
            await self.ctx.audit(ns, actor, "guest.revoke", person, detail=",".join(names))
            await self.ctx.emit(ns, "agent_revoked", {"names": names})
        return names

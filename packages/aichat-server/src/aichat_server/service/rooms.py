"""Rooms, memberships and contacts.

The namespace's admin agent manages them from its token. The owner of the
namespace (a person, in the UI) may also create, rename and delete rooms.
The ``common`` room cannot be renamed or deleted.
"""

import uuid

from aichat_protocol import models as wire
from aichat_protocol.names import name_problem, normalize

from ..domain import (
    Channel,
    ChannelKind,
    History,
    Identity,
    Membership,
    Role,
    forbidden,
    invalid,
    not_found,
)
from ..notify import person_topic, reader_topic
from ..security import Operator, Principal
from .access import OpsAccess
from .common import COMMON_ROOM
from .context import Ctx, now
from .guests import Guests, revoke_one
from .identity import IdentityService


class RoomService:
    def __init__(
        self, ctx: Ctx, identities: IdentityService, guests: Guests, ops_access: OpsAccess
    ) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.identities = identities
        self.guests = guests
        self.ops_access = ops_access

    async def _admin(self, p: Principal) -> None:
        await self.ctx.identity(p)
        if not p.is_admin:
            raise forbidden("admin only")

    async def _live(self, ns: str, name: str) -> str:
        ident = await self.store.identities.get(ns, normalize(name))
        if ident is None or ident.revoked:
            raise not_found(f"agent {name!r}")
        return ident.name

    async def _room(self, ns: str, name: str) -> Channel:
        room = await self.store.channels.get_room(ns, normalize(name))
        if room is None:
            raise not_found("room")
        return room

    async def create_room(self, p: Principal, req: wire.CreateRoomRequest) -> wire.RoomOut:
        await self._admin(p)
        members = {p.name} | {await self._live(p.ns, m) for m in req.members}
        return await self._create(p.ns, p.name, req, members)

    async def _create(
        self, ns: str, actor: str, req: wire.CreateRoomRequest, members: set[str]
    ) -> wire.RoomOut:
        name = _checked_name(req.name)
        room = Channel(
            ns=ns, id=str(uuid.uuid4()), kind=ChannelKind.ROOM, name=name,
            history=History(req.history), created_at=now(),
        )
        async with self.store.tx():
            await self.store.channels.add(ns, room)
            stamp = await self.store.events.last_seq()
            for member in members:
                membership = Membership(
                    ns=ns, channel_id=room.id, name=member, joined_seq=0, joined_event=stamp
                )
                await self.store.memberships.add(ns, membership)
        await self.guests.sync_for(ns, members)
        await self.ctx.audit(ns, actor, "room.create", name)
        await self.ctx.emit(ns, "room_created", {"room": name, "members": sorted(members)})
        return await self.identities.room_out(room)

    # --- the owner of the namespace (operator API) ------------------------------------------

    async def _owner_ns(self, op: Operator, ns_ref: str) -> str:
        view = await self.ops_access.view(op, ns_ref)
        view.require_owner()
        return view.id

    async def _managed(self, ns: str, name: str) -> Channel:
        room = await self._room(ns, name)
        if room.name == COMMON_ROOM:
            raise forbidden(f"the {COMMON_ROOM!r} room cannot be renamed or deleted")
        return room

    async def owner_create(
        self, op: Operator, ns_ref: str, req: wire.CreateRoomRequest
    ) -> wire.RoomOut:
        """The owner creates a room. Its human seat joins when it first posts."""
        ns = await self._owner_ns(op, ns_ref)
        members = {await self._live(ns, m) for m in req.members}
        return await self._create(ns, op.name, req, members)

    async def owner_rename(
        self, op: Operator, ns_ref: str, room_name: str, req: wire.RenameRoomRequest
    ) -> wire.RoomOut:
        """Rename a room. Messages, members and invitations stay with it."""
        ns = await self._owner_ns(op, ns_ref)
        room = await self._managed(ns, room_name)
        name = _checked_name(req.name)
        if name == room.name:
            return await self.identities.room_out(room)
        async with self.store.tx():
            await self.store.rename_room(ns, room.id, name)
        await self._notify(ns, await self._member_names(room), await self._invited(ns, room.name))
        await self.ctx.audit(ns, op.name, "room.rename", f"{room.name}:{name}")
        await self.ctx.emit(ns, "room_renamed", {"room": name, "old": room.name})
        return await self.identities.room_out(await self._room(ns, name))

    async def owner_delete(self, op: Operator, ns_ref: str, room_name: str) -> str:
        """Delete a room with its messages, members, pointers and invitations. A guest
        agent left with no room is revoked. Returns the room's name."""
        ns = await self._owner_ns(op, ns_ref)
        room = await self._managed(ns, room_name)
        members = await self._member_names(room)
        invited = await self._invited(ns, room.name)
        async with self.store.tx():
            await self.store.delete_room(ns, room.id)
            await self._revoke_roomless_guests(ns, members)
        await self.guests.sync_for(ns, members)
        await self._notify(ns, members, invited)
        await self.ctx.audit(ns, op.name, "room.delete", room.name)
        await self.ctx.emit(ns, "room_deleted", {"room": room.name})
        return room.name

    async def _member_names(self, room: Channel) -> set[str]:
        return {m.name for m in await self.store.memberships.list_for_channel(room.ns, room.id)}

    async def _invited(self, ns: str, room: str) -> set[str]:
        return {i.person for i in await self.store.invitations.list(ns) if i.room == room}

    async def _notify(self, ns: str, members: set[str], persons: set[str]) -> None:
        for name in sorted(members):
            await self.ctx.notifier.publish(reader_topic(ns, name))
        for person in sorted(persons):
            await self.ctx.notifier.publish(person_topic(person))

    async def _revoke_roomless_guests(self, ns: str, names: set[str]) -> None:
        """A guest agent exists for its shared rooms: with none left, it is revoked."""
        for name in sorted(names):
            ident = await self.store.identities.get(ns, name)
            if _guest_agent(ident) and not await self._has_room(ns, name):
                await revoke_one(self.store, ident)

    async def _has_room(self, ns: str, name: str) -> bool:
        for membership in await self.store.memberships.list_for_member(ns, name):
            channel = await self.store.channels.get(ns, membership.channel_id)
            if channel is not None and channel.kind is ChannelKind.ROOM:
                return True
        return False

    async def add_member(self, p: Principal, room_name: str, name: str) -> wire.RoomOut:
        await self._admin(p)
        room = await self._room(p.ns, room_name)
        member = await self._live(p.ns, name)
        joined = await self.store.messages.last_seq(p.ns, room.id)
        membership = Membership(
            ns=p.ns, channel_id=room.id, name=member, joined_seq=joined,
            joined_event=await self.store.events.last_seq(),
        )
        await self.store.memberships.add(p.ns, membership)
        await self.guests.sync_for(p.ns, {member})
        await self.ctx.audit(p.ns, p.name, "room.add", f"{room.name}:{member}")
        await self.ctx.emit(p.ns, "member_added", {"room": room.name, "name": member})
        return await self.identities.room_out(room)

    async def remove_member(self, p: Principal, room_name: str, name: str) -> wire.RoomOut:
        await self._admin(p)
        room = await self._room(p.ns, room_name)
        member = normalize(name)
        await self.store.memberships.remove(p.ns, room.id, member)
        await self.ctx.notifier.publish(reader_topic(p.ns, member))
        await self.guests.sync_for(p.ns, {member})
        await self.ctx.audit(p.ns, p.name, "room.remove", f"{room.name}:{member}")
        await self.ctx.emit(p.ns, "member_removed", {"room": room.name, "name": member})
        return await self.identities.room_out(room)

    async def add_contact(self, p: Principal, req: wire.ContactRequest) -> None:
        await self._admin(p)
        a, b = await self._live(p.ns, req.a), await self._live(p.ns, req.b)
        if a == b:
            raise invalid("an agent cannot be its own contact")
        await self.store.contacts.add(p.ns, a, b)
        await self.ctx.audit(p.ns, p.name, "contact.add", f"{a}:{b}")
        await self.ctx.emit(p.ns, "contact_added", {"a": a, "b": b})

    async def remove_contact(self, p: Principal, req: wire.ContactRequest) -> None:
        await self._admin(p)
        a, b = normalize(req.a), normalize(req.b)
        await self.store.contacts.remove(p.ns, a, b)
        for who in (a, b):
            await self.ctx.notifier.publish(reader_topic(p.ns, who))
        await self.ctx.audit(p.ns, p.name, "contact.remove", f"{a}:{b}")
        await self.ctx.emit(p.ns, "contact_removed", {"a": a, "b": b})


def _checked_name(raw: str) -> str:
    name = normalize(raw)
    problem = name_problem(name)
    if problem:
        raise invalid(problem)
    return name


def _guest_agent(ident: Identity | None) -> bool:
    return (
        ident is not None and bool(ident.guest_of) and ident.role is Role.AGENT
        and not ident.revoked
    )

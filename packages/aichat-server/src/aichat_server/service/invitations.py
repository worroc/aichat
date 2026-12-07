"""Invitations: how a person's guest agent gets into one room of another person's namespace.

The owner (or the namespace's admin agent) invites a person to a room. The
person accepts: the hub creates a pending guest agent (``guest_of`` = the
person) that is a member of that room only, and returns its join code once.
The room is then *shared*. The guest never joins ``common``.
"""

import re
import uuid
from dataclasses import replace
from datetime import timedelta

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode
from aichat_protocol.names import HUMAN_PREFIX, confusable_with, name_problem, normalize

from ..domain import (
    Channel,
    DomainError,
    Identity,
    Invitation,
    InvitationState,
    Membership,
    Namespace,
    Role,
    State,
    forbidden,
    invalid,
    not_found,
)
from ..notify import person_topic
from ..security import Operator, Principal
from .access import OpsAccess, require_person
from .context import Ctx, now
from .guests import Guests, revoke_one
from .identity import IdentityService
from .people import PeopleService
from .present import invitation_out, my_invitation_out
from .waits import wait_until

GUEST_SUFFIX = "-guest"
MAX_SUFFIX = 100


def guest_base(person: str) -> str:
    """``<person>-guest`` made into a valid agent name (person names allow more characters)."""
    base = re.sub(r"[^a-z0-9-]", "-", person.lower())
    if not base[:1].isalpha() or base.startswith(HUMAN_PREFIX):
        base = "g-" + base
    return base[: 32 - len(GUEST_SUFFIX) - 4] + GUEST_SUFFIX


def closed(inv: Invitation) -> DomainError:
    return DomainError(ErrorCode.INVITATION_CLOSED, f"the invitation is {inv.state.value}")


def _usable(ident: Identity | None, person: str) -> bool:
    """An existing live guest agent of this person: accepting just adds it to the room."""
    return (
        ident is not None and ident.guest_of == person and ident.role is Role.AGENT
        and not ident.revoked
    )


def pick_agent_name(identities: dict[str, Identity], person: str, base: str) -> tuple[str, bool]:
    """(name, exists): ``base``, else ``base-2``, ``base-3``... skipping names of others."""
    problem = name_problem(base)
    if problem:
        raise invalid(f"agent_name: {problem}")
    for number in range(1, MAX_SUFFIX):
        candidate = base if number == 1 else f"{base[: 32 - 4]}-{number}"
        found = identities.get(candidate)
        if _usable(found, person):
            return candidate, True
        if found is None and not confusable_with(candidate, set(identities)):
            return candidate, False
    raise invalid("no free agent name for this guest")


class InvitationService:
    def __init__(
        self,
        ctx: Ctx,
        ops_access: OpsAccess,
        identities: IdentityService,
        guests: Guests,
        people: PeopleService,
    ) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.ops_access = ops_access
        self.identities = identities
        self.guests = guests
        self.people = people

    # --- invite ---------------------------------------------------------------------------

    async def invite(
        self, op: Operator, ns_ref: str, req: wire.CreateInvitationRequest
    ) -> wire.InvitationOut:
        view = await self.ops_access.view(op, ns_ref)
        view.require_owner()
        return await self._invite(view.namespace, op.name, req)

    async def invite_as_admin(self, p: Principal, req: wire.CreateInvitationRequest) -> wire.InvitationOut:
        """The admin agent invites into its own namespace (from its token)."""
        await self.ctx.identity(p)
        namespace = await self.store.namespaces.get(p.ns)
        if namespace is None or not namespace.owner:
            raise forbidden("this namespace has no owner; an operator must set one first")
        return await self._invite(namespace, p.name, req)

    async def _invite(
        self, namespace: Namespace, inviter: str, req: wire.CreateInvitationRequest
    ) -> wire.InvitationOut:
        person = req.person.strip()
        if await self.store.people.get(person) is None:
            raise not_found("person")
        if person == namespace.owner:
            raise invalid("the owner cannot be invited to its own namespace")
        room = await self._room(namespace.id, req.room)
        async with self.store.tx():
            await self._check_no_open(namespace.id, room.name, person)
            identities = {i.name: i for i in await self.store.identities.list(namespace.id)}
            base = normalize(req.agent_name) if req.agent_name else guest_base(person)
            name, _ = pick_agent_name(identities, person, base)
            inv = self._new(namespace.id, room.name, person, name, req.message.strip(), inviter)
            await self.store.invitations.add(namespace.id, inv)
        await self.ctx.audit(namespace.id, inviter, "invitation.create", f"{room.name}:{person}", detail=inv.id)
        await self.ctx.emit(namespace.id, "invitation_created", {"id": inv.id, "room": room.name, "person": person})
        await self.ctx.notifier.publish(person_topic(person))
        return invitation_out(inv)

    async def _room(self, ns: str, raw: str) -> Channel:
        room = await self.store.channels.get_room(ns, normalize(raw))
        if room is None:
            raise not_found("room")
        return room

    async def _check_no_open(self, ns: str, room: str, person: str) -> None:
        at = now()
        for inv in await self.store.invitations.list(ns):
            same = inv.room == room and inv.person == person
            if same and inv.current(at).state is InvitationState.OPEN:
                raise DomainError(ErrorCode.ALREADY_EXISTS, "an open invitation for this person and room exists")

    def _new(self, ns: str, room: str, person: str, name: str, message: str, inviter: str) -> Invitation:
        created = now()
        return Invitation(
            id=str(uuid.uuid4()), ns=ns, room=room, person=person, agent_name=name,
            message=message, inviter=inviter, created_at=created,
            expires_at=created + timedelta(seconds=self.ctx.settings.invitation_ttl),
        )

    # --- the owner manages them ---------------------------------------------------------------

    async def list_for_ns(self, op: Operator, ns_ref: str) -> list[wire.InvitationOut]:
        view = await self.ops_access.view(op, ns_ref)
        view.require_owner()
        at = now()
        return [invitation_out(i.current(at)) for i in await self.store.invitations.list(view.id)]

    async def cancel(self, op: Operator, ns_ref: str, inv_id: str) -> wire.InvitationOut:
        """Withdraw an open invitation. It is deleted, not kept: the audit log keeps the record."""
        view = await self.ops_access.view(op, ns_ref)
        view.require_owner()
        inv = await self.store.invitations.get(view.id, inv_id)
        if inv is None:
            raise not_found("invitation")
        async with self.store.tx():  # the same lock as accept
            await self._still_open(inv)
            if not await self.store.invitations.delete(inv.ns, inv.id, InvitationState.OPEN):
                raise closed(await self._reload(inv))
        await self.ctx.notifier.publish(person_topic(inv.person))
        await self.ctx.audit(view.id, op.name, "invitation.cancel", f"{inv.room}:{inv.person}", detail=inv.id)
        await self._emit_state(inv, "invitation_cancelled")
        return invitation_out(replace(inv, state=InvitationState.CANCELLED))

    async def _move(self, inv: Invitation, state: InvitationState) -> None:
        """Change an open invitation's state (compare and set); else ``invitation_closed``."""
        async with self.store.tx():  # the same lock as accept: one state change at a time
            await self._still_open(inv)
            if not await self.store.invitations.set_state(inv.ns, inv.id, InvitationState.OPEN, state):
                raise closed(await self._reload(inv))
        await self.ctx.notifier.publish(person_topic(inv.person))

    async def _still_open(self, inv: Invitation) -> None:
        """Re-read under the lock: the caller's copy may be stale."""
        found = await self.store.invitations.get(inv.ns, inv.id)
        if found is None:
            raise not_found("invitation")
        current = found.current(now())
        if current.state is not InvitationState.OPEN:
            raise closed(current)

    async def _emit_state(self, inv: Invitation, type_: str) -> None:
        """Owner-only events (a guest's event filter drops them): the UI's pending marks."""
        await self.ctx.emit(inv.ns, type_, {"id": inv.id, "room": inv.room, "person": inv.person})

    async def _reload(self, inv: Invitation) -> Invitation:
        found = await self.store.invitations.get(inv.ns, inv.id)
        return (found or inv).current(now())

    # --- the invited person ---------------------------------------------------------------------

    async def mine(self, op: Operator, wait: float, include_accepted: bool) -> list[wire.MyInvitationOut]:
        person = _person(op)
        wanted = {InvitationState.OPEN} | ({InvitationState.ACCEPTED} if include_accepted else set())

        async def probe() -> tuple[list[wire.MyInvitationOut], bool]:
            await self.people.still_valid(op)
            found = await self._mine(person, wanted)
            return found, bool(found)

        found, _ = await wait_until(
            self.ctx.notifier,
            self.ctx.waits,
            ("person", person),
            (person_topic(person),),
            probe,
            min(wait, self.ctx.settings.max_wait),
            self.ctx.settings.max_waits_per_reader,
        )
        return found

    async def _mine(self, person: str, wanted: set[InvitationState]) -> list[wire.MyInvitationOut]:
        out: list[wire.MyInvitationOut] = []
        at = now()
        for inv in await self.store.invitations.list_for_person(person):
            inv = inv.current(at)
            namespace = await self.store.namespaces.get(inv.ns)
            if inv.state in wanted and namespace is not None:
                out.append(my_invitation_out(inv, namespace))
        return out

    async def _find_mine(self, person: str, inv_id: str) -> Invitation:
        for inv in await self.store.invitations.list_for_person(person):
            if inv.id == inv_id:
                return inv
        raise not_found("invitation")

    async def decline(self, op: Operator, inv_id: str) -> wire.MyInvitationOut:
        person = _person(op)
        inv = await self._find_mine(person, inv_id)
        await self._move(inv, InvitationState.DECLINED)
        await self.ctx.audit(inv.ns, person, "invitation.decline", f"{inv.room}:{person}", detail=inv.id)
        await self._emit_state(inv, "invitation_declined")
        return await self._my_out(await self._reload(inv))

    async def _my_out(self, inv: Invitation) -> wire.MyInvitationOut:
        namespace = await self.store.namespaces.get(inv.ns)
        if namespace is None:
            raise not_found("invitation")
        return my_invitation_out(inv, namespace)

    async def accept(self, op: Operator, inv_id: str) -> wire.AcceptInvitationResponse:
        person = _person(op)
        inv = await self._find_mine(person, inv_id)
        namespace = await self.store.namespaces.get(inv.ns)
        if namespace is None or not namespace.owner or namespace.owner == person:
            raise not_found("invitation")
        async with self.store.tx():
            await require_person(self.store, person)
            await self._still_open(inv)
            room = await self._room(inv.ns, inv.room)
            identities = {i.name: i for i in await self.store.identities.list(inv.ns)}
            name, exists = pick_agent_name(identities, person, inv.agent_name)
            # Validate first, write last: every state change runs under this lock, so the
            # compare-and-set below cannot lose; a failed write leaves the invitation open
            # (a retry reuses the half-made guest and gives it a fresh code).
            code = await self._accept_code(inv.ns, name, person, identities.get(name))
            was_member = await self.store.memberships.get(inv.ns, room.id, name) is not None
            joined = await self.store.messages.last_seq(inv.ns, room.id)
            membership = Membership(
                ns=inv.ns, channel_id=room.id, name=name, joined_seq=joined,
                joined_event=await self.store.events.last_seq(),
            )
            await self.store.memberships.add(inv.ns, membership)
            if not await self.store.invitations.set_state(
                inv.ns, inv.id, InvitationState.OPEN, InvitationState.ACCEPTED
            ):
                await self._undo_accept(inv.ns, room.id, name, exists, was_member)
                raise closed(await self._reload(inv))
        await self._after_accept(inv, room, name, exists)
        return wire.AcceptInvitationResponse(
            ns_id=namespace.id, handle=namespace.handle, room=room.name, agent_name=name,
            join_code=code,
        )

    async def _undo_accept(
        self, ns: str, room_id: str, name: str, existed: bool, was_member: bool
    ) -> None:
        """The compare-and-set lost (should not happen under the lock): take back what
        this accept wrote. A new guest is revoked; a reused one only leaves the room."""
        if not was_member:
            await self.store.memberships.remove(ns, room_id, name)
        ident = await self.store.identities.get(ns, name)
        if ident is not None and not existed:
            await revoke_one(self.store, ident)

    async def _accept_code(self, ns: str, name: str, person: str, found: Identity | None) -> str | None:
        """A new guest gets a join code. A reused guest gets a fresh one only while it is
        still pending (it never joined, so its first code may have expired)."""
        if found is None:
            return await self.identities.add_guest_agent(ns, name, person)
        if found.state is State.PENDING:
            return await self.identities.guest_code(ns, name)
        return None

    async def _after_accept(self, inv: Invitation, room: Channel, name: str, exists: bool) -> None:
        await self.guests.sync_seat(inv.ns, inv.person)
        await self.ctx.audit(inv.ns, inv.person, "invitation.accept", f"{room.name}:{name}", detail=inv.id)
        await self._emit_state(inv, "invitation_accepted")
        if not exists:
            await self.ctx.emit(inv.ns, "agent_created", {"name": name, "parent": None})
        await self.ctx.emit(inv.ns, "member_added", {"room": room.name, "name": name})
        await self.ctx.notifier.publish(person_topic(inv.person))

    async def leave(self, op: Operator, ns_ref: str) -> wire.LeaveSharedResponse:
        """Revoke all the caller's guest identities in a namespace shared with it."""
        person = _person(op)
        view = await self.ops_access.view(op, ns_ref)
        if view.owner:
            raise invalid("you own this namespace; delete it instead")
        revoked = await self.guests.revoke_all(view.id, person, person)
        return wire.LeaveSharedResponse(ns_id=view.id, revoked=revoked)


    async def add_agent(
        self, op: Operator, ns_ref: str, req: wire.AddGuestAgentRequest
    ) -> wire.AcceptInvitationResponse:
        """One more guest agent of the caller in a room already shared with it: no new
        invitation. It never gets more than the owner shared (only the caller's shared rooms)."""
        person = _person(op)
        view = await self.ops_access.view(op, ns_ref)
        if view.owner:
            raise invalid("you own this namespace; add agents with aichat agent spawn")
        room = await self._room(view.id, req.room)
        if room.id not in view.rooms:
            raise not_found("room")
        async with self.store.tx():
            await require_person(self.store, person)
            identities = {i.name: i for i in await self.store.identities.list(view.id)}
            name, exists = pick_agent_name(identities, person, normalize(req.name))
            if exists and await self.store.memberships.get(view.id, room.id, name) is not None:
                raise DomainError(ErrorCode.ALREADY_EXISTS, f"{name} is already in #{room.name}")
            code = await self._accept_code(view.id, name, person, identities.get(name))
            joined = await self.store.messages.last_seq(view.id, room.id)
            await self.store.memberships.add(view.id, Membership(
                ns=view.id, channel_id=room.id, name=name, joined_seq=joined,
                joined_event=await self.store.events.last_seq(),
            ))
        await self.guests.sync_seat(view.id, person)
        await self.ctx.audit(view.id, person, "guest.agent_add", f"{room.name}:{name}")
        if not exists:
            await self.ctx.emit(view.id, "agent_created", {"name": name, "parent": None})
        await self.ctx.emit(view.id, "member_added", {"room": room.name, "name": name})
        await self.ctx.notifier.publish(person_topic(person))
        return wire.AcceptInvitationResponse(
            ns_id=view.id, handle=view.namespace.handle, room=room.name, agent_name=name, join_code=code,
        )

    async def guest_code(self, op: Operator, ns_ref: str, name: str) -> wire.RejoinResponse:
        """A fresh join code for one of the caller's own live guest agents in a namespace
        shared with it (its first code expired, or its session lost the token)."""
        person = _person(op)
        view = await self.ops_access.view(op, ns_ref)
        ident = None if view.owner else await self.store.identities.get(view.id, normalize(name))
        if not _usable(ident, person):
            raise not_found("agent")
        async with self.store.tx():
            code = await self.identities.guest_code(view.id, ident.name)
        await self.ctx.audit(view.id, person, "agent.guest_code", ident.name)
        return wire.RejoinResponse(name=ident.name, join_code=code)


def _person(op: Operator) -> str:
    if op.person is None:
        raise forbidden("the main key has no invitations; use a person's key")
    return op.person

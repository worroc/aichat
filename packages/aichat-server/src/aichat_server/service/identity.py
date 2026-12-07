"""Namespaces, identities, join codes, revocation, presence and directory."""

import re
import uuid
from dataclasses import replace
from datetime import timedelta

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode
from aichat_protocol.names import HUMAN_PREFIX as HUMAN_NAME_PREFIX
from aichat_protocol.names import confusable_with, name_problem, normalize

from ..domain import (
    Channel,
    ChannelKind,
    CredKind,
    Credential,
    DomainError,
    Identity,
    Kind,
    Membership,
    Namespace,
    Role,
    State,
    forbidden,
    invalid,
    not_found,
    unauthorized,
)
from ..notify import reader_topic
from ..security import (
    HUMAN_PREFIX,
    JOIN_PREFIX,
    TOKEN_PREFIX,
    Operator,
    Principal,
    hash_secret,
    new_secret,
)
from .access import Access, NsView, OpsAccess, require_person, shared_with
from .common import COMMON_ROOM, CommonRoom
from .context import Ctx, now
from .guests import Guests, revoke_one
from .lifetime import Lifetime
from .namespaces import clean_description, clean_tags, pick_handle
from .present import identity_out, launch_out

TAG_PREFIX = "tag:"
# Shown in the envelope header (from=bob@MACHINE): no spaces, brackets or newlines.
MACHINE_RE = re.compile(r"[A-Za-z0-9._-]{1,128}")


def clean_machine(raw: str | None) -> str | None:
    """The machine a client claims: a hint, not a secret. Anything unusual means unknown."""
    value = (raw or "").strip()
    return value if MACHINE_RE.fullmatch(value) else None


def seat_name(person: str, existing: set[str]) -> str:
    """``human-<person>`` as a valid human name; ``-2``, ``-3``... past any taken name."""
    base = HUMAN_NAME_PREFIX + re.sub(r"[^a-z0-9-]", "-", person.lower())[:20]
    for number in range(1, 1000):
        candidate = base if number == 1 else f"{base}-{number}"
        if candidate not in existing and not confusable_with(candidate, existing):
            return candidate
    raise invalid("no free name for the guest seat")


class IdentityService:
    def __init__(
        self,
        ctx: Ctx,
        access: Access,
        lifetime: Lifetime,
        common: CommonRoom,
        ops_access: OpsAccess,
        guests: Guests,
    ) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.access = access
        self.lifetime = lifetime
        self.common = common
        self.ops_access = ops_access
        self.guests = guests

    # --- authentication -------------------------------------------------------

    async def authenticate(self, token: str, machine: str | None = None) -> Principal:
        """``machine``: the caller's ``X-Aichat-Machine`` header; stored when it changed."""
        cred = await self.store.credentials.resolve(hash_secret(token))
        if cred is None or cred.kind is not CredKind.TOKEN or cred.revoked:
            raise unauthorized()
        ident = await self.store.identities.get(cred.ns, cred.name)
        if ident is None or ident.revoked:
            raise unauthorized()
        await self._touch(ident, clean_machine(machine))
        return Principal(
            ns=ident.ns, name=ident.name, role=ident.role, kind=ident.kind, guest_of=ident.guest_of
        )

    async def _touch(self, ident: Identity, machine: str | None) -> None:
        stamp = now()
        interval = timedelta(seconds=self.ctx.settings.last_seen_interval)
        moved = machine is not None and machine != ident.machine
        if moved or ident.last_seen is None or stamp - ident.last_seen >= interval:
            updated = replace(ident, last_seen=stamp, machine=machine or ident.machine)
            await self.store.identities.replace(ident.ns, updated)

    # --- namespaces -----------------------------------------------------------

    async def create_namespace(
        self, op: Operator, req: wire.CreateNamespaceRequest
    ) -> wire.CreateNamespaceResponse:
        """A person creates it and owns it. The main key manages people only."""
        if op.person is None:
            raise forbidden("the main key cannot own namespaces; use a person's key")
        admin_name = self._checked_name(req.admin_name, set())
        tags, description = clean_tags(req.tags), clean_description(req.description)
        ns_id = str(uuid.uuid4())
        admin = self._new_identity(
            ns_id, admin_name, Role.ADMIN, Kind.PROCESS, None, req.provider, req.admin_description
        )
        code = new_secret(JOIN_PREFIX)
        async with self.store.tx():
            await require_person(self.store, op.person)
            ns = Namespace(
                id=ns_id, created_at=now(), title=req.title.strip(),
                handle=await pick_handle(self.store), tags=tags, description=description,
                owner=op.person,
            )
            await self.store.namespaces.add(ns)
            await self.store.identities.add(ns.id, admin)
            await self.store.credentials.add(ns.id, self._join_cred(ns.id, admin_name, code))
            room, created = await self.common.ensure(ns.id)
            added = await self.common.add(room, {admin_name})
        await self.ctx.audit(ns.id, op.name, "namespace.create", admin_name)
        await self.ctx.emit(
            ns.id, "namespace_created", {"admin": admin_name, "title": ns.title, "handle": ns.handle}
        )
        await self.common.announce(ns.id, created, added)
        return wire.CreateNamespaceResponse(
            ns_id=ns.id, handle=ns.handle, title=ns.title, admin_name=admin_name, join_code=code
        )

    # --- agents -----------------------------------------------------------------

    async def create_agent(
        self, p: Principal, req: wire.CreateAgentRequest
    ) -> wire.CreateAgentResponse:
        creator = await self.ctx.identity(p)
        kind = self._check_depth(creator, Kind(req.kind))
        identities = await self.store.identities.list(p.ns)
        name = self._pick_name(req, {i.name for i in identities})
        contacts = await self._resolve_contacts(p, req.contacts, identities)
        experts = await self._resolve_experts(p, req.depends_on, identities)
        rooms = await self._resolve_rooms(p, req.rooms)
        ident = self._new_identity(
            p.ns, name, Role.AGENT, kind, creator.name, req.provider, req.description,
            tags=frozenset(normalize(t) for t in req.tags),
            session_ref=req.session_ref,
            resume_template=req.resume_template,
            depends_on=frozenset(experts),
        )
        code = new_secret(JOIN_PREFIX)
        common, created = await self.common.ensure(p.ns)
        async with self.store.tx():
            await self.store.identities.add(p.ns, ident)
            await self.store.credentials.add(p.ns, self._join_cred(p.ns, name, code))
            await self._link(p.ns, name, {creator.name} | contacts | experts, rooms)
            added = await self.common.add(common, {name})
        await self.lifetime.reopen(p.ns, experts)
        await self.ctx.audit(p.ns, p.name, "agent.create", name, detail=kind.value)
        await self.ctx.emit(p.ns, "agent_created", {"name": name, "parent": creator.name})
        await self.common.announce(p.ns, created, added)
        return wire.CreateAgentResponse(
            name=name,
            join_code=code,
            kind=kind.value,
            parent=creator.name,
            contacts=sorted({creator.name} | contacts | experts),
            rooms=sorted({r.name for r in rooms} | {COMMON_ROOM}),
            tags=sorted(ident.tags),
            depends_on=sorted(experts),
        )

    def _check_depth(self, creator: Identity, wanted: Kind) -> Kind:
        if creator.guest:
            raise forbidden("guests cannot create agents")
        if creator.kind is Kind.SUBAGENT:
            raise DomainError(ErrorCode.DEPTH_EXCEEDED, "subagents cannot create agents")
        if creator.role is Role.HUMAN:
            raise forbidden("humans cannot create agents")
        if wanted is Kind.PROCESS and creator.role is not Role.ADMIN:
            raise forbidden("only the admin creates processes; create a subagent instead")
        return wanted

    def _pick_name(self, req: wire.CreateAgentRequest, existing: set[str]) -> str:
        if req.name:
            return self._checked_name(req.name, existing)
        if not req.name_prefix:
            raise invalid("name or name_prefix is required")
        prefix = normalize(req.name_prefix)
        for number in range(1, 10_000):
            candidate = f"{prefix}-{number}"
            if candidate in existing or confusable_with(candidate, existing):
                continue
            return self._checked_name(candidate, existing)
        raise invalid("no free name for this prefix")

    def _checked_name(self, raw: str, existing: set[str], *, human: bool = False) -> str:
        name = normalize(raw)
        problem = name_problem(name, human=human)
        if problem:
            raise invalid(problem)
        if name in existing:
            raise DomainError(ErrorCode.ALREADY_EXISTS, f"name {name!r} is taken")
        similar = confusable_with(name, existing)
        if similar:
            raise invalid(f"name {name!r} is too similar to {similar!r}")
        return name

    async def _resolve_contacts(
        self, p: Principal, requested: list[str], identities: list[Identity]
    ) -> set[str]:
        live = {i.name: i for i in identities if not i.revoked}
        visible = await self.access.visible_names(p)
        allowed = set(live) if p.is_admin else visible & set(live)
        result: set[str] = set()
        for item in requested:
            result |= self._expand_contact(normalize(item), live, allowed)
        return result

    def _expand_contact(self, item: str, live: dict[str, Identity], allowed: set[str]) -> set[str]:
        if item.startswith(TAG_PREFIX):
            tag = item.removeprefix(TAG_PREFIX)
            return {n for n in allowed if tag in live[n].tags}
        if item not in allowed:
            raise not_found(f"contact {item!r}")
        return {item}

    async def _resolve_experts(
        self, p: Principal, requested: list[str], identities: list[Identity]
    ) -> set[str]:
        """Experts must already exist, so a dependency cycle cannot be built."""
        live = {i.name for i in identities if not i.revoked and i.role is Role.AGENT}
        allowed = live if p.is_admin else await self.access.visible_names(p) & live
        experts = {normalize(n) for n in requested}
        unknown = experts - allowed
        if unknown:
            raise not_found(f"expert {sorted(unknown)[0]!r}")
        return experts

    async def _resolve_rooms(self, p: Principal, names: list[str]) -> list[Channel]:
        rooms: list[Channel] = []
        for raw in names:
            room = await self.store.channels.get_room(p.ns, normalize(raw))
            member = room and await self.store.memberships.get(p.ns, room.id, p.name)
            if room is None or (not p.is_admin and member is None):
                raise not_found(f"room {raw!r}")
            rooms.append(room)
        return rooms

    async def _link(self, ns: str, name: str, contacts: set[str], rooms: list[Channel]) -> None:
        for contact in contacts:
            await self.store.contacts.add(ns, name, contact)
        for room in rooms:
            joined = await self.store.messages.last_seq(ns, room.id)
            await self.store.memberships.add(
                ns, Membership(ns=ns, channel_id=room.id, name=name, joined_seq=joined)
            )

    def _new_identity(
        self,
        ns: str,
        name: str,
        role: Role,
        kind: Kind,
        parent: str | None,
        provider: str,
        description: str,
        *,
        tags: frozenset[str] = frozenset(),
        session_ref: str | None = None,
        resume_template: str | None = None,
        state: State = State.PENDING,
        depends_on: frozenset[str] = frozenset(),
        guest_of: str | None = None,
    ) -> Identity:
        return Identity(
            ns=ns,
            uid=str(uuid.uuid4()),
            name=name,
            role=role,
            kind=kind,
            parent=parent,
            depth=1 if kind is Kind.SUBAGENT else 0,
            state=state,
            tags=tags,
            provider=provider,
            description=description,
            session_ref=session_ref,
            resume_template=resume_template,
            created_at=now(),
            depends_on=depends_on,
            guest_of=guest_of,
        )

    def _join_cred(self, ns: str, name: str, code: str) -> Credential:
        return Credential(
            hash=hash_secret(code),
            ns=ns,
            name=name,
            kind=CredKind.JOIN,
            created_at=now(),
            expires_at=now() + timedelta(seconds=self.ctx.settings.join_ttl),
        )

    # --- join -------------------------------------------------------------------

    async def join(self, code: str, machine: str | None = None) -> wire.JoinResponse:
        async with self.store.tx():
            cred = await self.store.credentials.resolve(hash_secret(code))
            if cred is None or cred.kind is not CredKind.JOIN:
                raise unauthorized("invalid join code")
            if cred.used_at is not None:
                await self._report_reuse(cred)
                raise unauthorized("join code already used")
            ident = await self.store.identities.get(cred.ns, cred.name)
            expired = cred.expires_at is not None and cred.expires_at <= now()
            if cred.revoked or expired or ident is None or ident.revoked:
                raise unauthorized("join code expired or revoked")
            token = new_secret(TOKEN_PREFIX)
            await self._consume_join(cred, ident, token, clean_machine(machine))
        await self.ctx.audit(ident.ns, ident.name, "agent.join")
        await self.ctx.emit(ident.ns, "agent_joined", {"name": ident.name})
        return wire.JoinResponse(
            name=ident.name, token=token, role=ident.role.value, kind=ident.kind.value
        )

    async def _consume_join(
        self, cred: Credential, ident: Identity, token: str, machine: str | None
    ) -> None:
        await self.store.credentials.replace(cred.ns, replace(cred, used_at=now()))
        await self._revoke_tokens(ident.ns, ident.name)
        await self.store.credentials.add(ident.ns, self._token_cred(ident.ns, ident.name, token))
        state = State.ACTIVE if ident.state in {State.PENDING, State.PARKED} else ident.state
        updated = replace(ident, state=state, last_seen=now(), machine=machine or ident.machine)
        await self.store.identities.replace(ident.ns, updated)

    def _token_cred(self, ns: str, name: str, token: str) -> Credential:
        return Credential(
            hash=hash_secret(token), ns=ns, name=name, kind=CredKind.TOKEN,
            created_at=now(), expires_at=None,
        )

    async def _report_reuse(self, cred: Credential) -> None:
        await self.ctx.audit(cred.ns, "unknown", "join.reused", cred.name)
        await self.ctx.emit(cred.ns, "alert", {"alert": "join_code_reused", "name": cred.name})

    async def _revoke_tokens(self, ns: str, name: str) -> None:
        for cred in await self.store.credentials.list_for(ns, name):
            if cred.kind is CredKind.TOKEN and not cred.revoked:
                await self.store.credentials.replace(ns, replace(cred, revoked=True))

    # --- rejoin / revoke ----------------------------------------------------------

    async def rejoin(self, p: Principal, name: str) -> wire.RejoinResponse:
        target = await self._managed_target(p, name)
        if target.guest:
            raise forbidden("a guest belongs to its person: it cannot be given a new join code")
        code = new_secret(JOIN_PREFIX)
        await self.store.credentials.add(p.ns, self._join_cred(p.ns, target.name, code))
        await self.ctx.audit(p.ns, p.name, "agent.rejoin", target.name)
        return wire.RejoinResponse(name=target.name, join_code=code)

    async def revoke(self, p: Principal, name: str) -> list[str]:
        target = await self._managed_target(p, name)
        if target.name == p.name:
            raise forbidden("cannot revoke yourself")
        victims = await self._descendants(p.ns, target)
        async with self.store.tx():
            for ident in victims:
                await self._revoke_one(ident)
        names = [v.name for v in victims]
        for victim in names:
            await self.ctx.notifier.publish(reader_topic(p.ns, victim))
        await self.guests.sync_for(p.ns, set(names))
        for victim in victims:
            await self.lifetime.release(victim)
        await self.ctx.audit(p.ns, p.name, "agent.revoke", ",".join(names))
        await self.ctx.emit(p.ns, "agent_revoked", {"names": names})
        return names

    async def _managed_target(self, p: Principal, name: str) -> Identity:
        target = await self.store.identities.get(p.ns, normalize(name))
        visible = await self.access.visible_names(p) | {p.name}
        if target is None or target.name not in visible or target.revoked:
            raise not_found("agent")
        if not p.is_admin and target.parent != p.name:
            raise forbidden("you can manage only your own children")
        return target

    async def _descendants(self, ns: str, root: Identity) -> list[Identity]:
        everyone = await self.store.identities.list(ns)
        found = [root]
        frontier = {root.name}
        while frontier:
            children = [i for i in everyone if i.parent in frontier and not i.revoked]
            found.extend(children)
            frontier = {c.name for c in children}
        return found

    async def _revoke_one(self, ident: Identity) -> None:
        await revoke_one(self.store, ident)

    # --- humans ---------------------------------------------------------------------

    async def create_human(self, op: Operator, ns_ref: str, name: str) -> wire.HumanResponse:
        """A token for a human seat. The owner: any (non-guest) human name.

        A guest person: its own guest seat, a member of its shared rooms only. The hub
        picks its name (``human-<person>``); the requested name is ignored, so a guest
        learns nothing about the names in the namespace.
        """
        view = await self.ops_access.view(op, ns_ref)
        if view.owner:
            ident = await self._human_identity(view.id, normalize(name))
        else:
            ident = await self._guest_seat(view)
        token = new_secret(HUMAN_PREFIX)
        await self.store.credentials.add(view.id, self._token_cred(view.id, ident.name, token))
        await self.ctx.audit(view.id, op.name, "human.token", ident.name)
        return wire.HumanResponse(name=ident.name, token=token)

    async def _human_identity(self, ns: str, name: str, guest_of: str | None = None) -> Identity:
        current = await self.store.identities.get(ns, name)
        if current is not None:
            mine = current.role is Role.HUMAN and current.guest_of == guest_of
            if not mine or current.revoked:
                raise DomainError(ErrorCode.ALREADY_EXISTS, f"name {name!r} is taken")
            return current
        existing = {i.name for i in await self.store.identities.list(ns)}
        checked = self._checked_name(name, existing, human=True)
        ident = self._new_identity(
            ns, checked, Role.HUMAN, Kind.HUMAN, None, "human", "human operator",
            state=State.ACTIVE, guest_of=guest_of,
        )
        await self.store.identities.add(ns, ident)
        return ident

    async def _guest_seat(self, view: NsView) -> Identity:
        seat = await self.guests.seat(view.id, view.person)
        if seat is None:
            async with self.store.tx():
                await require_person(self.store, view.person)
                existing = {i.name for i in await self.store.identities.list(view.id)}
                name = seat_name(view.person, existing)
                seat = await self._human_identity(view.id, name, guest_of=view.person)
            await self.ctx.emit(view.id, "agent_created", {"name": seat.name, "parent": None})
        live = await self.guests.sync_seat(view.id, view.person)
        if live is None:
            raise not_found("namespace")
        return live

    # --- guests (invitations) ---------------------------------------------------------

    def checked_name(self, raw: str, existing: set[str]) -> str:
        """An agent name that is valid, free and not confusable with ``existing``."""
        return self._checked_name(raw, existing)

    async def add_guest_agent(self, ns: str, name: str, person: str) -> str:
        """Write a pending guest agent (no parent, no contacts, no rooms). Returns its join code.

        Call inside ``store.tx()`` after every check; the caller adds the room.
        """
        ident = self._new_identity(
            ns, name, Role.AGENT, Kind.PROCESS, None, "unknown", "", guest_of=person
        )
        await self.store.identities.add(ns, ident)
        return await self.guest_code(ns, name)

    async def guest_code(self, ns: str, name: str) -> str:
        """A fresh join code for a guest agent (only its person asks; see invitations)."""
        code = new_secret(JOIN_PREFIX)
        await self.store.credentials.add(ns, self._join_cred(ns, name, code))
        return code

    # --- presence / directory ---------------------------------------------------------

    async def set_state(self, p: Principal, req: wire.StateRequest) -> wire.StateResponse:
        ident = await self.ctx.identity(p)
        state, held_by = State(req.state), []
        asked_done = state is State.DONE
        if asked_done:
            state, held_by = await self.lifetime.done_state(ident)
        updated = replace(
            ident,
            state=state,
            done_requested=ident.done_requested or asked_done,
            session_ref=req.session_ref if req.session_ref is not None else ident.session_ref,
            resume_template=(
                req.resume_template if req.resume_template is not None else ident.resume_template
            ),
            last_seen=now(),
        )
        await self.store.identities.replace(p.ns, updated)
        await self.ctx.emit(p.ns, "presence", {"name": p.name, "state": state.value})
        await self.lifetime.after_state(updated)
        current = await self.store.identities.get(p.ns, p.name) or updated
        visible = await self.access.visible_names(p)
        return wire.StateResponse(
            **identity_out(current, visible).model_dump(),
            held_by=[n for n in held_by if n in visible],
        )

    async def set_launch(self, p: Principal, req: wire.LaunchRequest) -> wire.LaunchOut:
        """Record how to reinstate the caller's session. Fields left out keep their value."""
        ident = await self.ctx.identity(p)
        changes = {k: v for k, v in req.model_dump().items() if v is not None}
        updated = replace(ident, **changes, last_seen=now())
        await self.store.identities.replace(p.ns, updated)
        await self.ctx.emit(p.ns, "launch", {"name": p.name})
        return launch_out(updated)

    async def launch(self, p: Principal) -> wire.LaunchOut:
        return launch_out(await self.ctx.identity(p))

    async def me(self, p: Principal) -> wire.MeResponse:
        ident = await self.ctx.identity(p)
        identities = {i.name: i for i in await self.store.identities.list(p.ns)}
        contacts = await self.store.contacts.list(p.ns, p.name)
        visible = await self.access.visible_names(p)
        rooms = await self._rooms_of(p)
        children = sorted(n for n, i in identities.items() if i.parent == p.name and not i.revoked)
        return wire.MeResponse(
            ns=p.ns,
            name=ident.name,
            role=ident.role.value,
            kind=ident.kind.value,
            parent=ident.parent,
            depth=ident.depth,
            state=ident.state.value,
            tags=sorted(ident.tags),
            provider=ident.provider,
            machine=ident.machine,
            guest_of=ident.guest_of,
            contacts=[
                identity_out(identities[c], visible) for c in sorted(contacts) if c in identities
            ],
            rooms=rooms,
            children=children,
        )

    async def _rooms_of(self, p: Principal) -> list[wire.RoomOut]:
        rooms: list[wire.RoomOut] = []
        for membership in await self.store.memberships.list_for_member(p.ns, p.name):
            channel = await self.store.channels.get(p.ns, membership.channel_id)
            if channel is None or channel.kind is not ChannelKind.ROOM:
                continue
            rooms.append(await self.room_out(channel))
        return sorted(rooms, key=lambda r: r.name)

    async def room_out(self, channel: Channel) -> wire.RoomOut:
        members = await self.store.memberships.list_for_channel(channel.ns, channel.id)
        return wire.RoomOut(
            name=channel.name,
            members=sorted(m.name for m in members),
            history=channel.history.value,
            shared_with=await shared_with(self.store, channel.ns, channel.id),
        )

    async def directory(
        self, p: Principal, tag: str | None, provider: str | None, state: str | None
    ) -> wire.DirectoryResponse:
        await self.ctx.identity(p)
        visible = await self.access.visible_names(p)
        found = []
        for ident in await self.store.identities.list(p.ns):
            if ident.name not in visible:
                continue
            if tag and tag not in ident.tags:
                continue
            if provider and ident.provider != provider:
                continue
            if state and ident.state.value != state:
                continue
            found.append(identity_out(ident, visible))
        return wire.DirectoryResponse(identities=sorted(found, key=lambda i: i.name))

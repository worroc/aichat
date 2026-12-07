"""Visibility rules: who can see and use which channel, message and name.

Anything the caller may not see raises ``not_found`` - the same error as
for things that do not exist - so names and ids cannot be probed.

Two callers:

* ``Access``: an agent or human with a token (``Principal``), inside its namespace.
* ``OpsAccess``: an operator person with an ``X-Operator-Key``. It is the one
  choke point of the operator API: every route that takes a namespace asks
  ``OpsAccess.view`` first. The main key sees no namespace. A person sees the
  namespaces it owns (OWNER) and, as a GUEST, only the shared rooms of
  namespaces where it has a live guest agent.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from ..domain import (
    Channel,
    ChannelKind,
    History,
    Identity,
    Membership,
    Message,
    Namespace,
    Role,
    forbidden,
    not_found,
    unauthorized,
)
from ..security import Operator, Principal
from ..store.base import Store
from .context import Ctx, now
from .namespaces import resolve

DM_PREFIX = "dm:"


def direct_id(a: str, b: str) -> str:
    return DM_PREFIX + "|".join(sorted((a, b)))


def label(channel: Channel, viewer: str | None) -> str:
    if channel.kind is ChannelKind.ROOM:
        return f"#{channel.name}"
    if viewer is None:
        return channel.name
    peers = [n for n in channel.name.split("|") if n != viewer]
    return f"@{peers[0] if peers else viewer}"


def seq_floor(channel: Channel, membership: Membership) -> int:
    """Messages with seq <= floor are hidden from this member."""
    return membership.joined_seq if channel.history is History.SINCE_JOIN else 0


class Access:
    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.store = ctx.store

    # --- rooms -------------------------------------------------------------

    async def room(
        self, p: Principal, name: str, *, join_human: bool = False
    ) -> tuple[Channel, Membership]:
        channel = await self.store.channels.get_room(p.ns, name)
        if channel is None:
            raise not_found("room")
        membership = await self.readable(p, channel)
        if membership is None:
            raise not_found("room")
        if join_human and p.reads_all_rooms:
            await self.store.memberships.add(p.ns, membership)
        return channel, membership

    async def readable(self, p: Principal, channel: Channel) -> Membership | None:
        membership = await self.store.memberships.get(p.ns, channel.id, p.name)
        if membership is None and p.reads_all_rooms and channel.kind is ChannelKind.ROOM:
            return Membership(ns=p.ns, channel_id=channel.id, name=p.name, joined_seq=0)
        return membership

    # --- direct messages -----------------------------------------------------

    async def peer(self, p: Principal, name: str) -> Identity:
        ident = await self.store.identities.get(p.ns, name)
        if ident is None or name == p.name:
            raise not_found("agent")
        return ident

    async def can_dm(self, p: Principal, peer: Identity, channel_exists: bool) -> bool:
        if p.sees_everyone:
            return True
        if await self.store.contacts.are_contacts(p.ns, p.name, peer.name):
            return True
        return channel_exists and peer.role in {Role.ADMIN, Role.HUMAN}

    async def direct_for_post(self, p: Principal, name: str) -> tuple[Channel, Identity]:
        peer = await self.peer(p, name)
        channel = await self.store.channels.get(p.ns, direct_id(p.name, name))
        if peer.revoked or not await self.can_dm(p, peer, channel is not None):
            raise not_found("agent")
        if channel is None:
            channel = await self._open_direct(p.ns, p.name, name)
        return channel, peer

    async def direct_for_read(self, p: Principal, name: str) -> tuple[Channel, Membership]:
        channel = await self.store.channels.get(p.ns, direct_id(p.name, name))
        membership = None if channel is None else await self.readable(p, channel)
        if channel is None or membership is None:
            raise not_found("agent")
        return channel, membership

    async def _open_direct(self, ns: str, a: str, b: str) -> Channel:
        channel = Channel(
            ns=ns,
            id=direct_id(a, b),
            kind=ChannelKind.DIRECT,
            name="|".join(sorted((a, b))),
            history=History.FULL,
            created_at=now(),
        )
        await self.store.channels.add(ns, channel)
        for who in (a, b):
            await self.store.memberships.add(
                ns, Membership(ns=ns, channel_id=channel.id, name=who, joined_seq=0)
            )
        return channel

    # --- channels by reference --------------------------------------------------

    async def channel_for_read(
        self, p: Principal, room: str | None, dm: str | None
    ) -> tuple[Channel, Membership]:
        if room is not None:
            return await self.room(p, room)
        if dm is not None:
            return await self.direct_for_read(p, dm)
        raise not_found("channel")

    # --- messages -------------------------------------------------------------

    async def message(self, p: Principal, message_id: str) -> tuple[Message, Channel, Membership]:
        message = await self.store.messages.get(p.ns, message_id)
        channel = None if message is None else await self.store.channels.get(p.ns, message.channel_id)
        membership = None if channel is None else await self.readable(p, channel)
        if message is None or channel is None or membership is None:
            raise not_found("message")
        if message.seq <= seq_floor(channel, membership):
            raise not_found("message")
        return message, channel, membership

    # --- directory ------------------------------------------------------------

    async def visible_names(self, p: Principal) -> set[str]:
        identities = await self.store.identities.list(p.ns)
        if p.sees_everyone:
            return {i.name for i in identities} - {p.name}
        names = await self.store.contacts.list(p.ns, p.name)
        names |= await self._room_peers(p)
        me = next((i for i in identities if i.name == p.name), None)
        names |= {i.name for i in identities if i.parent == p.name}
        if me is not None and me.parent:
            names.add(me.parent)
        names.discard(p.name)
        return names

    async def _room_peers(self, p: Principal) -> set[str]:
        peers: set[str] = set()
        for membership in await self.store.memberships.list_for_member(p.ns, p.name):
            channel = await self.store.channels.get(p.ns, membership.channel_id)
            if channel is None or channel.kind is not ChannelKind.ROOM:
                continue
            members = await self.store.memberships.list_for_channel(p.ns, channel.id)
            peers |= {m.name for m in members}
        return peers


# --- guests ------------------------------------------------------------------------


async def require_person(store: Store, person: str) -> None:
    """Call inside ``store.tx()`` before writing anything a person owns: a person being
    removed (its row is gone first) may not create namespaces or guests any more."""
    if await store.people.get(person) is None:
        raise unauthorized("operator key required")


async def live_guests(store: Store, ns: str, person: str | None = None) -> list[Identity]:
    """Guest identities that are not revoked; only ``person``'s when given."""
    return [
        i for i in await store.identities.list(ns)
        if i.guest and not i.revoked and (person is None or i.guest_of == person)
    ]


async def shared_with(store: Store, ns: str, channel_id: str) -> list[str]:
    """The persons with a live guest member in this channel (sorted; [] if none)."""
    persons: set[str] = set()
    for membership in await store.memberships.list_for_channel(ns, channel_id):
        ident = await store.identities.get(ns, membership.name)
        if ident is not None and ident.guest and not ident.revoked:
            persons.add(ident.guest_of or "")
    return sorted(persons)


@dataclass(frozen=True, slots=True)
class Floor:
    """What a guest may not see of one shared room: messages with seq <= ``seq``
    (0: full history) and events with seq <= ``event`` (always: from its join on)."""

    seq: int
    event: int

    def lower(self, other: "Floor") -> "Floor":
        return Floor(seq=min(self.seq, other.seq), event=min(self.event, other.event))


async def guest_rooms(store: Store, ns: str, person: str) -> dict[str, Floor]:
    """The rooms of ``person``'s live guest agents (the person's shared rooms), each with
    the lowest floor of those agents there."""
    floors: dict[str, Floor] = {}
    for agent in await live_guests(store, ns, person):
        if agent.role is not Role.AGENT:
            continue
        for membership in await store.memberships.list_for_member(ns, agent.name):
            channel = await store.channels.get(ns, membership.channel_id)
            if channel is None or channel.kind is not ChannelKind.ROOM:
                continue
            floor = Floor(seq=seq_floor(channel, membership), event=membership.joined_event)
            found = floors.get(channel.id)
            floors[channel.id] = floor if found is None else found.lower(floor)
    return floors


# --- operators ---------------------------------------------------------------------


class View(StrEnum):
    OWNER = "owner"
    GUEST = "guest"


@dataclass(frozen=True, slots=True)
class NsView:
    """What one operator person may see of one namespace."""

    namespace: Namespace
    view: View
    person: str
    rooms: frozenset[str] = frozenset()  # GUEST: ids of the shared rooms
    # GUEST: per shared room, what is hidden (older messages and events)
    floors: dict[str, Floor] = field(default_factory=dict, compare=False)

    @property
    def id(self) -> str:
        return self.namespace.id

    @property
    def owner(self) -> bool:
        return self.view is View.OWNER

    def sees(self, channel: Channel) -> bool:
        """The owner sees every channel; a guest only its shared rooms (never a DM)."""
        return self.owner or (channel.kind is ChannelKind.ROOM and channel.id in self.rooms)

    def floor(self, channel_id: str) -> int:
        """Messages with seq <= this are hidden from the caller (0 for the owner)."""
        found = None if self.owner else self.floors.get(channel_id)
        return 0 if found is None else found.seq

    def event_floor(self, channel_id: str) -> int:
        """Room events with seq <= this are hidden from the caller (0 for the owner)."""
        found = None if self.owner else self.floors.get(channel_id)
        return 0 if found is None else found.event

    def sees_message(self, channel: Channel, message: Message) -> bool:
        return self.sees(channel) and message.seq > self.floor(channel.id)

    def require_owner(self) -> None:
        """For owner-only actions on a namespace the caller may see."""
        if not self.owner:
            raise forbidden("only the owner of the namespace may do this")


class OpsAccess:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def view(self, op: Operator, ref: str) -> NsView:
        """The caller's view of a namespace (id or handle); ``not_found`` if it has none."""
        if op.person is None:
            raise not_found("namespace")
        namespace = await resolve(self.store, ref)
        found = await self.view_of(op.person, namespace)
        if found is None:
            raise not_found("namespace")
        return found

    async def owner_view(self, op: Operator, ref: str) -> NsView:
        """For owner-only reads: a guest gets ``not_found`` like a stranger."""
        found = await self.view(op, ref)
        if not found.owner:
            raise not_found("namespace")
        return found

    async def view_of(self, person: str, namespace: Namespace) -> NsView | None:
        if not namespace.owner:
            return None  # legacy: nobody sees it until `namespace set-owner`
        if namespace.owner == person:
            return NsView(namespace=namespace, view=View.OWNER, person=person)
        agents = [i for i in await live_guests(self.store, namespace.id, person) if i.role is Role.AGENT]
        if not agents:
            return None
        floors = await guest_rooms(self.store, namespace.id, person)
        return NsView(
            namespace=namespace, view=View.GUEST, person=person, rooms=frozenset(floors), floors=floors
        )

    async def owned(self, op: Operator) -> list[Namespace]:
        if op.person is None:
            return []
        return [n for n in await self.store.namespaces.list() if n.owner == op.person]

    async def shared(self, op: Operator) -> list[NsView]:
        """GUEST views of the namespaces other persons shared with the caller."""
        if op.person is None:
            return []
        views: list[NsView] = []
        for namespace in await self.store.namespaces.list():
            if namespace.owner == op.person:
                continue
            found = await self.view_of(op.person, namespace)
            if found is not None:
                views.append(found)
        return views

    async def all_views(self, op: Operator) -> list[NsView]:
        """Every namespace the caller sees: owned first, then shared."""
        owned = [NsView(namespace=n, view=View.OWNER, person=op.name) for n in await self.owned(op)]
        return owned + await self.shared(op)

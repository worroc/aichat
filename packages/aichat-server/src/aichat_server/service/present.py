"""Convert domain objects into wire models. Agent-facing models never expose the namespace id."""

from dataclasses import asdict, dataclass
from datetime import datetime

from aichat_protocol import models as wire

from ..domain import (
    Blob,
    Channel,
    ChannelKind,
    Identity,
    Invitation,
    Message,
    MessageMetadata,
    MsgKind,
    Namespace,
    Ref,
)
from ..store.base import Store
from .access import label, shared_with
from .context import now


@dataclass(frozen=True, slots=True)
class NamespaceCounts:
    identities: int
    agents: int  # not revoked, humans not counted
    active_agents: int
    rooms: int
    messages: int


def namespace_out(ns: Namespace, counts: NamespaceCounts, persons: list[str]) -> wire.NamespaceOut:
    """The owner's view. Operator API only: title, tags and description never go to agents."""
    return wire.NamespaceOut(
        id=ns.id, handle=ns.handle, title=ns.title, tags=list(ns.tags), description=ns.description,
        created_at=ns.created_at, owner=ns.owner, shared_with=persons, **asdict(counts),
    )


def guest_namespace_out(ns: Namespace, rooms: list[str]) -> wire.NamespaceOut:
    """A guest's view: who owns it, what it is, and the guest's shared rooms. No counts, no tags."""
    return wire.NamespaceOut(
        id=ns.id, handle=ns.handle, title=ns.title, tags=[], description=ns.description,
        created_at=ns.created_at, owner=ns.owner, shared=True, shared_rooms=sorted(rooms),
        identities=0, agents=0, active_agents=0, rooms=0, messages=0,
    )


def invitation_out(inv: Invitation) -> wire.InvitationOut:
    return wire.InvitationOut(
        id=inv.id, room=inv.room, person=inv.person, agent_name=inv.agent_name,
        message=inv.message, inviter=inv.inviter, created_at=inv.created_at,
        expires_at=inv.expires_at, state=inv.state.value,
    )


def my_invitation_out(inv: Invitation, ns: Namespace) -> wire.MyInvitationOut:
    return wire.MyInvitationOut(
        id=inv.id, ns_id=ns.id, handle=ns.handle, title=ns.title, owner=ns.owner, room=inv.room,
        agent_name=inv.agent_name, message=inv.message, inviter=inv.inviter,
        created_at=inv.created_at, expires_at=inv.expires_at, state=inv.state.value,
    )


def ref_out(ref: Ref) -> wire.Ref:
    return wire.Ref.model_validate(asdict(ref))


def ref_in(ref: wire.Ref) -> Ref:
    """The client's ref as sent. The messaging service sets ``machine`` and the blob fields."""
    return Ref(
        type=ref.type, repo=ref.repo, branch=ref.branch, commit=ref.commit, path=ref.path, url=ref.url,
        id=ref.id, name=ref.name,
    )


def metadata_in(meta: wire.MessageMetadata | None) -> MessageMetadata | None:
    """The client's metadata; None when it sets nothing. Repeated tags are kept once."""
    if meta is None:
        return None
    out = MessageMetadata(
        bg_color=meta.bg_color, fg_color=meta.fg_color,
        tags=tuple(dict.fromkeys(meta.tags)), pinned=meta.pinned,
    )
    return None if out == MessageMetadata() else out


def metadata_out(meta: MessageMetadata | None) -> wire.MessageMetadata | None:
    return None if meta is None else wire.MessageMetadata.model_validate(asdict(meta))


def blob_out(blob: Blob) -> wire.BlobOut:
    return wire.BlobOut(
        id=blob.id, name=blob.name, size=blob.size, sha256=blob.sha256,
        ttl_minutes=blob.ttl_minutes, expires_at=blob.expiry,
    )


def blob_ref_out(ref: Ref, blob: Blob | None, at: datetime) -> wire.Ref:
    """A blob ref with the file's state now. A ref whose blob is missing shows as deleted."""
    out = ref_out(ref)
    if blob is None:
        return out.model_copy(update={"deleted": "user"})
    gone = blob.gone(at)
    return out.model_copy(
        update={
            "ttl_minutes": blob.ttl_minutes,
            "expires_at": blob.expiry,
            "deleted": None if gone is None else gone.value,
        }
    )


def channel_title(channel: Channel) -> str:
    """``#room``, or ``a <-> b`` for a DM: the operator sees both sides."""
    if channel.kind is ChannelKind.ROOM:
        return f"#{channel.name}"
    return " <-> ".join(channel.name.split("|"))


def agent_attachment_out(
    blob: Blob, channel: Channel, viewer: str, copies: int, can_delete: bool, at: datetime
) -> wire.AttachmentOut:
    """For an agent: no namespace id or handle; the chat as the agent names it (#room, @peer)."""
    return attachment_out(blob, None, channel, copies, can_delete, at).model_copy(
        update={"channel": label(channel, viewer)}
    )


def attachment_out(
    blob: Blob, namespace: Namespace | None, channel: Channel, copies: int, can_delete: bool,
    at: datetime,
) -> wire.AttachmentOut:
    gone = blob.gone(at)
    return wire.AttachmentOut(
        id=blob.id, name=blob.name, size=blob.size, sha256=blob.sha256, uploader=blob.uploader,
        created_at=blob.created_at, ttl_minutes=blob.ttl_minutes, expires_at=blob.expiry,
        deleted=None if gone is None else gone.value,
        deleted_at=blob.deleted_at or (blob.expiry if gone is not None else None),
        deleted_by=blob.deleted_by, ns_id=namespace.id if namespace else "",
        handle=namespace.handle if namespace else "",
        channel=channel_title(channel),
        channel_kind="room" if channel.kind is ChannelKind.ROOM else "dm",
        message_id=blob.message_id or "", copies=copies,
        can_delete=can_delete and gone is None,
    )


def shown_machine(ident: Identity) -> str | None:
    """A guest's machine belongs to its person: nobody in the namespace sees it
    (like its cwd and command)."""
    return None if ident.guest else ident.machine


def identity_out(ident: Identity, visible: set[str] | None = None) -> wire.IdentityOut:
    """``visible``: the viewer's visible names; hidden experts are left out (None: all)."""
    depends_on = ident.depends_on if visible is None else ident.depends_on & visible
    return wire.IdentityOut(
        name=ident.name,
        role=ident.role.value,
        kind=ident.kind.value,
        parent=ident.parent,
        state=ident.state.value,
        tags=sorted(ident.tags),
        provider=ident.provider,
        description=ident.description,
        last_seen=ident.last_seen,
        depends_on=sorted(depends_on),
        machine=shown_machine(ident),
        guest_of=ident.guest_of,
    )


def launch_out(ident: Identity) -> wire.LaunchOut:
    return wire.LaunchOut(
        name=ident.name, machine=ident.machine, session_ref=ident.session_ref,
        resume_template=ident.resume_template, cwd=ident.cwd, command=ident.command,
    )


def ops_identity_out(
    ident: Identity, *, launch: bool = True, visible: set[str] | None = None
) -> wire.OpsIdentityOut:
    """``launch=False``: no session, resume template, cwd or command.

    ``visible`` (a guest's view): the names it may see; other experts and a parent
    outside it are left out (None: all)."""
    base = identity_out(ident, visible).model_dump()
    if visible is not None and ident.parent not in visible:
        base["parent"] = None
    return wire.OpsIdentityOut(
        **base,
        depth=ident.depth,
        created_at=ident.created_at,
        session_ref=ident.session_ref if launch else None,
        resume_template=ident.resume_template if launch else None,
        cwd=ident.cwd if launch else None,
        command=ident.command if launch else None,
    )


def member_out(ident: Identity) -> wire.RoomMemberOut:
    return wire.RoomMemberOut(
        name=ident.name, role=ident.role.value, kind=ident.kind.value,
        state=ident.state.value, tags=sorted(ident.tags), guest_of=ident.guest_of,
    )


def room_info_out(
    channel: Channel, members: list[Identity], last_message_at: datetime | None
) -> wire.RoomInfoOut:
    persons = {m.guest_of for m in members if m.guest_of and not m.revoked}
    return wire.RoomInfoOut(
        name=channel.name,
        history=channel.history.value,
        created_at=channel.created_at,
        last_message_at=last_message_at,
        members=[member_out(m) for m in sorted(members, key=lambda m: m.name)],
        shared_with=sorted(persons),
    )


def agent_out(
    ident: Identity, visible: set[str], rooms: list[str], with_launch: bool
) -> wire.AgentOut:
    return wire.AgentOut(
        **identity_out(ident, visible).model_dump(),
        depth=ident.depth,
        created_at=ident.created_at,
        rooms=sorted(rooms),
        launch=launch_out(ident) if with_launch else None,
    )


class Presenter:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def shared(self, channel: Channel) -> bool:
        if channel.kind is not ChannelKind.ROOM:
            return False
        return bool(await shared_with(self.store, channel.ns, channel.id))

    async def message(
        self, msg: Message, channel: Channel, viewer: str | None, shared: bool | None = None
    ) -> wire.MessageOut:
        """``shared``: whether the channel is shared, when the caller knows it already."""
        if shared is None:
            shared = await self.shared(channel)
        answers = None
        if msg.kind is MsgKind.QUESTION:
            answers = len(await self.store.messages.answers_to(msg.ns, msg.id))
        is_question = msg.kind is MsgKind.QUESTION
        return wire.MessageOut(
            id=msg.id,
            channel=label(channel, viewer),
            seq=msg.seq,
            time=msg.time,
            sender=msg.sender,
            sender_role=msg.sender_role.value,
            kind=msg.kind.value,
            text=msg.text,
            reply_to=msg.reply_to,
            thread_id=msg.thread_id,
            to=sorted(msg.to),
            max_agents_answers=msg.max_agents_answers,
            answers_count=answers,
            closed=(msg.closed_reason is not None) if is_question else None,
            closed_reason=msg.closed_reason.value if msg.closed_reason else None,
            expires_at=msg.expires_at,
            refs=await self._refs(msg),
            amended_at=msg.amended_at,
            sender_machine=msg.sender_machine,
            metadata=metadata_out(msg.metadata),
            shared=shared,
        )

    async def _refs(self, msg: Message) -> list[wire.Ref]:
        at = now()
        out: list[wire.Ref] = []
        for ref in msg.refs:
            if ref.is_blob and ref.id:
                out.append(blob_ref_out(ref, await self.store.blobs.get(msg.ns, ref.id), at))
            else:
                out.append(ref_out(ref))
        return out

    async def messages(self, items: list[Message], viewer: str | None) -> list[wire.MessageOut]:
        out: list[wire.MessageOut] = []
        channels: dict[str, tuple[Channel, bool]] = {}
        for msg in items:
            if msg.channel_id not in channels:
                channel = await self.store.channels.get(msg.ns, msg.channel_id)
                if channel is None:
                    continue
                channels[msg.channel_id] = (channel, await self.shared(channel))
            channel, shared = channels[msg.channel_id]
            out.append(await self.message(msg, channel, viewer, shared))
        return out

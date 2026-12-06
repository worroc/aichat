"""Convert domain objects into wire models. Agent-facing models never expose the namespace id."""

from dataclasses import asdict, dataclass
from datetime import datetime

from aichat_protocol import models as wire

from ..domain import Blob, Channel, Identity, Message, MessageMetadata, MsgKind, Namespace, Ref
from ..store.base import Store
from .access import label


@dataclass(frozen=True, slots=True)
class NamespaceCounts:
    identities: int
    agents: int  # not revoked, humans not counted
    active_agents: int
    rooms: int
    messages: int


def namespace_out(ns: Namespace, counts: NamespaceCounts) -> wire.NamespaceOut:
    """Operator API only: title, tags and description are never sent to agents."""
    return wire.NamespaceOut(
        id=ns.id, handle=ns.handle, title=ns.title, tags=list(ns.tags), description=ns.description,
        created_at=ns.created_at, **asdict(counts),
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
    return wire.BlobOut(id=blob.id, name=blob.name, size=blob.size, sha256=blob.sha256)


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
        machine=ident.machine,
    )


def launch_out(ident: Identity) -> wire.LaunchOut:
    return wire.LaunchOut(
        name=ident.name, machine=ident.machine, session_ref=ident.session_ref,
        resume_template=ident.resume_template, cwd=ident.cwd, command=ident.command,
    )


def ops_identity_out(ident: Identity) -> wire.OpsIdentityOut:
    base = identity_out(ident).model_dump()
    return wire.OpsIdentityOut(
        **base,
        depth=ident.depth,
        created_at=ident.created_at,
        session_ref=ident.session_ref,
        resume_template=ident.resume_template,
        cwd=ident.cwd,
        command=ident.command,
    )


def member_out(ident: Identity) -> wire.RoomMemberOut:
    return wire.RoomMemberOut(
        name=ident.name, role=ident.role.value, kind=ident.kind.value,
        state=ident.state.value, tags=sorted(ident.tags),
    )


def room_info_out(
    channel: Channel, members: list[Identity], last_message_at: datetime | None
) -> wire.RoomInfoOut:
    return wire.RoomInfoOut(
        name=channel.name,
        history=channel.history.value,
        created_at=channel.created_at,
        last_message_at=last_message_at,
        members=[member_out(m) for m in sorted(members, key=lambda m: m.name)],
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

    async def message(self, msg: Message, channel: Channel, viewer: str | None) -> wire.MessageOut:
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
            refs=[ref_out(r) for r in msg.refs],
            amended_at=msg.amended_at,
            sender_machine=msg.sender_machine,
            metadata=metadata_out(msg.metadata),
        )

    async def messages(self, items: list[Message], viewer: str | None) -> list[wire.MessageOut]:
        out: list[wire.MessageOut] = []
        channels: dict[str, Channel] = {}
        for msg in items:
            channel = channels.get(msg.channel_id) or await self.store.channels.get(
                msg.ns, msg.channel_id
            )
            if channel is None:
                continue
            channels[msg.channel_id] = channel
            out.append(await self.message(msg, channel, viewer))
        return out

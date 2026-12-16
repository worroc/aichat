"""Files stored on the hub (``aichat send --attach``).

A blob is uploaded first, then one message points to it with a ``blob`` ref.
A reader downloads it through that message, so a blob has the same
visibility as its message. Each upload is its own blob (the sha256 is kept,
to find copies), and a blob belongs to one message: only its uploader may
attach it, once.

A blob may have a TTL (minutes, at most two years); without one it is kept
for ``BLOB_MAX_AGE`` (two years). It is gone the moment it expires, for the
API and the UI, even before the sweeper drops its data. A person may also
delete a blob: the namespace owner any blob there, a guest the blobs its own
agents sent. A gone blob keeps its metadata, so its message still shows the
file as deleted. Blobs have their own quota (``ns_max_blob_bytes``), so full
storage for files never blocks text.
"""

import hashlib
import uuid
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import PurePosixPath

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode

from ..domain import (
    BLOB_MAX_AGE,
    Blob,
    BlobGone,
    Channel,
    ChannelKind,
    DomainError,
    Message,
    Ref,
    forbidden,
    invalid,
    not_found,
)
from ..security import Operator, Principal
from .access import Access, NsView, OpsAccess
from .context import Ctx, now
from .present import agent_attachment_out, attachment_out, blob_out, blob_ref_out

NAME_MAX = 200
TTL_MAX = int(BLOB_MAX_AGE.total_seconds() // 60)  # minutes: no file is kept longer


def clean_name(raw: str) -> str:
    """Only the last path part: a name never points outside the reader's folder."""
    name = PurePosixPath(raw.replace("\\", "/")).name.strip()[:NAME_MAX]
    return name if name not in {"", ".", ".."} else "file"


def upload_meta(name: str, data: bytes, ttl: int | None = None) -> wire.BlobOut:
    """What an upload creates, without the id and times: the body an Idempotency-Key is
    checked against."""
    return wire.BlobOut(
        id="", name=clean_name(name), size=len(data), sha256=hashlib.sha256(data).hexdigest(),
        ttl_minutes=ttl,
    )


def file_deleted(reason: BlobGone) -> DomainError:
    why = "its TTL expired" if reason is BlobGone.TTL else "it was deleted"
    return DomainError(ErrorCode.FILE_DELETED, f"the file is gone: {why}")


class BlobService:
    def __init__(self, ctx: Ctx, access: Access, ops_access: OpsAccess) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.access = access
        self.ops_access = ops_access

    def check_size(self, size: int) -> None:
        limit = self.ctx.settings.max_attach_bytes
        if size > limit:
            raise DomainError(
                ErrorCode.PAYLOAD_TOO_LARGE, f"file is {size} bytes; the hub accepts {limit}"
            )

    async def upload(
        self, p: Principal, name: str, data: bytes, ttl: int | None = None
    ) -> wire.BlobOut:
        """``ttl``: minutes until the file is deleted; None keeps it."""
        await self.ctx.identity(p)
        self.check_size(len(data))
        if ttl is not None and not 1 <= ttl <= TTL_MAX:
            raise invalid(f"ttl is in minutes, from 1 to {TTL_MAX}")
        await self._check_quota(p.ns, len(data))
        meta = upload_meta(name, data, ttl)
        created = now()
        blob = Blob(
            ns=p.ns, id=str(uuid.uuid4()), name=meta.name, size=meta.size, sha256=meta.sha256,
            uploader=p.name, created_at=created, data=data,
            expires_at=None if ttl is None else created + timedelta(minutes=ttl),
        )
        stored = await self.store.blobs.add(p.ns, blob)
        await self.ctx.audit(p.ns, p.name, "blob.upload", stored.name, detail=stored.id)
        return blob_out(stored)

    async def _check_quota(self, ns: str, size: int) -> None:
        if await self.store.blobs.usage(ns) + size > self.ctx.settings.ns_max_blob_bytes:
            raise DomainError(ErrorCode.QUOTA_EXCEEDED, "namespace file storage quota exceeded")

    async def resolve(self, sender: str, ns: str, ref: Ref, message_id: str | None = None) -> Ref:
        """A blob ref from a client: the sender's own upload, live, and not yet attached to
        another message (``message_id``: the message being amended). Name, size and sha256
        come from the hub."""
        if not ref.id:
            raise invalid("a blob ref needs an id (upload the file first)")
        blob = await self.store.blobs.get(ns, ref.id)
        if blob is None or blob.uploader != sender:
            raise not_found("blob")
        gone = blob.gone(now())
        if gone is not None:
            raise file_deleted(gone)
        if blob.message_id not in {None, message_id}:
            raise invalid("this file is attached to another message: upload it again")
        name = clean_name(ref.name) if ref.name else blob.name
        return Ref(type="blob", id=blob.id, name=name, size=blob.size, sha256=blob.sha256)

    async def attach(self, message: Message) -> None:
        """Bind the message's blobs to it. ``resolve`` checked them; a blob another message
        took in the meantime stays with that message."""
        for ref in message.refs:
            if ref.is_blob and ref.id:
                await self.store.blobs.attach(message.ns, ref.id, message.id, message.channel_id)

    async def download(self, p: Principal, message_id: str, blob_id: str) -> Blob:
        await self.ctx.identity(p)
        message, _, _ = await self.access.message(p, message_id)
        return await self._attached(message, blob_id)

    async def operator_download(
        self, op: Operator, ns_ref: str, message_id: str, blob_id: str
    ) -> Blob:
        """For the operator UI: the owner, any message; a guest, messages of its shared rooms."""
        view = await self.ops_access.view(op, ns_ref)
        message = await self.store.messages.get(view.id, message_id)
        channel = None if message is None else await self.store.channels.get(view.id, message.channel_id)
        if message is None or channel is None or not view.sees_message(channel, message):
            raise not_found("message")
        return await self._attached(message, blob_id)

    async def _attached(self, message: Message, blob_id: str) -> Blob:
        """The blob, only when this message points to it and it is not gone."""
        if blob_id not in {r.id for r in message.refs if r.is_blob}:
            raise not_found("blob")
        blob = await self.store.blobs.read(message.ns, blob_id)
        if blob is None or blob.message_id not in {None, message.id}:
            raise not_found("blob")  # another message won the race for this upload
        gone = blob.gone(now())
        if gone is not None:
            raise file_deleted(gone)
        return blob

    # --- the operator's Attachments page ---------------------------------------------------

    async def attachments(self, op: Operator, query: str = "") -> list[wire.AttachmentOut]:
        """Files attached to messages the caller sees, in every namespace it sees, newest
        first. ``query``: see ``matches``."""
        rows: list[tuple[NsView, Blob, Channel]] = []
        for view in await self.ops_access.all_views(op):
            rows += await self._visible(view)
        at = now()
        copies = Counter(b.sha256 for _, b, _ in rows if b.gone(at) is None)
        out = [
            attachment_out(
                b, view.namespace, c, copies[b.sha256], await self._may_delete(view, b), at
            )
            for view, b, c in rows
            if matches(b, query)
        ]
        return sorted(out, key=lambda a: a.created_at, reverse=True)

    async def agent_attachments(self, p: Principal, query: str = "") -> list[wire.AttachmentOut]:
        """Files attached to messages the agent may read (its rooms, above its history floor,
        and its DMs), newest first. It may delete the ones it sent."""
        await self.ctx.identity(p)
        rows: list[tuple[Blob, Channel]] = []
        for blob in await self.store.blobs.list(p.ns):
            if blob.message_id is None:
                continue
            try:
                _, channel, _ = await self.access.message(p, blob.message_id)
            except DomainError:
                continue  # a message the agent may not read: its file stays hidden
            rows.append((blob, channel))
        at = now()
        copies = Counter(b.sha256 for b, _ in rows if b.gone(at) is None)
        out = [
            agent_attachment_out(b, c, p.name, copies[b.sha256], b.uploader == p.name, at)
            for b, c in rows
            if matches(b, query)
        ]
        return sorted(out, key=lambda a: a.created_at, reverse=True)

    async def _visible(self, view: NsView) -> list[tuple[NsView, Blob, Channel]]:
        found: list[tuple[NsView, Blob, Channel]] = []
        channels: dict[str, Channel | None] = {}
        for blob in await self.store.blobs.list(view.id):
            if blob.message_id is None or blob.channel_id is None:
                continue  # uploaded, never sent: nobody else sees it
            if blob.channel_id not in channels:
                channels[blob.channel_id] = await self.store.channels.get(view.id, blob.channel_id)
            channel = channels[blob.channel_id]
            if channel is None or not view.sees(channel):
                continue
            if not view.owner:
                message = await self.store.messages.get(view.id, blob.message_id)
                if message is None or not view.sees_message(channel, message):
                    continue
            found.append((view, blob, channel))
        return found

    async def _may_delete(self, view: NsView, blob: Blob) -> bool:
        """The owner may delete any file of its namespace; a guest the files its agents sent."""
        if view.owner:
            return True
        uploader = await self.store.identities.get(view.id, blob.uploader)
        return uploader is not None and uploader.guest_of == view.person

    async def operator_delete(self, op: Operator, ns_ref: str, blob_id: str) -> wire.AttachmentOut:
        view = await self.ops_access.view(op, ns_ref)
        found = {b.id: (b, c) for _, b, c in await self._visible(view)}
        if blob_id not in found:
            raise not_found("blob")
        blob, channel = found[blob_id]
        if not await self._may_delete(view, blob):
            raise forbidden("only the namespace owner or the sender's person may delete this file")
        if blob.gone(now()) is None:  # an expired file stays "TTL: ... deleted"
            await self._delete(op.name, view.id, blob, channel)
        rows = [a for a in await self.attachments(op) if a.id == blob_id and a.ns_id == view.id]
        return rows[0]

    async def _delete(self, actor: str, ns: str, blob: Blob, channel: Channel) -> Blob:
        deleted = await self.store.blobs.delete(ns, blob.id, BlobGone.USER, actor, now()) or blob
        await self.ctx.audit(ns, actor, "blob.delete", deleted.name, detail=deleted.id)
        message = await self.store.messages.get(ns, blob.message_id or "")
        await self.ctx.emit(ns, "blob_deleted", _event(deleted, channel, message))
        return deleted

    async def agent_delete(self, p: Principal, message_id: str, blob_id: str) -> wire.Ref:
        """An agent deletes a file it sent, through the message that holds it."""
        await self.ctx.identity(p)
        message, channel, _ = await self.access.message(p, message_id)
        ref = next((r for r in message.refs if r.is_blob and r.id == blob_id), None)
        blob = None if ref is None else await self.store.blobs.get(p.ns, blob_id)
        if ref is None or blob is None or blob.message_id not in {None, message.id}:
            raise not_found("blob")
        if blob.uploader != p.name:
            raise forbidden("only the agent that sent the file may delete it")
        if blob.gone(now()) is None:
            blob = await self._delete(p.name, p.ns, blob, channel)
        return blob_ref_out(ref, blob, now())

    async def sweep(self) -> int:
        """Drop the data of expired blobs in every namespace. The API already treats them
        as gone; this only frees the space."""
        at = now()
        dropped = 0
        for namespace in await self.store.namespaces.list():
            dropped += await self.store.blobs.purge_expired(namespace.id, at, at - BLOB_MAX_AGE)
        return dropped


def matches(blob: Blob, query: str) -> bool:
    """A part of the name or of the sender (any case), or the start of the sha256; an empty
    query matches all."""
    needle = query.strip().lower()
    if not needle:
        return True
    return needle in blob.name.lower() or needle in blob.uploader.lower() or blob.sha256.startswith(needle)


def _event(blob: Blob, channel: Channel, message: Message | None) -> dict:
    """``room`` and ``seq``: guests of a shared room see the event only when they see the
    message (a DM's event stays with the owner)."""
    data = {
        "id": blob.id,
        "message_id": blob.message_id,
        "seq": message.seq if message else 0,
        "channel_id": channel.id,
        "channel_kind": channel.kind.value,
        "name": blob.name,
    }
    if channel.kind is ChannelKind.ROOM:
        data["room"] = channel.name
    return data

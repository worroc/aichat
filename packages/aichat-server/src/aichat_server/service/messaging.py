"""Posting, questions, answers and waiting for answers."""

import logging
from dataclasses import replace
from datetime import timedelta

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode
from aichat_protocol.names import normalize

from ..domain import (
    Channel,
    ChannelKind,
    Closed,
    DomainError,
    Identity,
    Message,
    MessageMetadata,
    MsgKind,
    NewMessage,
    Ref,
    State,
    forbidden,
    invalid,
)
from ..notify import person_topic, question_topic, reader_topic
from ..security import Principal, find_secrets, hash_secret
from .access import Access, label
from .blobs import BlobService
from .context import Ctx, now
from .present import Presenter, metadata_in, ref_in, shown_machine
from .reading import ReadingService
from .waits import wait_until

log = logging.getLogger("aichat")


class MessagingService:
    def __init__(
        self,
        ctx: Ctx,
        access: Access,
        presenter: Presenter,
        reading: ReadingService,
        blobs: BlobService,
    ) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.access = access
        self.presenter = presenter
        self.reading = reading
        self.blobs = blobs

    # --- posting ------------------------------------------------------------------

    async def post_room(
        self, p: Principal, room: str, req: wire.PostMessageRequest
    ) -> wire.PostResponse:
        sender = await self.ctx.identity(p)
        channel, _ = await self.access.room(p, normalize(room), join_human=True)
        others = await self._live_members(p.ns, channel) - {p.name}
        to = {normalize(n) for n in req.to}
        if to - others:
            raise invalid(f"not room members: {sorted(to - others)}")
        closed = await self._closed(p.ns, others)
        if to & closed:
            raise recipient_done(sorted(to & closed))
        if req.kind == MsgKind.QUESTION.value and closed and not to and not others - closed:
            raise recipient_done(sorted(closed))
        answerers = to or others - closed
        refs = await self._refs(sender, req.refs, others - closed)
        new = await self._build(p, sender, channel, req, frozenset(to), answerers, refs)
        message = await self._store(p, new)
        wake = to or (others if message.kind is MsgKind.QUESTION or req.wake else set())
        return await self._deliver(p, channel, message, others, wake)

    async def post_dm(
        self, p: Principal, peer_name: str, req: wire.PostMessageRequest
    ) -> wire.PostResponse:
        sender = await self.ctx.identity(p)
        channel, peer = await self.access.direct_for_post(p, normalize(peer_name))
        if peer.closed:
            raise recipient_done([peer.name])
        if req.to and {normalize(n) for n in req.to} != {peer.name}:
            raise invalid("in a DM, 'to' can only be the peer")
        refs = await self._refs(sender, req.refs, {peer.name})
        new = await self._build(p, sender, channel, req, frozenset({peer.name}), {peer.name}, refs)
        message = await self._store(p, new)
        return await self._deliver(p, channel, message, {peer.name}, {peer.name})

    async def _live_members(self, ns: str, channel: Channel) -> set[str]:
        names: set[str] = set()
        for membership in await self.store.memberships.list_for_channel(ns, channel.id):
            ident = await self.store.identities.get(ns, membership.name)
            if ident is not None and not ident.revoked:
                names.add(ident.name)
        return names

    async def _closed(self, ns: str, names: set[str]) -> set[str]:
        """Members that are done: a message to them is never read."""
        found: set[str] = set()
        for name in names:
            ident = await self.store.identities.get(ns, name)
            if ident is not None and ident.closed:
                found.add(name)
        return found

    async def _build(
        self,
        p: Principal,
        sender: Identity,
        channel: Channel,
        req: wire.PostMessageRequest,
        to: frozenset[str],
        answerers: set[str],
        refs: tuple[Ref, ...],
    ) -> NewMessage:
        await self._check_text(p, req.text)
        kind = MsgKind(req.kind)
        thread_id = await self._thread_of(p, channel, req.reply_to)
        cap = self._answer_cap(kind, req.max_agents_answers, answerers)
        expires = now() + timedelta(seconds=req.expires_in) if req.expires_in else None
        return NewMessage(
            channel_id=channel.id,
            sender=p.name,
            sender_role=p.role,
            kind=kind,
            text=req.text,
            reply_to=req.reply_to,
            thread_id=thread_id,
            to=to,
            max_agents_answers=cap,
            expires_at=expires if kind is MsgKind.QUESTION else None,
            refs=refs,
            sender_machine=shown_machine(sender),
            metadata=metadata_in(req.metadata),
        )

    # --- refs ------------------------------------------------------------------------

    async def _refs(
        self, sender: Identity, raw: list[wire.Ref], readers: set[str], amending: str | None = None
    ) -> tuple[Ref, ...]:
        """Check and complete the refs of a new message before anything is written.
        ``amending``: the id of the message being changed (its files may stay)."""
        refs = tuple([await self._ref(sender, r, amending) for r in raw])
        if any(r.is_file for r in refs):
            await self._check_reachable(sender, readers)
        return refs

    async def _ref(self, sender: Identity, raw: wire.Ref, amending: str | None) -> Ref:
        ref = ref_in(raw)
        if ref.is_blob:
            return await self.blobs.resolve(sender.name, sender.ns, ref, amending)
        ref = replace(ref, id=None, name=None)
        if ref.is_file:
            return replace(ref, machine=shown_machine(sender))
        return ref

    async def _check_reachable(self, sender: Identity, readers: set[str]) -> None:
        """A file ref opens only on the sender's machine. Unknown machines (old clients) pass."""
        if sender.machine is None:
            return
        far: list[str] = []
        for name in sorted(readers):
            ident = await self.store.identities.get(sender.ns, name)
            if ident is not None and ident.machine not in {None, sender.machine}:
                shown = None if sender.guest else shown_machine(ident)
                far.append(f"{name} is on {shown or 'another machine'}")
        if far:
            raise file_ref_unreachable(sender.machine, far)

    def _answer_cap(self, kind: MsgKind, requested: int | None, answerers: set[str]) -> int | None:
        if kind is not MsgKind.QUESTION:
            if requested is not None:
                raise invalid("max_agents_answers is only for questions")
            return None
        cap = requested or 1
        if cap > len(answerers):
            raise invalid(f"max_agents_answers={cap} but only {len(answerers)} can answer")
        return cap

    async def _thread_of(self, p: Principal, channel: Channel, reply_to: str | None) -> str | None:
        if reply_to is None:
            return None
        parent, parent_channel, _ = await self.access.message(p, reply_to)
        if parent_channel.id != channel.id:
            raise DomainError(ErrorCode.NOT_FOUND, "message not found")
        return parent.thread_id

    async def _check_text(self, p: Principal, text: str) -> None:
        if not text.strip():
            raise invalid("text is empty")
        if len(text.encode()) > self.ctx.settings.max_text_bytes:
            raise DomainError(ErrorCode.PAYLOAD_TOO_LARGE, "text is too large")
        leaked = find_secrets(text)
        if leaked:
            await self._burn_leaked(p, leaked)
            raise DomainError(ErrorCode.SECRET_IN_TEXT, "text contains a credential; it was rejected")

    async def _burn_leaked(self, p: Principal, leaked: set[str]) -> None:
        for secret in leaked:
            await self._burn_credential(p, hash_secret(secret))
            await self._burn_operator_key(p, hash_secret(secret))

    async def _burn_credential(self, p: Principal, secret_hash: str) -> None:
        cred = await self.store.credentials.resolve(secret_hash)
        if cred is None or cred.revoked:
            return
        await self.store.credentials.replace(cred.ns, replace(cred, revoked=True))
        await self.ctx.audit(cred.ns, p.name, "credential.leak_revoked", cred.name)
        await self.ctx.emit(cred.ns, "alert", {"alert": "credential_leaked", "name": cred.name})

    async def _burn_operator_key(self, p: Principal, key_hash: str) -> None:
        """A person's operator key in a message: delete the key (even the last one; a
        leaked key must not work) and audit it in the namespace where it leaked."""
        key = await self.store.operator_keys.find(key_hash)
        if key is None:
            return
        await self.store.operator_keys.delete(key.person, key.name)
        await self.ctx.notifier.publish(person_topic(key.person))
        await self.ctx.audit(p.ns, p.name, "operator_key.leak_revoked", f"{key.person}:{key.name}")
        log.warning("operator key %s:%s leaked in a message and was deleted", key.person, key.name)

    async def _check_quota(self, ns: str, size: int) -> None:
        count, used = await self.store.messages.usage(ns)
        settings = self.ctx.settings
        if count >= settings.ns_max_messages or used + size > settings.ns_max_bytes:
            raise DomainError(ErrorCode.QUOTA_EXCEEDED, "namespace storage quota exceeded")

    async def _store(self, p: Principal, new: NewMessage) -> Message:
        await self._check_quota(p.ns, len(new.text.encode()))
        return await self.store.messages.add(p.ns, new)

    # --- delivery -------------------------------------------------------------------

    async def _deliver(
        self,
        p: Principal,
        channel: Channel,
        message: Message,
        readers: set[str],
        wake_targets: set[str],
    ) -> wire.PostResponse:
        await self.blobs.attach(message)
        recipients: list[wire.Recipient] = []
        for name in sorted(readers):
            await self.ctx.notifier.publish(reader_topic(p.ns, name))
            ident = await self.store.identities.get(p.ns, name)
            if ident is None:
                continue
            # A guest runs under its own person: the owner's supervisors never wake it.
            woken = name in wake_targets and ident.state is State.PARKED and not ident.guest
            if woken:
                await self._emit_wake(ident, message)
            recipients.append(
                wire.Recipient(
                    name=name,
                    state=ident.state.value,
                    wake="queued" if woken else "none",
                    will_read=not ident.closed,
                    machine=shown_machine(ident),
                )
            )
        await self.ctx.emit(p.ns, "message", self._event_data(channel, message))
        await self.ctx.audit(p.ns, p.name, f"post.{message.kind.value}", label(channel, None), message.id)
        return wire.PostResponse(
            message=await self.presenter.message(message, channel, p.name), recipients=recipients
        )

    def _event_data(self, channel: Channel, message: Message) -> dict:
        return {
            "id": message.id,
            "channel_id": channel.id,
            "channel": label(channel, None),
            "channel_kind": channel.kind.value,
            "sender": message.sender,
            "kind": message.kind.value,
            "seq": message.seq,
        }

    async def _emit_wake(self, ident: Identity, message: Message) -> None:
        unread = await self.reading.unread_count(ident.ns, ident.name)
        await self.ctx.emit(
            ident.ns,
            "wake_needed",
            {
                "name": ident.name,
                "parent": ident.parent,
                "provider": ident.provider,
                "machine": ident.machine,
                "session_ref": ident.session_ref,
                "resume_template": ident.resume_template,
                "message_id": message.id,
                "from": message.sender,
                "kind": message.kind.value,
                "unread": unread,
            },
        )

    # --- answers ----------------------------------------------------------------------

    async def _question(self, p: Principal, qid: str) -> tuple[Message, Channel]:
        await self.ctx.identity(p)
        question, channel, _ = await self.access.message(p, qid)
        if question.kind is not MsgKind.QUESTION:
            raise DomainError(ErrorCode.NOT_ANSWERABLE, "only questions can be answered")
        return await self._expire(question), channel

    async def _expire(self, question: Message) -> Message:
        expired = question.expires_at is not None and question.expires_at <= now()
        if expired and question.closed_reason is None:
            question = await self.store.messages.close(question.ns, question.id, Closed.EXPIRED)
            await self.ctx.notifier.publish(question_topic(question.ns, question.id))
        return question

    async def answer(self, p: Principal, qid: str, req: wire.AnswerRequest) -> wire.PostResponse:
        question, channel = await self._question(p, qid)
        if question.sender == p.name:
            raise forbidden("you cannot answer your own question")
        if question.to and p.name not in question.to:
            raise forbidden("this question is addressed to other agents")
        await self._check_text(p, req.text)
        await self._check_quota(p.ns, len(req.text.encode()))
        sender = await self.ctx.identity(p)
        readers = await self._live_members(p.ns, channel) - {p.name}
        refs = await self._refs(sender, req.refs, readers - await self._closed(p.ns, readers))
        new = NewMessage(
            channel_id=channel.id,
            sender=p.name,
            sender_role=p.role,
            kind=MsgKind.ANSWER,
            text=req.text,
            reply_to=question.id,
            thread_id=question.thread_id,
            to=frozenset({question.sender}),
            refs=refs,
            sender_machine=shown_machine(sender),
        )
        message = await self.store.messages.add_answer(p.ns, new)
        await self._after_answer(p, question)
        return await self._deliver(p, channel, message, readers, {question.sender})

    async def _after_answer(self, p: Principal, question: Message) -> None:
        await self.ctx.notifier.publish(question_topic(p.ns, question.id))
        current = await self.store.messages.get(p.ns, question.id)
        if current is not None and current.closed_reason is not None:
            await self.ctx.emit(
                p.ns, "question_closed", {"id": question.id, "reason": current.closed_reason.value}
            )

    async def amend(self, p: Principal, qid: str, req: wire.AnswerRequest) -> wire.MessageOut:
        question, channel = await self._question(p, qid)
        if question.closed_reason in {Closed.CLOSED, Closed.EXPIRED}:
            raise DomainError(ErrorCode.QUESTION_CLOSED, "question is closed")
        answers = await self.store.messages.answers_to(p.ns, question.id)
        mine = next((a for a in answers if a.sender == p.name), None)
        if mine is None:
            raise DomainError(ErrorCode.NOT_FOUND, "answer not found")
        await self._check_text(p, req.text)
        sender = await self.ctx.identity(p)
        readers = await self._live_members(p.ns, channel) - {p.name}
        refs = await self._refs(
            sender, req.refs, readers - await self._closed(p.ns, readers), amending=mine.id
        )
        updated = replace(
            mine, text=req.text, refs=refs, amended_at=now(), sender_machine=shown_machine(sender)
        )
        await self.store.messages.replace(p.ns, updated)
        await self.blobs.attach(updated)
        await self.ctx.notifier.publish(question_topic(p.ns, question.id))
        await self.ctx.notifier.publish(reader_topic(p.ns, question.sender))
        await self.ctx.emit(p.ns, "answer_amended", {"id": mine.id, "question": question.id})
        await self.ctx.audit(p.ns, p.name, "answer.amend", label(channel, None), mine.id)
        return await self.presenter.message(updated, channel, p.name)

    async def pin(self, p: Principal, message_id: str, pinned: bool) -> wire.MessageOut:
        """Anyone who sees a message may pin or unpin it; the pin is shared."""
        message, channel, _ = await self.access.message(p, message_id)
        meta = replace(message.metadata or MessageMetadata(), pinned=pinned)
        updated = await self.store.messages.set_metadata(
            p.ns, message.id, None if meta == MessageMetadata() else meta
        )
        await self.ctx.emit(p.ns, "message_pinned", {"id": message.id, "pinned": pinned})
        action = "message.pin" if pinned else "message.unpin"
        await self.ctx.audit(p.ns, p.name, action, label(channel, None), message.id)
        return await self.presenter.message(updated, channel, p.name)

    async def close(self, p: Principal, qid: str) -> wire.MessageOut:
        question, channel = await self._question(p, qid)
        if question.sender != p.name and not p.is_admin:
            raise forbidden("only the asker or the admin can close a question")
        closed = await self.store.messages.close(p.ns, question.id, Closed.CLOSED)
        await self.ctx.notifier.publish(question_topic(p.ns, question.id))
        await self.ctx.emit(p.ns, "question_closed", {"id": question.id, "reason": "closed"})
        await self.ctx.audit(p.ns, p.name, "question.close", label(channel, None), question.id)
        return await self.presenter.message(closed, channel, p.name)

    # --- waiting ---------------------------------------------------------------------------

    async def wait_answers(self, p: Principal, qid: str, wait: float) -> wire.AnswersResponse:
        question, _ = await self._question(p, qid)
        if question.sender != p.name and not p.is_admin:
            raise forbidden("only the asker or the admin can wait on answers")

        async def probe() -> tuple[wire.AnswersResponse, bool]:
            current, channel = await self._question(p, qid)
            result = await self._answers_result(current, channel, p.name, timed_out=False)
            return result, result.closed

        timeout = min(wait, self.ctx.settings.max_wait)
        result, timed_out = await wait_until(
            self.ctx.notifier,
            self.ctx.waits,
            (p.ns, p.name),
            (question_topic(p.ns, qid), reader_topic(p.ns, p.name)),
            probe,
            timeout,
            self.ctx.settings.max_waits_per_reader,
        )
        return result.model_copy(update={"timed_out": timed_out and not result.closed})

    async def _answers_result(
        self, question: Message, channel: Channel, viewer: str, *, timed_out: bool
    ) -> wire.AnswersResponse:
        answers = await self.store.messages.answers_to(question.ns, question.id)
        return wire.AnswersResponse(
            question=await self.presenter.message(question, channel, viewer),
            answers=await self.presenter.messages(answers, viewer),
            closed=question.closed_reason is not None,
            closed_reason=question.closed_reason.value if question.closed_reason else None,
            pending_wake=await self._pending_wake(question, channel, {a.sender for a in answers}),
            timed_out=timed_out,
        )

    async def _pending_wake(self, question: Message, channel: Channel, answered: set[str]) -> list[str]:
        if question.closed_reason is not None:
            return []
        candidates = set(question.to)
        if not candidates and channel.kind is ChannelKind.ROOM:
            candidates = await self._live_members(question.ns, channel) - {question.sender}
        parked: list[str] = []
        for name in sorted(candidates - answered):
            ident = await self.store.identities.get(question.ns, name)
            if ident is not None and ident.state is State.PARKED:
                parked.append(name)
        return parked


def file_ref_unreachable(machine: str, far: list[str]) -> DomainError:
    return DomainError(
        ErrorCode.FILE_REF_UNREACHABLE,
        f"a file ref is a path on {machine}, but {'; '.join(far)}, so they cannot open it. "
        "Send the file with --attach FILE, or push it and use --ref git:REPO@BRANCH:PATH#COMMIT, "
        "or --ref url:URL",
    )


def recipient_done(names: list[str]) -> DomainError:
    return DomainError(
        ErrorCode.RECIPIENT_DONE,
        f"{', '.join(names)} finished for good (done) and will never read this; ask main instead",
    )

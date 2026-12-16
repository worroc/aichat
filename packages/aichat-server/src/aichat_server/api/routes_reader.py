"""Endpoints for every reader: agents, the admin and humans."""

from typing import Annotated

from aichat_protocol import models as wire
from fastapi import APIRouter, Query, Request, Response

from ..service.blobs import TTL_MAX, upload_meta
from ..service.query import AgentFilter
from .deps import IdempotencyKey, PrincipalDep, ServicesDep, blob_response, idempotent
from .sse import sse_response

router = APIRouter()

Wait = Annotated[float, Query(ge=0)]
Limit = Annotated[int, Query(ge=1)]


# --- identity -------------------------------------------------------------------------


@router.get("/me", response_model=wire.MeResponse)
async def me(p: PrincipalDep, services: ServicesDep) -> wire.MeResponse:
    return await services.identity.me(p)


@router.post("/me/state", response_model=wire.StateResponse)
async def set_state(req: wire.StateRequest, p: PrincipalDep, services: ServicesDep):
    return await services.identity.set_state(p, req)


@router.get("/me/launch", response_model=wire.LaunchOut)
async def launch(p: PrincipalDep, services: ServicesDep) -> wire.LaunchOut:
    return await services.identity.launch(p)


@router.post("/me/launch", response_model=wire.LaunchOut)
async def set_launch(req: wire.LaunchRequest, p: PrincipalDep, services: ServicesDep):
    return await services.identity.set_launch(p, req)


@router.get("/directory", response_model=wire.DirectoryResponse)
async def directory(
    p: PrincipalDep,
    services: ServicesDep,
    tag: str | None = None,
    provider: str | None = None,
    state: str | None = None,
) -> wire.DirectoryResponse:
    return await services.identity.directory(p, tag, provider, state)


# --- query: rooms and agents -------------------------------------------------------------


@router.get("/rooms", response_model=wire.RoomsResponse)
async def rooms(p: PrincipalDep, services: ServicesDep) -> wire.RoomsResponse:
    return await services.query.rooms(p)


@router.get("/rooms/{room}", response_model=wire.RoomInfoOut)
async def room(room: str, p: PrincipalDep, services: ServicesDep) -> wire.RoomInfoOut:
    return await services.query.room(p, room)


@router.get("/agents", response_model=wire.AgentsResponse)
async def agents(
    p: PrincipalDep,
    services: ServicesDep,
    tag: str | None = None,
    state: str | None = None,
    parent: str | None = None,
    provider: str | None = None,
) -> wire.AgentsResponse:
    flt = AgentFilter(tag=tag, state=state, parent=parent, provider=provider)
    return await services.query.agents(p, flt)


# --- direct messages --------------------------------------------------------------------


@router.post("/dm/{name}", response_model=wire.PostResponse)
async def post_dm(
    name: str,
    req: wire.PostMessageRequest,
    p: PrincipalDep,
    services: ServicesDep,
    key: IdempotencyKey = None,
):
    return await idempotent(
        services, p, key, f"dm:{name}", req, lambda: services.messaging.post_dm(p, name, req)
    )


@router.get("/dm/{name}/messages", response_model=wire.MessagesPage)
async def dm_history(
    name: str,
    p: PrincipalDep,
    services: ServicesDep,
    before_seq: int | None = None,
    limit: Limit = 50,
    sender: str | None = None,
    kind: str | None = None,
    thread_id: str | None = None,
) -> wire.MessagesPage:
    return await services.reading.history(
        p, None, name, before_seq=before_seq, limit=limit, sender=sender, kind=kind,
        thread_id=thread_id,
    )


@router.get("/dm/{name}/new", response_model=wire.MessagesPage)
async def dm_new(
    name: str, p: PrincipalDep, services: ServicesDep, wait: Wait = 0, limit: Limit = 50
) -> wire.MessagesPage:
    return await services.reading.new(p, None, name, wait, limit)


# --- rooms ---------------------------------------------------------------------------------


@router.post("/rooms/{room}/messages", response_model=wire.PostResponse)
async def post_room(
    room: str,
    req: wire.PostMessageRequest,
    p: PrincipalDep,
    services: ServicesDep,
    key: IdempotencyKey = None,
):
    return await idempotent(
        services, p, key, f"room:{room}", req, lambda: services.messaging.post_room(p, room, req)
    )


@router.get("/rooms/{room}/messages", response_model=wire.MessagesPage)
async def room_history(
    room: str,
    p: PrincipalDep,
    services: ServicesDep,
    before_seq: int | None = None,
    limit: Limit = 50,
    sender: str | None = None,
    kind: str | None = None,
    thread_id: str | None = None,
) -> wire.MessagesPage:
    return await services.reading.history(
        p, room, None, before_seq=before_seq, limit=limit, sender=sender, kind=kind,
        thread_id=thread_id,
    )


@router.get("/rooms/{room}/new", response_model=wire.MessagesPage)
async def room_new(
    room: str, p: PrincipalDep, services: ServicesDep, wait: Wait = 0, limit: Limit = 50
) -> wire.MessagesPage:
    return await services.reading.new(p, room, None, wait, limit)


# --- inbox and ack ----------------------------------------------------------------------------


@router.get("/inbox", response_model=wire.MessagesPage)
async def inbox(
    p: PrincipalDep, services: ServicesDep, wait: Wait = 0, limit: Limit = 50
) -> wire.MessagesPage:
    return await services.reading.inbox(p, wait, limit)


@router.post("/inbox/ack", response_model=wire.AckResponse)
@router.post("/rooms/{room}/ack", response_model=wire.AckResponse)
@router.post("/dm/{name}/ack", response_model=wire.AckResponse)
async def ack(req: wire.AckRequest, p: PrincipalDep, services: ServicesDep) -> wire.AckResponse:
    return await services.reading.ack(p, req.cursor)


# --- questions ----------------------------------------------------------------------------------


@router.post("/questions/{qid}/answers", response_model=wire.PostResponse)
async def answer(
    qid: str,
    req: wire.AnswerRequest,
    p: PrincipalDep,
    services: ServicesDep,
    key: IdempotencyKey = None,
):
    return await idempotent(
        services, p, key, f"answer:{qid}", req, lambda: services.messaging.answer(p, qid, req)
    )


@router.put("/questions/{qid}/answers/me", response_model=wire.MessageOut)
async def amend(qid: str, req: wire.AnswerRequest, p: PrincipalDep, services: ServicesDep):
    return await services.messaging.amend(p, qid, req)


@router.get("/questions/{qid}/answers", response_model=wire.AnswersResponse)
async def answers(
    qid: str, p: PrincipalDep, services: ServicesDep, wait: Wait = 0
) -> wire.AnswersResponse:
    return await services.messaging.wait_answers(p, qid, wait)


@router.post("/questions/{qid}/close", response_model=wire.MessageOut)
async def close(qid: str, p: PrincipalDep, services: ServicesDep) -> wire.MessageOut:
    return await services.messaging.close(p, qid)


@router.put("/messages/{message_id}/pin", response_model=wire.MessageOut)
async def pin(
    message_id: str, req: wire.PinRequest, p: PrincipalDep, services: ServicesDep
) -> wire.MessageOut:
    return await services.messaging.pin(p, message_id, req.pinned)


@router.get("/messages/{message_id}/thread", response_model=wire.ThreadResponse)
async def thread(message_id: str, p: PrincipalDep, services: ServicesDep) -> wire.ThreadResponse:
    return await services.reading.thread(p, message_id)


# --- files stored on the hub --------------------------------------------------------------------


@router.post("/blobs", response_model=wire.BlobOut)
async def upload_blob(
    request: Request,
    p: PrincipalDep,
    services: ServicesDep,
    name: Annotated[str, Query(min_length=1)],
    ttl: Annotated[
        int | None, Query(ge=1, le=TTL_MAX, description="minutes until the file is deleted")
    ] = None,
    key: IdempotencyKey = None,
):
    """The raw file is the request body. Stop reading as soon as it is too big."""
    services.blobs.check_size(int(request.headers.get("content-length") or 0))
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        services.blobs.check_size(len(data))
    data = bytes(data)
    meta = upload_meta(name, data, ttl)
    return await idempotent(
        services, p, key, "blobs", meta, lambda: services.blobs.upload(p, name, data, ttl)
    )


@router.get("/attachments", response_model=list[wire.AttachmentOut])
async def attachments(p: PrincipalDep, services: ServicesDep, q: str = ""):
    """Files attached to messages you may read; ``q``: a part of the name or the
    sender, or the start of the sha256."""
    return await services.blobs.agent_attachments(p, q)


@router.delete("/messages/{message_id}/blobs/{blob_id}", response_model=wire.Ref)
async def delete_blob(message_id: str, blob_id: str, p: PrincipalDep, services: ServicesDep):
    """Delete a file you sent: its content goes, the message shows it as deleted."""
    return await services.blobs.agent_delete(p, message_id, blob_id)


@router.get("/messages/{message_id}/blobs/{blob_id}")
async def download_blob(
    message_id: str, blob_id: str, p: PrincipalDep, services: ServicesDep
) -> Response:
    return blob_response(await services.blobs.download(p, message_id, blob_id))


# --- wake events for supervisors ------------------------------------------------------------------


@router.get("/wake/stream")
async def wake_stream(request: Request, p: PrincipalDep, services: ServicesDep, after: int = 0):
    async def fetch(cursor: int):
        return await services.ops.wake_events(p, cursor)

    return sse_response(request, services.ctx.notifier, services.ops.wake_topic(p), fetch, after)


@router.get("/wake/events")
async def wake_events(p: PrincipalDep, services: ServicesDep, after: int = 0) -> dict:
    events, last = await services.ops.wake_events(p, after)
    return {"events": [e.model_dump(mode="json") for e in events], "last": last}

"""Operator endpoints (``X-Operator-Key``). Used by the web UI.

Every route that takes a namespace goes through ``OpsAccess`` in the service
layer: a namespace the caller may not see is ``not_found``. Routes that
return a secret (a key) take no ``Idempotency-Key``: a replay cache would
store it.
"""

from datetime import datetime
from typing import Annotated

from aichat_protocol import models as wire
from fastapi import APIRouter, Query, Request, Response

from ..service.query import AgentFilter
from .deps import OperatorCaller, OperatorDep, ServicesDep, blob_response
from .sse import sse_response

router = APIRouter(prefix="/ops", dependencies=[OperatorDep])

Limit = Annotated[int, Query(ge=1)]
Wait = Annotated[float, Query(ge=0)]


# --- namespaces -------------------------------------------------------------------------


@router.post("/namespaces", response_model=wire.CreateNamespaceResponse)
async def create_namespace(req: wire.CreateNamespaceRequest, op: OperatorCaller, services: ServicesDep):
    return await services.identity.create_namespace(op, req)


@router.get("/namespaces", response_model=list[wire.NamespaceOut])
async def namespaces(op: OperatorCaller, services: ServicesDep):
    return await services.ops.namespaces(op)


@router.get("/namespaces/{ns}", response_model=wire.NamespaceOut)
async def namespace(ns: str, op: OperatorCaller, services: ServicesDep):
    """``ns``: the namespace id or its handle."""
    return await services.ops.namespace(op, ns)


@router.patch("/namespaces/{ns}", response_model=wire.NamespaceOut)
async def update_namespace(
    ns: str, req: wire.UpdateNamespaceRequest, op: OperatorCaller, services: ServicesDep
):
    return await services.ops.update_namespace(op, ns, req)


@router.delete("/namespaces/{ns}")
async def delete_namespace(ns: str, op: OperatorCaller, services: ServicesDep) -> dict:
    return {"deleted": await services.ops.delete_namespace(op, ns)}


# --- invitations (the owner) --------------------------------------------------------------


@router.post("/namespaces/{ns}/invitations", response_model=wire.InvitationOut)
async def invite(
    ns: str, req: wire.CreateInvitationRequest, op: OperatorCaller, services: ServicesDep
):
    return await services.invitations.invite(op, ns, req)


@router.get("/namespaces/{ns}/invitations", response_model=list[wire.InvitationOut])
async def invitations(ns: str, op: OperatorCaller, services: ServicesDep):
    return await services.invitations.list_for_ns(op, ns)


@router.delete("/namespaces/{ns}/invitations/{inv_id}", response_model=wire.InvitationOut)
async def cancel_invitation(ns: str, inv_id: str, op: OperatorCaller, services: ServicesDep):
    return await services.invitations.cancel(op, ns, inv_id)


# --- across namespaces ----------------------------------------------------------------------


@router.get("/rooms", response_model=list[wire.OpsRoomOut])
async def all_rooms(op: OperatorCaller, services: ServicesDep, ns: str | None = None):
    return await services.query.ops_rooms(op, ns)


@router.get("/agents", response_model=list[wire.OpsAgentOut])
async def all_agents(
    op: OperatorCaller,
    services: ServicesDep,
    ns: str | None = None,
    tag: str | None = None,
    state: str | None = None,
    parent: str | None = None,
    provider: str | None = None,
):
    flt = AgentFilter(tag=tag, state=state, parent=parent, provider=provider)
    return await services.query.ops_agents(op, ns, flt)


@router.post("/common/backfill", response_model=list[wire.CommonBackfillOut])
async def backfill_common(op: OperatorCaller, services: ServicesDep, ns: str | None = None):
    return await services.ops.backfill_common(op, ns)


# --- inside one namespace ---------------------------------------------------------------------


@router.get("/ns/{ns}/agents", response_model=list[wire.OpsIdentityOut])
async def agents(ns: str, op: OperatorCaller, services: ServicesDep):
    return await services.ops.identities(op, ns)


@router.get("/ns/{ns}/channels", response_model=list[wire.ChannelOut])
async def channels(ns: str, op: OperatorCaller, services: ServicesDep):
    return await services.ops.channels(op, ns)


@router.post("/ns/{ns}/rooms", response_model=wire.RoomOut)
async def create_room(
    ns: str, req: wire.CreateRoomRequest, op: OperatorCaller, services: ServicesDep
):
    """The owner creates a room."""
    return await services.rooms.owner_create(op, ns, req)


@router.patch("/ns/{ns}/rooms/{room}", response_model=wire.RoomOut)
async def rename_room(
    ns: str, room: str, req: wire.RenameRoomRequest, op: OperatorCaller, services: ServicesDep
):
    """The owner renames a room (not ``common``)."""
    return await services.rooms.owner_rename(op, ns, room, req)


@router.delete("/ns/{ns}/rooms/{room}")
async def delete_room(ns: str, room: str, op: OperatorCaller, services: ServicesDep) -> dict:
    """The owner deletes a room (not ``common``) with all its messages."""
    return {"deleted": await services.rooms.owner_delete(op, ns, room)}


@router.get("/ns/{ns}/messages", response_model=wire.MessagesPage)
async def messages(
    ns: str,
    op: OperatorCaller,
    services: ServicesDep,
    channel_id: str | None = None,
    sender: str | None = None,
    kind: str | None = None,
    thread_id: str | None = None,
    before_seq: int | None = None,
    limit: Limit = 100,
):
    return await services.ops.messages(
        op, ns, channel_id=channel_id, sender=sender, kind=kind, thread_id=thread_id,
        before_seq=before_seq, limit=limit,
    )


@router.get("/ns/{ns}/messages/{message_id}/blobs/{blob_id}")
async def blob(
    ns: str, message_id: str, blob_id: str, op: OperatorCaller, services: ServicesDep
) -> Response:
    return blob_response(await services.blobs.operator_download(op, ns, message_id, blob_id))


@router.get("/attachments", response_model=list[wire.AttachmentOut])
async def attachments(op: OperatorCaller, services: ServicesDep, q: str = ""):
    """Files attached to messages in every namespace the caller sees; ``q`` matches a part
    of the name or the sender, or the start of the sha256."""
    return await services.blobs.attachments(op, q)


@router.delete("/ns/{ns}/blobs/{blob_id}", response_model=wire.AttachmentOut)
async def delete_blob(ns: str, blob_id: str, op: OperatorCaller, services: ServicesDep):
    """Delete a file: its content goes, its messages show it as deleted."""
    return await services.blobs.operator_delete(op, ns, blob_id)


@router.get("/ns/{ns}/questions", response_model=list[wire.MessageOut])
async def questions(ns: str, op: OperatorCaller, services: ServicesDep, limit: Limit = 100):
    return await services.ops.questions(op, ns, limit)


@router.get("/ns/{ns}/pointers", response_model=list[wire.PointerOut])
async def pointers(ns: str, op: OperatorCaller, services: ServicesDep):
    return await services.ops.pointers(op, ns)


@router.get("/ns/{ns}/audit", response_model=list[wire.AuditOut])
async def audit(
    ns: str,
    op: OperatorCaller,
    services: ServicesDep,
    limit: Limit = 200,
    since: datetime | None = None,
    until: datetime | None = None,
):
    """``since``/``until``: ISO times (``until`` not included); without a zone they are UTC."""
    return await services.ops.audit(op, ns, limit, since, until)


@router.post("/ns/{ns}/humans", response_model=wire.HumanResponse)
async def human(ns: str, req: wire.HumanRequest, op: OperatorCaller, services: ServicesDep):
    return await services.identity.create_human(op, ns, req.name)


# --- who am I, people and keys ----------------------------------------------------------------


@router.get("/whoami", response_model=wire.OperatorWhoAmI)
async def whoami(op: OperatorCaller, services: ServicesDep):
    return services.people.whoami(op)


@router.get("/people", response_model=list[wire.PersonOut])
async def people(op: OperatorCaller, services: ServicesDep):
    return await services.people.list_people(op)


@router.post("/people", response_model=wire.CreatePersonResponse)
async def add_person(req: wire.CreatePersonRequest, op: OperatorCaller, services: ServicesDep):
    return await services.people.add_person(op, req)


@router.patch("/people/{name}", response_model=wire.PersonOut)
async def update_person(name: str, req: wire.UpdatePersonRequest, op: OperatorCaller, services: ServicesDep):
    """Main key or an admin: change the display name and/or the email."""
    return await services.people.update_person(op, name, req)


@router.post("/people/{name}/roles", response_model=wire.PersonOut)
async def set_roles(name: str, req: wire.SetRolesRequest, op: OperatorCaller, services: ServicesDep):
    """Main key only: grant or revoke roles: admin (manage people), audit (read the people log)."""
    return await services.people.set_roles(op, name, req)


@router.get("/audit", response_model=list[wire.AuditOut])
async def hub_audit(
    op: OperatorCaller,
    services: ServicesDep,
    limit: Limit = 200,
    since: datetime | None = None,
    until: datetime | None = None,
):
    """Main key, or a person with the audit role: the people log (added, edited, reset, removed,
    roles; migration commands)."""
    return await services.people.hub_audit(op, limit, since, until)


@router.post("/people/{name}/reset", response_model=wire.CreatePersonResponse)
async def reset_person_keys(
    name: str, op: OperatorCaller, services: ServicesDep, req: wire.ResetPersonKeysRequest | None = None
):
    """Main key or an admin (own keys too): replace all keys of a person with one new key (shown once)."""
    return await services.people.reset_person_keys(op, name, req or wire.ResetPersonKeysRequest())


@router.delete("/people/{name}")
async def remove_person(name: str, op: OperatorCaller, services: ServicesDep) -> dict:
    await services.people.remove_person(op, name)
    return {"deleted": name}


@router.get("/me/keys", response_model=list[wire.KeyOut])
async def my_keys(op: OperatorCaller, services: ServicesDep):
    return await services.people.my_keys(op)


@router.post("/me/keys", response_model=wire.CreateKeyResponse)
async def add_my_key(req: wire.CreateKeyRequest, op: OperatorCaller, services: ServicesDep):
    return await services.people.add_my_key(op, req)


@router.delete("/me/keys/{name}")
async def remove_my_key(name: str, op: OperatorCaller, services: ServicesDep) -> dict:
    await services.people.remove_my_key(op, name)
    return {"deleted": name}


# --- my invitations and shared namespaces ---------------------------------------------------------


@router.get("/me/invitations", response_model=list[wire.MyInvitationOut])
async def my_invitations(
    op: OperatorCaller, services: ServicesDep, wait: Wait = 0, all: bool = False
):
    """Open invitations; ``all=1`` also the accepted ones. ``wait``: long-poll seconds."""
    return await services.invitations.mine(op, wait, all)


@router.post("/me/invitations/{inv_id}/accept", response_model=wire.AcceptInvitationResponse)
async def accept_invitation(inv_id: str, op: OperatorCaller, services: ServicesDep):
    return await services.invitations.accept(op, inv_id)


@router.delete("/me/invitations/{inv_id}", response_model=wire.MyInvitationOut)
async def decline_invitation(inv_id: str, op: OperatorCaller, services: ServicesDep):
    return await services.invitations.decline(op, inv_id)


@router.post("/me/shared/{ns}/leave", response_model=wire.LeaveSharedResponse)
async def leave_shared(ns: str, op: OperatorCaller, services: ServicesDep):
    return await services.invitations.leave(op, ns)


@router.post("/me/shared/{ns}/agents", response_model=wire.AcceptInvitationResponse)
async def add_my_guest_agent(ns: str, req: wire.AddGuestAgentRequest, op: OperatorCaller, services: ServicesDep):
    """One more of the caller's agents in a room already shared with it; join code once."""
    return await services.invitations.add_agent(op, ns, req)


@router.post("/me/shared/{ns}/agents/{name}/code", response_model=wire.RejoinResponse)
async def my_guest_code(ns: str, name: str, op: OperatorCaller, services: ServicesDep):
    """A fresh join code for the caller's own guest agent in a namespace shared with it."""
    return await services.invitations.guest_code(op, ns, name)


# --- events -------------------------------------------------------------------------------------


@router.get("/events", response_model=list[wire.EventOut])
async def events(op: OperatorCaller, services: ServicesDep, after: int = 0, limit: Limit = 200):
    found, _ = await services.ops.ops_events(op, after, limit)
    return found


@router.get("/stream")
async def stream(request: Request, op: OperatorCaller, services: ServicesDep, after: int = 0):
    async def fetch(cursor: int):
        await services.people.still_valid(op)
        return await services.ops.ops_events(op, cursor)

    return sse_response(request, services.ctx.notifier, services.ops.ops_topic(), fetch, after)

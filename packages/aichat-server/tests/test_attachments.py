"""Attachments: one blob per upload, TTL, delete, and the operator's Attachments page."""

from datetime import UTC, datetime, timedelta

import pytest
from aichat_server.service import blobs as blobs_service
from aichat_server.service import present
from conftest import MAIN, code_of
from sharing import World, accept, build, invite


@pytest.fixture
async def world(hub) -> World:
    return await build(hub)


async def _upload(actor, data: bytes, name: str = "f.txt", ttl: int | None = None) -> dict:
    params = {"name": name} | ({"ttl": ttl} if ttl else {})
    resp = await actor.post("/blobs", content=data, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _send(actor, room: str, blob: dict, text: str = "file") -> dict:
    body = {"text": text, "refs": [{"type": "blob", "id": blob["id"]}]}
    return (await actor.ok("post", f"/rooms/{room}/messages", body))["message"]


def _later(monkeypatch, minutes: float) -> None:
    """Move the hub's clock forward for the code that decides whether a file is gone."""
    t = datetime.now(UTC) + timedelta(minutes=minutes)
    monkeypatch.setattr(blobs_service, "now", lambda: t)
    monkeypatch.setattr(present, "now", lambda: t)


async def _page(w: World, who: dict, q: str = "") -> list[dict]:
    resp = await w.hub.client.get("/ops/attachments", params={"q": q}, headers=who)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_same_content_is_a_new_blob(world):
    first = await _upload(world.main, b"same", "a.txt")
    again = await _upload(world.main, b"same", "b.txt")
    assert first["id"] != again["id"] and first["sha256"] == again["sha256"]


async def test_upload_ttl_is_shown_on_the_ref(world):
    blob = await _upload(world.main, b"short", ttl=5)
    assert blob["ttl_minutes"] == 5 and blob["expires_at"]
    msg = await _send(world.main, "dev", blob)
    (ref,) = msg["refs"]
    assert (ref["ttl_minutes"], ref["deleted"]) == (5, None)
    bad = await world.main.post("/blobs", content=b"x", params={"name": "x", "ttl": 0})
    assert bad.status_code == 422


async def test_expired_file_is_gone_at_once(world, monkeypatch):
    blob = await _upload(world.main, b"short", ttl=5)
    msg = await _send(world.main, "dev", blob)
    url = f"/messages/{msg['id']}/blobs/{blob['id']}"
    assert (await world.worker.get(url)).status_code == 200
    _later(monkeypatch, 6)
    assert code_of(await world.worker.get(url)) == "file_deleted"
    page = (await world.worker.ok("get", "/rooms/dev/messages"))["messages"]
    (ref,) = next(m for m in page if m["id"] == msg["id"])["refs"]
    assert ref["deleted"] == "ttl"
    (row,) = [a for a in await _page(world, world.owner) if a["id"] == blob["id"]]
    assert row["deleted"] == "ttl" and not row["can_delete"]


async def test_sweep_drops_expired_data(world, app, monkeypatch):
    blob = await _upload(world.main, b"short", ttl=1)
    keep = await _upload(world.main, b"keep")
    store = app.state.services.ctx.store
    assert await app.state.services.blobs.sweep() == 0
    _later(monkeypatch, 2)
    assert await app.state.services.blobs.sweep() == 1
    assert (await store.blobs.read(world.ns, blob["id"])).data == b""
    assert (await store.blobs.read(world.ns, keep["id"])).data == b"keep"


async def test_a_file_belongs_to_one_message_of_its_uploader(world):
    blob = await _upload(world.main, b"once")
    await _send(world.main, "dev", blob)
    again = await world.main.post(
        "/rooms/dev/messages", json={"text": "again", "refs": [{"type": "blob", "id": blob["id"]}]}
    )
    assert code_of(again) == "invalid"
    other = await _upload(world.main, b"mine")
    stolen = await world.worker.post(
        "/rooms/dev/messages", json={"text": "x", "refs": [{"type": "blob", "id": other["id"]}]}
    )
    assert code_of(stolen) == "not_found"


async def test_owner_deletes_and_the_message_keeps_a_trace(world):
    blob = await _upload(world.main, b"bye", "bye.txt")
    msg = await _send(world.main, "dev", blob)
    resp = await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{blob['id']}", headers=world.owner)
    assert resp.status_code == 200, resp.text
    row = resp.json()
    assert (row["deleted"], row["deleted_by"], row["name"]) == ("user", "tester", "bye.txt")
    url = f"/messages/{msg['id']}/blobs/{blob['id']}"
    assert code_of(await world.worker.get(url)) == "file_deleted"
    page = (await world.worker.ok("get", "/rooms/dev/messages"))["messages"]
    (ref,) = next(m for m in page if m["id"] == msg["id"])["refs"]
    assert (ref["deleted"], ref["name"]) == ("user", "bye.txt")
    again = await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{blob['id']}", headers=world.owner)
    assert again.status_code == 200 and again.json()["deleted"] == "user"


async def test_guest_deletes_only_its_own_agents_files(world):
    mine = await _upload(world.guest, b"from ari", "ari.txt")
    await _send(world.guest, "dev", mine)
    owners = await _upload(world.main, b"from owner", "owner.txt")
    await _send(world.main, "dev", owners)
    client = world.hub.client
    denied = await client.delete(f"/ops/ns/{world.ns}/blobs/{owners['id']}", headers=world.ari)
    assert code_of(denied) == "forbidden"
    hidden = await client.delete(f"/ops/ns/{world.ns}/blobs/{world.secret_bid}", headers=world.ari)
    assert code_of(hidden) == "not_found"
    ok = await client.delete(f"/ops/ns/{world.ns}/blobs/{mine['id']}", headers=world.ari)
    assert ok.status_code == 200 and ok.json()["deleted"] == "user"
    stranger = await client.delete(f"/ops/ns/{world.ns}/blobs/{owners['id']}", headers=world.bob)
    assert code_of(stranger) == "not_found"


async def test_page_lists_what_the_caller_sees(world):
    mine = await _upload(world.guest, b"same bytes", "ari.txt")
    await _send(world.guest, "dev", mine)
    copy = await _upload(world.main, b"same bytes", "copy.txt")
    await _send(world.main, "dev", copy)
    dm = await _upload(world.main, b"dm file", "dm.txt")
    await world.main.ok("post", "/dm/worker", {"text": "f", "refs": [{"type": "blob", "id": dm["id"]}]})
    owner = {a["name"]: a for a in await _page(world, world.owner)}
    assert set(owner) == {"s.txt", "ari.txt", "copy.txt", "dm.txt"}
    assert owner["dm.txt"]["channel_kind"] == "dm" and owner["dm.txt"]["channel"] == "main <-> worker"
    assert owner["s.txt"]["channel"] == "#secret" and owner["s.txt"]["handle"] == world.handle
    assert owner["ari.txt"]["copies"] == 2 and owner["dm.txt"]["copies"] == 1
    assert all(a["can_delete"] for a in owner.values())
    guest = {a["name"]: a for a in await _page(world, world.ari)}
    assert set(guest) == {"ari.txt", "copy.txt"}  # no private room, no DM
    assert guest["ari.txt"]["can_delete"] and not guest["copy.txt"]["can_delete"]
    assert await _page(world, world.bob) == []
    assert await _page(world, MAIN) == []
    assert {a["name"] for a in await _page(world, world.owner, "COPY")} == {"copy.txt"}
    sha = owner["copy.txt"]["sha256"][:12]
    assert {a["name"] for a in await _page(world, world.owner, sha)} == {"ari.txt", "copy.txt"}


async def test_deleting_an_expired_file_keeps_the_ttl_reason(world, monkeypatch):
    blob = await _upload(world.main, b"short", ttl=1)
    await _send(world.main, "dev", blob)
    _later(monkeypatch, 2)
    resp = await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{blob['id']}", headers=world.owner)
    assert resp.status_code == 200 and resp.json()["deleted"] == "ttl"
    events = (await world.hub.client.get("/ops/events", headers=world.owner)).json()
    assert not [e for e in events if e["type"] == "blob_deleted"]


async def test_ttl_has_an_upper_bound(world):
    resp = await world.main.post("/blobs", content=b"x", params={"name": "x", "ttl": 10**10})
    assert resp.status_code == 422


async def test_guest_gets_the_delete_event_of_a_message_it_sees(world):
    blob = await _upload(world.main, b"shared", "shared.txt")
    msg = await _send(world.main, "dev", blob)
    await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{blob['id']}", headers=world.owner)
    events = (await world.hub.client.get("/ops/events", headers=world.ari)).json()
    (event,) = [e for e in events if e["type"] == "blob_deleted"]
    assert event["data"]["message_id"] == msg["id"] and event["data"]["seq"] == msg["seq"]
    secret = await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{world.secret_bid}", headers=world.owner)
    assert secret.status_code == 200
    events = (await world.hub.client.get("/ops/events", headers=world.ari)).json()
    assert len([e for e in events if e["type"] == "blob_deleted"]) == 1  # not the private room's


async def test_guest_gets_no_delete_event_below_its_history_floor(world):
    await world.main.ok("post", "/admin/rooms", {"name": "late", "history": "since_join"})
    early = await _upload(world.main, b"before you", "early.txt")
    await _send(world.main, "late", early)
    inv = await invite(world.hub, world.ns, "ari", "late")
    await accept(world.hub, world.ari, inv["id"])  # ari's guest agent joins the room
    resp = await world.hub.client.delete(f"/ops/ns/{world.ns}/blobs/{early['id']}", headers=world.owner)
    assert resp.status_code == 200
    events = (await world.hub.client.get("/ops/events", headers=world.ari)).json()
    assert not [e for e in events if e["type"] == "blob_deleted"]
    assert "early.txt" not in {a["name"] for a in await _page(world, world.ari)}


async def test_file_without_ttl_is_gone_after_two_years(world, monkeypatch):
    blob = await _upload(world.main, b"old news")
    assert blob["ttl_minutes"] is None and blob["expires_at"]  # two years after the upload
    msg = await _send(world.main, "dev", blob)
    _later(monkeypatch, 731 * 24 * 60)
    assert code_of(await world.worker.get(f"/messages/{msg['id']}/blobs/{blob['id']}")) == "file_deleted"
    big = await world.main.post("/blobs", content=b"x", params={"name": "x", "ttl": 731 * 24 * 60})
    assert big.status_code == 422


async def test_deleting_a_room_removes_its_files(world, app):
    await world.main.ok("post", "/admin/rooms", {"name": "tmp"})
    blob = await _upload(world.main, b"in tmp", "tmp.txt")
    await _send(world.main, "tmp", blob)
    resp = await world.hub.client.delete(f"/ops/ns/{world.ns}/rooms/tmp", headers=world.owner)
    assert resp.status_code == 200, resp.text
    assert await app.state.services.ctx.store.blobs.get(world.ns, blob["id"]) is None
    assert "tmp.txt" not in {a["name"] for a in await _page(world, world.owner)}


async def test_agent_deletes_only_files_it_sent(world):
    blob = await _upload(world.main, b"mine", "mine.txt")
    msg = await _send(world.main, "dev", blob)
    url = f"/messages/{msg['id']}/blobs/{blob['id']}"
    assert code_of(await world.worker.delete(url)) == "forbidden"
    assert code_of(await world.guest.delete(f"/messages/{world.secret_mid}/blobs/{world.secret_bid}")) == "not_found"
    resp = await world.main.delete(url)
    assert resp.status_code == 200 and resp.json()["deleted"] == "user"
    assert code_of(await world.worker.get(url)) == "file_deleted"
    (row,) = [a for a in await _page(world, world.owner) if a["id"] == blob["id"]]
    assert row["deleted_by"] == "main"


async def test_agent_lists_the_files_of_messages_it_reads(world):
    mine = await _upload(world.worker, b"from worker", "w.txt")
    await _send(world.worker, "dev", mine)
    other = await _upload(world.main, b"from main", "m.txt")
    await _send(world.main, "dev", other)
    dm = await _upload(world.main, b"dm", "dm.txt")
    await world.main.ok("post", "/dm/worker", {"text": "f", "refs": [{"type": "blob", "id": dm["id"]}]})
    worker = {a["name"]: a for a in await world.worker.ok("get", "/attachments")}
    assert set(worker) == {"s.txt", "w.txt", "m.txt", "dm.txt"}  # rooms dev and secret, its DM
    assert worker["w.txt"]["can_delete"] and not worker["m.txt"]["can_delete"]
    assert worker["dm.txt"]["channel"] == "@main" and worker["m.txt"]["channel"] == "#dev"
    assert all(a["ns_id"] == "" and a["handle"] == "" for a in worker.values())
    guest = {a["name"] for a in await world.guest.ok("get", "/attachments")}
    assert guest == {"w.txt", "m.txt"}  # only the shared room: no private room, no DM
    assert {a["name"] for a in await world.worker.ok("get", "/attachments?q=W.T")} == {"w.txt"}
    by_sender = {a["name"] for a in await world.worker.ok("get", "/attachments?q=MAI")}
    assert by_sender == {"s.txt", "m.txt", "dm.txt"}  # all sent by main

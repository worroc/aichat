"""The namespace owner creates, renames and deletes rooms through the operator API."""

import pytest
from conftest import MAIN, code_of
from sharing import World, build


@pytest.fixture
async def world(hub) -> World:
    return await build(hub)


def _url(w: World, room: str = "") -> str:
    return f"/ops/ns/{w.ns}/rooms" + (f"/{room}" if room else "")


async def _rooms(w: World) -> dict[str, dict]:
    channels = (await w.hub.client.get(f"/ops/ns/{w.ns}/channels", headers=w.owner)).json()
    return {c["name"]: c for c in channels if c["kind"] == "room"}


async def test_owner_creates_a_room_and_posts_in_it(world):
    w = world
    resp = await w.hub.client.post(_url(w), json={"name": "Plans", "members": ["worker"]}, headers=w.owner)
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "plans" and resp.json()["members"] == ["worker"]
    owner_human = await w.hub.human(w.ns, "human-tester")
    await owner_human.ok("post", "/rooms/plans/messages", {"text": "hello"})
    assert "plans" in await _rooms(w)
    again = await w.hub.client.post(_url(w), json={"name": "plans"}, headers=w.owner)
    assert code_of(again) == "already_exists"
    bad = await w.hub.client.post(_url(w), json={"name": "Bad Name"}, headers=w.owner)
    assert code_of(bad) == "invalid"
    ghost = await w.hub.client.post(_url(w), json={"name": "x2", "members": ["nobody"]}, headers=w.owner)
    assert code_of(ghost) == "not_found"


async def test_rename_keeps_messages_members_and_invitations(world):
    w = world
    resp = await w.hub.client.patch(_url(w, "secret"), json={"name": "hidden"}, headers=w.owner)
    assert resp.status_code == 200, resp.text
    assert set(resp.json()["members"]) == {"main", "worker"}
    rooms = await _rooms(w)
    assert "secret" not in rooms and rooms["hidden"]["messages"] == 1
    await w.main.ok("post", "/rooms/hidden/messages", {"text": "still here"})
    assert code_of(await w.main.post("/rooms/secret/messages", {"text": "x"})) == "not_found"
    (bob_inv,) = (await w.hub.client.get("/ops/me/invitations", headers=w.bob)).json()
    assert bob_inv["room"] == "hidden"


async def test_rename_checks(world):
    w = world
    patch = w.hub.client.patch
    assert code_of(await patch(_url(w, "dev"), json={"name": "secret"}, headers=w.owner)) == "already_exists"
    assert code_of(await patch(_url(w, "dev"), json={"name": "Bad Name"}, headers=w.owner)) == "invalid"
    assert code_of(await patch(_url(w, "nope"), json={"name": "x2"}, headers=w.owner)) == "not_found"
    assert code_of(await patch(_url(w, "common"), json={"name": "x2"}, headers=w.owner)) == "forbidden"
    same = await patch(_url(w, "dev"), json={"name": "dev"}, headers=w.owner)
    assert same.status_code == 200


async def test_delete_removes_the_room_and_its_guest(world):
    w = world
    resp = await w.hub.client.delete(_url(w, "dev"), headers=w.owner)
    assert resp.status_code == 200 and resp.json() == {"deleted": "dev"}
    assert "dev" not in await _rooms(w)
    assert code_of(await w.main.post("/rooms/dev/messages", {"text": "x"})) == "not_found"
    # ari's guest agent had only this room: it is revoked, and ari no longer sees the namespace
    assert (await w.guest.get("/me")).status_code == 401
    shared = (await w.hub.client.get("/ops/me/invitations", headers=w.ari)).json()
    assert all(i["room"] != "dev" for i in shared)
    namespaces = (await w.hub.client.get("/ops/namespaces", headers=w.ari)).json()
    assert w.ns not in {n["id"] for n in namespaces}
    # the name is free again
    await w.main.ok("post", "/admin/rooms", {"name": "dev"})


async def test_delete_removes_open_invitations(world):
    w = world
    assert (await w.hub.client.delete(_url(w, "secret"), headers=w.owner)).status_code == 200
    assert (await w.hub.client.get("/ops/me/invitations", headers=w.bob)).json() == []


async def test_only_the_owner_may_manage_rooms(world):
    w = world
    for who, code in ((w.ari, "forbidden"), (w.bob, "not_found"), (MAIN, "not_found")):
        assert code_of(await w.hub.client.post(_url(w), json={"name": "x2"}, headers=who)) == code
        resp = await w.hub.client.patch(_url(w, "dev"), json={"name": "x2"}, headers=who)
        assert code_of(resp) == code
        assert code_of(await w.hub.client.delete(_url(w, "dev"), headers=who)) == code
    assert code_of(await w.hub.client.delete(_url(w, "common"), headers=w.owner)) == "forbidden"
    assert {"dev", "secret", "common"} <= set(await _rooms(w))


async def test_guest_sees_the_rename_event(world):
    w = world
    await w.hub.client.patch(_url(w, "dev"), json={"name": "dev2"}, headers=w.owner)
    await w.hub.client.patch(_url(w, "secret"), json={"name": "hidden"}, headers=w.owner)
    events = (await w.hub.client.get("/ops/events", headers=w.ari)).json()
    renamed = [e["data"] for e in events if e["type"] == "room_renamed"]
    assert renamed == [{"room": "dev2", "old": "dev"}]

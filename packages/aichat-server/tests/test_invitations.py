"""Invitations, guests and shared rooms, end to end."""

import asyncio

import pytest
from aichat_server.service.invitations import guest_base
from conftest import MAIN, Actor, code_of
from sharing import World, accept, build, invite


@pytest.fixture
async def world(hub) -> World:
    return await build(hub)


def test_guest_base_makes_a_valid_agent_name():
    assert guest_base("ari") == "ari-guest"
    assert guest_base("a.b_c") == "a-b-c-guest"
    assert guest_base("9lives") == "g-9lives-guest"
    assert guest_base("human-x") == "g-human-x-guest"
    assert len(guest_base("x" * 32)) <= 32


# --- inviting ---------------------------------------------------------------------------


async def test_invitee_waits_and_sees_only_the_invitation(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    ari = await hub.person("ari")
    waiter = asyncio.create_task(hub.client.get("/ops/me/invitations", params={"wait": 5}, headers=ari))
    await asyncio.sleep(0.05)
    assert not waiter.done()
    made = await invite(hub, ns, "ari", "dev", message="help with the parser")
    (got,) = (await waiter).json()
    assert got["id"] == made["id"] and got["owner"] == "tester" and got["room"] == "dev"
    assert got["agent_name"] == "ari-guest" and got["message"] == "help with the parser"
    assert got["inviter"] == "tester" and got["state"] == "open" and got["ns_id"] == ns
    assert set(got) == {
        "id", "ns_id", "handle", "title", "owner", "room", "agent_name", "message", "inviter",
        "created_at", "expires_at", "state",
    }
    (listed,) = (await hub.client.get(f"/ops/namespaces/{ns}/invitations", headers=hub.op)).json()
    assert listed["person"] == "ari" and listed["state"] == "open"


async def test_invite_checks(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await hub.person("ari")
    url = f"/ops/namespaces/{ns}/invitations"

    async def post(**body):
        return await hub.client.post(url, json=body, headers=hub.op)

    assert code_of(await post(person="nobody", room="dev")) == "not_found"
    assert code_of(await post(person="tester", room="dev")) == "invalid"
    assert code_of(await post(person="ari", room="nope")) == "not_found"
    assert code_of(await post(person="ari", room="dev", agent_name="Bad Name")) == "invalid"
    assert code_of(await post(person="ari", room="dev", message="x" * 501)) == "invalid"
    assert (await post(person="ari", room="dev")).status_code == 200
    assert code_of(await post(person="ari", room="dev")) == "already_exists"


async def test_agent_name_skips_names_of_others(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await hub.agent(main, "ari-guest")
    await hub.person("ari")
    assert (await invite(hub, ns, "ari", "dev"))["agent_name"] == "ari-guest-2"


async def test_admin_agent_invites_without_seeing_the_title(hub):
    resp = await hub.client.post(
        "/ops/namespaces", json={"admin_name": "main", "title": "hidden-title"}, headers=hub.op
    )
    main = await hub.join(resp.json()["join_code"])
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await hub.person("ari")
    worker = await hub.agent(main, "worker")
    assert code_of(await worker.post("/admin/invitations", {"person": "ari", "room": "dev"})) == "forbidden"
    made = await main.ok("post", "/admin/invitations", {"person": "ari", "room": "dev"})
    assert made["inviter"] == "main" and "hidden-title" not in str(made)
    assert set(made) == {
        "id", "room", "person", "agent_name", "message", "inviter", "created_at", "expires_at", "state",
    }


# --- accepting ----------------------------------------------------------------------------


async def test_guest_agent_sees_only_its_room(world):
    me = await world.guest.ok("get", "/me")
    assert me["guest_of"] == "ari" and [r["name"] for r in me["rooms"]] == ["dev"]
    assert me["rooms"][0]["shared_with"] == ["ari"]
    await world.hub.agent(world.main, "loner")  # only in common
    names = {i["name"] for i in (await world.guest.ok("get", "/directory"))["identities"]}
    assert names == {"main", "worker", "human-ari"}
    assert [r["name"] for r in (await world.guest.ok("get", "/rooms"))["rooms"]] == ["dev"]
    for url in ("/rooms/secret/messages", "/rooms/common/messages"):
        assert code_of(await world.guest.get(url)) == "not_found"
    assert code_of(await world.guest.post("/dm/worker", {"text": "hi"})) == "not_found"
    history = (await world.guest.ok("get", "/rooms/dev/messages"))["messages"]
    assert [m["text"] for m in history] == ["shared hello"] and history[0]["shared"]


async def test_guest_cannot_create_agents(world):
    resp = await world.guest.post("/agents/children", {"name": "kid"})
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    assert code_of(await world.guest.post("/admin/agents", {"name": "kid"})) == "forbidden"


async def test_guest_human_seat_reads_only_shared_rooms(world):
    seat = world.seat
    me = await seat.ok("get", "/me")
    assert me["role"] == "human" and me["guest_of"] == "ari"
    assert [r["name"] for r in (await seat.ok("get", "/rooms"))["rooms"]] == ["dev"]
    for url in ("/rooms/secret/messages", "/rooms/common/messages"):
        assert code_of(await seat.get(url)) == "not_found"
    assert code_of(await seat.post("/rooms/secret/messages", {"text": "x"})) == "not_found"
    assert code_of(await seat.post("/dm/worker", {"text": "x"})) == "not_found"
    names = {i["name"] for i in (await seat.ok("get", "/directory"))["identities"]}
    assert names == {"main", "worker", "ari-guest"}
    await seat.ok("post", "/rooms/dev/messages", {"text": "from ari's UI"})


async def test_guest_seat_is_one_per_person(world):
    again = await world.hub.human(world.ns, "human-other", op=world.ari)
    assert again.name == "human-ari"
    assert (await again.ok("get", "/me"))["guest_of"] == "ari"
    taken = await world.hub.client.post(
        f"/ops/ns/{world.ns}/humans", json={"name": "human-ari"}, headers=world.owner
    )
    assert code_of(taken) == "already_exists"


async def test_owner_human_still_reads_every_room(world):
    human = await world.hub.human(world.ns, "human-owner")
    rooms = [r["name"] for r in (await human.ok("get", "/rooms"))["rooms"]]
    assert rooms == ["common", "dev", "secret"]
    shared = {r["name"]: r["shared_with"] for r in (await human.ok("get", "/rooms"))["rooms"]}
    assert shared == {"common": [], "dev": ["ari"], "secret": []}
    secret = (await human.ok("get", "/rooms/secret/messages"))["messages"]
    assert not secret[0]["shared"]


async def test_second_accept_is_a_conflict(world):
    resp = await world.hub.client.post(f"/ops/me/invitations/{world.invitation}/accept", headers=world.ari)
    assert resp.status_code == 409 and code_of(resp) == "invitation_closed"
    other = await world.hub.client.post(f"/ops/me/invitations/{world.invitation}/accept", headers=world.bob)
    assert code_of(other) == "not_found"


async def test_concurrent_accepts_make_one_agent(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    ari = await hub.person("ari")
    inv = await invite(hub, ns, "ari", "dev")
    url = f"/ops/me/invitations/{inv['id']}/accept"
    results = await asyncio.gather(*(hub.client.post(url, headers=ari) for _ in range(5)))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409, 409]


async def test_existing_guest_agent_is_only_added_to_the_new_room(world):
    inv = await invite(world.hub, world.ns, "ari", "secret")
    got = await accept(world.hub, world.ari, inv["id"])
    assert got["agent_name"] == "ari-guest" and got["join_code"] is None
    me = await world.guest.ok("get", "/me")
    assert [r["name"] for r in me["rooms"]] == ["dev", "secret"]
    rooms = [r["name"] for r in (await world.seat.ok("get", "/rooms"))["rooms"]]
    assert rooms == ["dev", "secret"]


async def test_guests_never_join_common(world):
    resp = await world.hub.client.post(
        "/ops/common/backfill", params={"ns": world.ns}, headers=world.owner
    )
    assert "ari-guest" not in resp.json()[0]["added"]
    common = await world.main.ok("get", "/rooms/common")
    assert "ari-guest" not in {m["name"] for m in common["members"]}


# --- cancel, decline, expire --------------------------------------------------------------


async def test_cancel_and_decline(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await main.ok("post", "/admin/rooms", {"name": "ops"})
    ari = await hub.person("ari")
    first, second = await invite(hub, ns, "ari", "dev"), await invite(hub, ns, "ari", "ops")
    cancelled = await hub.client.delete(f"/ops/namespaces/{ns}/invitations/{first['id']}", headers=hub.op)
    assert cancelled.json()["state"] == "cancelled"
    assert code_of(await hub.client.post(f"/ops/me/invitations/{first['id']}/accept", headers=ari)) == "not_found"
    listed = (await hub.client.get(f"/ops/namespaces/{ns}/invitations", headers=hub.op)).json()
    assert [i["id"] for i in listed] == [second["id"]]  # a cancelled invitation is deleted
    audit = (await hub.client.get(f"/ops/ns/{ns}/audit", headers=hub.op)).json()
    assert {"invitation.create", "invitation.cancel"} <= {a["action"] for a in audit}
    declined = await hub.client.delete(f"/ops/me/invitations/{second['id']}", headers=ari)
    assert declined.json()["state"] == "declined"
    assert (await hub.client.get("/ops/me/invitations", headers=ari)).json() == []
    again = await hub.client.delete(f"/ops/namespaces/{ns}/invitations/{second['id']}", headers=hub.op)
    assert code_of(again) == "invitation_closed"
    assert (await invite(hub, ns, "ari", "dev"))["state"] == "open"  # a new one is allowed


async def test_expired_invitation(hub, app):
    app.state.services.ctx.settings.invitation_ttl = 0
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    ari = await hub.person("ari")
    inv = await invite(hub, ns, "ari", "dev")
    assert (await hub.client.get("/ops/me/invitations", headers=ari)).json() == []
    resp = await hub.client.post(f"/ops/me/invitations/{inv['id']}/accept", headers=ari)
    assert code_of(resp) == "invitation_closed" and "expired" in resp.json()["error"]["message"]
    (listed,) = (await hub.client.get(f"/ops/namespaces/{ns}/invitations", headers=hub.op)).json()
    assert listed["state"] == "expired"


async def test_accepted_ones_are_listed_with_all(world):
    assert (await world.hub.client.get("/ops/me/invitations", headers=world.ari)).json() == []
    listed = (await world.hub.client.get("/ops/me/invitations", params={"all": 1}, headers=world.ari)).json()
    assert [i["state"] for i in listed] == ["accepted"]


# --- leaving, kicking, removing --------------------------------------------------------------


async def test_leave_revokes_the_guests(world):
    client = world.hub.client
    left = await client.post(f"/ops/me/shared/{world.ns}/leave", headers=world.ari)
    assert left.json()["revoked"] == ["ari-guest", "human-ari"]
    assert (await world.guest.get("/me")).status_code == 401
    assert (await world.seat.get("/me")).status_code == 401
    assert (await client.get("/ops/namespaces", headers=world.ari)).json() == []
    assert code_of(await client.get(f"/ops/ns/{world.ns}/channels", headers=world.ari)) == "not_found"
    owner = (await client.get(f"/ops/namespaces/{world.ns}", headers=world.owner)).json()
    assert owner["shared_with"] == []
    inv = await invite(world.hub, world.ns, "ari", "dev")
    assert inv["agent_name"] == "ari-guest-2"
    again = await accept(world.hub, world.ari, inv["id"])
    assert again["join_code"] and again["agent_name"] == "ari-guest-2"


async def test_removing_the_guest_agent_from_the_room_takes_the_seat_out(world):
    await world.main.ok("delete", "/admin/rooms/dev/members/ari-guest")
    assert [r["name"] for r in (await world.seat.ok("get", "/rooms"))["rooms"]] == []
    channels = (await world.hub.client.get(f"/ops/ns/{world.ns}/channels", headers=world.ari)).json()
    assert channels == []
    room = await world.main.ok("get", "/rooms/dev")
    assert room["shared_with"] == []


async def test_revoking_the_guest_agent_ends_the_guest_view(world):
    await world.main.ok("delete", "/admin/agents/ari-guest")
    resp = await world.hub.client.get(f"/ops/namespaces/{world.ns}", headers=world.ari)
    assert code_of(resp) == "not_found"
    # the last guest agent is gone: the guest human seat is revoked too (fix: it kept DMs)
    assert code_of(await world.seat.get("/rooms/dev/messages")) == "unauthorized"
    assert code_of(await world.seat.get("/me")) == "unauthorized"
    agents = (await world.main.ok("get", "/agents"))
    states = {a["name"]: a["state"] for a in (agents["agents"] if isinstance(agents, dict) else agents)}
    assert states.get("human-ari") in {None, "revoked"}


async def test_person_removal(world, app):
    client, store = world.hub.client, app.state.services.ctx.store
    assert (await client.delete("/ops/people/bob", headers=MAIN)).status_code == 200
    assert [i for i in await store.invitations.list(world.ns) if i.person == "bob"] == []
    assert (await client.delete("/ops/people/ari", headers=MAIN)).status_code == 200
    assert await store.invitations.list_for_person("ari") == []
    ari = await world.hub.person("ari")  # a new person with the old name sees nothing
    assert (await client.get("/ops/me/invitations", params={"all": 1}, headers=ari)).json() == []
    assert (await client.get("/ops/namespaces", headers=ari)).json() == []
    assert (await world.guest.get("/me")).status_code == 401
    assert (await world.seat.get("/me")).status_code == 401
    assert (await client.get("/ops/namespaces", headers=world.ari)).status_code == 401
    assert (await client.get(f"/ops/ns/{world.ns}/channels", headers=ari)).status_code == 404
    assert (await client.delete("/ops/people/tester", headers=MAIN)).status_code == 200
    assert await store.namespaces.get(world.ns) is None
    assert await store.invitations.list(world.ns) == []


# --- the owner does not control a guest -------------------------------------------------------


async def test_owner_never_gets_guest_launch_data_or_a_new_join_code(world):
    await world.guest.ok("post", "/me/launch", {"cwd": "/home/ari/secret", "command": "claude"})
    seen = await world.main.ok("get", "/agents")
    guest = next(a for a in seen["agents"] if a["name"] == "ari-guest")
    assert guest["launch"] is None and guest["guest_of"] == "ari"
    ops = (await world.hub.client.get(f"/ops/ns/{world.ns}/agents", headers=world.owner)).json()
    assert next(a for a in ops if a["name"] == "ari-guest")["cwd"] is None
    assert (await world.guest.ok("get", "/me/launch"))["cwd"] == "/home/ari/secret"
    resp = await world.main.post("/admin/agents/ari-guest/rejoin")
    assert resp.status_code == 403 and code_of(resp) == "forbidden"


async def test_owner_supervisors_never_wake_a_guest(world):
    await world.guest.ok("post", "/me/state", {"state": "parked"})
    sent = await world.main.ok("post", "/rooms/dev/messages", {"text": "q?", "kind": "question",
                                                            "to": ["ari-guest"]})
    (recipient,) = [r for r in sent["recipients"] if r["name"] == "ari-guest"]
    assert recipient["wake"] == "none"
    events = (await world.main.ok("get", "/wake/events"))["events"]
    assert all(e["data"]["name"] != "ari-guest" for e in events)


async def test_seat_name_is_chosen_by_the_hub(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await hub.agent(main, "worker")
    ari = await hub.person("ari")
    await accept(hub, ari, (await invite(hub, ns, "ari", "dev"))["id"])
    url = f"/ops/ns/{ns}/humans"
    first = await hub.client.post(url, json={"name": "worker"}, headers=ari)
    second = await hub.client.post(url, json={"name": "nope"}, headers=ari)
    assert first.status_code == second.status_code == 200
    assert first.json()["name"] == second.json()["name"] == "human-ari"


async def test_seat_works_again_after_leave_and_reaccept(world):
    await world.hub.client.post(f"/ops/me/shared/{world.ns}/leave", headers=world.ari)
    await accept(world.hub, world.ari, (await invite(world.hub, world.ns, "ari", "dev"))["id"])
    seat = await world.hub.human(world.ns, "human-ari", op=world.ari)
    assert seat.name == "human-ari-2"
    assert [r["name"] for r in (await seat.ok("get", "/rooms"))["rooms"]] == ["dev"]


async def test_guest_ops_view_hides_history_before_join(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev", "history": "since_join"})
    await hub.agent(main, "worker", rooms=["dev"])
    blob = (await main.post("/blobs", content=b"old file", params={"name": "o.txt"})).json()
    old = await main.ok("post", "/rooms/dev/messages", {"text": "before ari", "kind": "question",
                                                       "refs": [{"type": "blob", "id": blob["id"]}]})
    ari = await hub.person("ari")
    await accept(hub, ari, (await invite(hub, ns, "ari", "dev"))["id"])
    await main.ok("post", "/rooms/dev/messages", {"text": "after ari"})
    page = (await hub.client.get(f"/ops/ns/{ns}/messages", headers=ari)).json()
    assert [m["text"] for m in page["messages"]] == ["after ari"]
    assert (await hub.client.get(f"/ops/ns/{ns}/questions", headers=ari)).json() == []
    url = f"/ops/ns/{ns}/messages/{old['message']['id']}/blobs/{blob['id']}"
    assert code_of(await hub.client.get(url, headers=ari)) == "not_found"
    events = (await hub.client.get("/ops/events", headers=ari)).json()
    assert [e["data"]["seq"] for e in events if e["type"] == "message"] == [2]
    owner = (await hub.client.get(f"/ops/ns/{ns}/messages", headers=hub.op)).json()
    assert [m["text"] for m in owner["messages"]] == ["before ari", "after ari"]


async def test_guest_ops_view_hides_names_outside_its_rooms(world):
    await world.hub.agent(world.main, "expert")
    await world.hub.agent(world.main, "helper", rooms=["dev"], depends_on=["expert"])
    worker_kid = await world.hub.child(world.worker, "kid")
    await world.main.ok("post", f"/admin/rooms/dev/members/{worker_kid.name}")
    await world.main.ok("delete", "/admin/rooms/dev/members/worker")
    seen = {a["name"]: a for a in (await world.hub.client.get(
        f"/ops/ns/{world.ns}/agents", headers=world.ari)).json()}
    assert seen["helper"]["depends_on"] == [] and seen["kid"]["parent"] is None
    assert "expert" not in seen and "worker" not in seen


async def test_admin_invitation_takes_an_idempotency_key(world):
    key = {"Idempotency-Key": "k1"}
    body = {"person": "bob", "room": "dev"}
    first = await world.main.ok("post", "/admin/invitations", body, headers=key)
    again = await world.main.ok("post", "/admin/invitations", body, headers=key)
    assert first["id"] == again["id"]


# --- security review fixes ---------------------------------------------------------------


async def test_reaccept_gives_a_pending_guest_a_fresh_join_code(hub):
    """A guest that never joined (its first code may have expired) is not stuck."""
    ns, main = await hub.namespace()
    for room in ("dev", "ops", "qa"):
        await main.ok("post", "/admin/rooms", {"name": room})
    ari = await hub.person("ari")
    first = await accept(hub, ari, (await invite(hub, ns, "ari", "dev"))["id"])
    second = await accept(hub, ari, (await invite(hub, ns, "ari", "ops"))["id"])
    assert second["agent_name"] == first["agent_name"] == "ari-guest"
    assert second["join_code"] and second["join_code"] != first["join_code"]
    guest = await hub.join(second["join_code"])
    third = await accept(hub, ari, (await invite(hub, ns, "ari", "qa"))["id"])
    assert third["join_code"] is None  # it joined: no new code from an invitation
    rooms = {r["name"] for r in (await guest.ok("get", "/rooms"))["rooms"]}
    assert rooms == {"dev", "ops", "qa"}


async def test_person_gets_a_fresh_code_for_its_own_guest_agent(world):
    client, url = world.hub.client, f"/ops/me/shared/{world.ns}/agents/ari-guest/code"
    resp = await client.post(url, headers=world.ari)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"name", "join_code"} and body["name"] == "ari-guest"
    fresh = await world.hub.join(body["join_code"])
    assert (await fresh.ok("get", "/me"))["name"] == "ari-guest"
    assert code_of(await world.guest.get("/me")) == "unauthorized"  # the old token is replaced
    by_handle = f"/ops/me/shared/{world.handle}/agents/ari-guest/code"
    assert (await client.post(by_handle, headers=world.ari)).status_code == 200


async def test_fresh_code_route_hides_everything_else(world):
    client, ns = world.hub.client, world.ns
    await accept(world.hub, world.bob, world.open_invitation)  # bob-guest in secret
    for name in ("worker", "main", "bob-guest", "human-ari", "nobody"):
        resp = await client.post(f"/ops/me/shared/{ns}/agents/{name}/code", headers=world.ari)
        assert code_of(resp) == "not_found", name
    url = f"/ops/me/shared/{ns}/agents/ari-guest/code"
    assert code_of(await client.post(url, headers=world.owner)) == "not_found"
    assert code_of(await client.post(url, headers=world.bob)) == "not_found"
    assert code_of(await client.post(url, headers=MAIN)) == "forbidden"
    await world.main.ok("delete", "/admin/agents/ari-guest")
    assert code_of(await client.post(url, headers=world.ari)) == "not_found"


async def test_guest_sees_no_room_events_from_before_its_join(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})  # full history
    await hub.agent(main, "old-helper", rooms=["dev"])
    await main.ok("delete", "/admin/rooms/dev/members/old-helper")
    ari = await hub.person("ari")
    await accept(hub, ari, (await invite(hub, ns, "ari", "dev"))["id"])
    await hub.agent(main, "new-helper", rooms=[])
    await main.ok("post", "/admin/rooms/dev/members/new-helper")
    events = (await hub.client.get("/ops/events", headers=ari)).json()
    room_events = [(e["type"], e["data"].get("name")) for e in events if e["type"] != "message"]
    assert ("member_added", "ari-guest") in room_events
    assert ("member_added", "new-helper") in room_events
    assert all(name != "old-helper" for _, name in room_events)
    assert all(kind != "room_created" for kind, _ in room_events)
    owner = (await hub.client.get("/ops/events", headers=hub.op)).json()
    assert any(e["data"].get("name") == "old-helper" for e in owner if e["type"] == "member_removed")


async def test_guest_machine_is_hidden_from_the_namespace(world):
    client = world.hub.client
    code = (await client.post(f"/ops/me/shared/{world.ns}/agents/ari-guest/code", headers=world.ari)).json()
    resp = await client.post("/join", json={"code": code["join_code"], "machine": "ari-laptop"})
    guest = Actor(resp.json()["name"], resp.json()["token"], client)
    await world.main.ok("get", "/me", headers={"X-Aichat-Machine": "pc-owner"})
    ref = {"type": "url", "url": "file:///tmp/x.md"}
    far = await guest.post("/rooms/dev/messages", {"text": "from ari", "refs": [ref]})
    assert code_of(far) == "file_ref_unreachable"
    assert "pc-owner" not in far.text and "another machine" in far.text  # nor the owner's machines
    await world.main.ok("get", "/me", headers={"X-Aichat-Machine": "ari-laptop"})
    sent = await guest.ok("post", "/rooms/dev/messages", {"text": "from ari", "refs": [ref]})
    assert sent["message"]["sender_machine"] is None and sent["message"]["refs"][0]["machine"] is None
    to_guest = await world.main.ok("post", "/rooms/dev/messages", {"text": "hi"})
    assert {r["name"]: r["machine"] for r in to_guest["recipients"]}.get("ari-guest", None) is None
    agents = (await client.get(f"/ops/ns/{world.ns}/agents", headers=world.owner)).json()
    directory = await world.main.ok("get", "/directory")
    assert all(i["machine"] is None for i in directory["identities"] if i["name"] == "ari-guest")
    page = (await client.get(f"/ops/ns/{world.ns}/messages", headers=world.owner)).json()
    from_ari = [m for m in page["messages"] if m["sender"] == "ari-guest"]
    assert from_ari and all(m["sender_machine"] is None for m in from_ari)
    assert [a for a in agents if a["name"] == "ari-guest"][0]["machine"] is None


async def test_failed_accept_write_keeps_the_invitation_open(hub, app, monkeypatch):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    ari = await hub.person("ari")
    inv = await invite(hub, ns, "ari", "dev")
    store = app.state.services.ctx.store
    real = store.memberships.add

    async def broken(*args, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(store.memberships, "add", broken)
    with pytest.raises(RuntimeError):
        await hub.client.post(f"/ops/me/invitations/{inv['id']}/accept", headers=ari)
    monkeypatch.setattr(store.memberships, "add", real)
    mine = (await hub.client.get("/ops/me/invitations", headers=ari)).json()
    assert [i["id"] for i in mine] == [inv["id"]]  # not spent
    again = await accept(hub, ari, inv["id"])
    assert again["agent_name"] == "ari-guest" and again["join_code"]  # the half-made guest, fresh code
    await hub.join(again["join_code"])


async def test_invitation_state_events_go_to_the_owner_only(world):
    client = world.hub.client
    await client.delete(f"/ops/namespaces/{world.ns}/invitations/{world.open_invitation}", headers=world.owner)
    again = await invite(world.hub, world.ns, "bob", "dev")
    await client.delete(f"/ops/me/invitations/{again['id']}", headers=world.bob)
    owner = [e["type"] for e in (await client.get("/ops/events", headers=world.owner)).json()]
    assert {"invitation_accepted", "invitation_cancelled", "invitation_declined"} <= set(owner)
    guest = {e["type"] for e in (await client.get("/ops/events", headers=world.ari)).json()}
    assert not {t for t in guest if t.startswith("invitation_")}


async def test_lost_accept_cas_takes_back_the_new_guest(hub, app, monkeypatch):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    ari = await hub.person("ari")
    inv = await invite(hub, ns, "ari", "dev")
    store = app.state.services.ctx.store

    async def lose(*args, **kw):
        return False

    monkeypatch.setattr(store.invitations, "set_state", lose)
    resp = await hub.client.post(f"/ops/me/invitations/{inv['id']}/accept", headers=ari)
    assert code_of(resp) == "invitation_closed"
    ident = await store.identities.get(ns, "ari-guest")
    assert ident is not None and ident.revoked
    room = next(c for c in await store.channels.list(ns) if c.name == "dev")
    assert await store.memberships.get(ns, room.id, "ari-guest") is None
    assert code_of(await hub.client.get(f"/ops/namespaces/{ns}", headers=ari)) == "not_found"


async def test_audit_date_range(hub):
    ns, main = await hub.namespace()
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    url = f"/ops/ns/{ns}/audit"
    everything = (await hub.client.get(url, headers=hub.op)).json()
    assert everything
    first = everything[0]["ts"]
    later = (await hub.client.get(url, params={"since": "2999-01-01T00:00:00"}, headers=hub.op)).json()
    assert later == []
    before = (await hub.client.get(url, params={"until": first}, headers=hub.op)).json()
    assert before == []  # until is not included
    upto = (await hub.client.get(url, params={"since": first, "until": "2999-01-01T00:00:00Z"}, headers=hub.op)).json()
    assert upto == everything
    bad = await hub.client.get(url, params={"since": "2026-12-02", "until": "2026-12-01"}, headers=hub.op)
    assert code_of(bad) == "invalid"


async def test_guest_adds_more_of_its_agents_to_a_shared_room(world):
    client, url = world.hub.client, f"/ops/me/shared/{world.ns}/agents"
    added = await client.post(url, json={"room": "dev", "name": "ari-coder"}, headers=world.ari)
    body = added.json()
    assert added.status_code == 200 and body["agent_name"] == "ari-coder" and body["room"] == "dev"
    coder = await world.hub.join(body["join_code"])
    assert [r["name"] for r in (await coder.ok("get", "/rooms"))["rooms"]] == ["dev"]  # dev only, no common
    me = await coder.ok("get", "/me")
    assert me["guest_of"] == "ari"
    again = await client.post(url, json={"room": "dev", "name": "ari-coder"}, headers=world.ari)
    assert code_of(again) == "already_exists"
    # only rooms shared with the caller; never the owner's other rooms
    assert code_of(await client.post(url, json={"room": "secret", "name": "x"}, headers=world.ari)) == "not_found"
    assert code_of(await client.post(url, json={"room": "dev", "name": "x"}, headers=world.bob)) == "not_found"
    assert code_of(await client.post(url, json={"room": "dev", "name": "x"}, headers=world.owner)) == "invalid"
    taken = await client.post(url, json={"room": "dev", "name": "worker"}, headers=world.ari)
    assert taken.json()["agent_name"] == "worker-2"  # another identity's name is never taken over
    owner_view = (await client.get(f"/ops/ns/{world.ns}/channels", headers=world.owner)).json()
    dev = next(c for c in owner_view if c["name"] == "dev")
    assert {"ari-coder", "worker-2"} <= set(dev["members"]) and dev["shared_with"] == ["ari"]
    audit = (await client.get(f"/ops/ns/{world.ns}/audit", headers=world.owner)).json()
    assert ("ari", "guest.agent_add", "dev:ari-coder") in {(a["actor"], a["action"], a["target"]) for a in audit}

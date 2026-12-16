"""Every /ops route against every kind of caller: owner, guest, stranger, main key.

``ROUTES`` lists every operator route. ``test_every_ops_route_is_in_the_table``
fails when a new /ops route is added without a row here.
"""

from dataclasses import dataclass

import pytest
from aichat_server.api.deps import require_operator
from aichat_server.api.routes_ops import router as ops_router
from aichat_server.config import Settings
from aichat_server.main import create_app
from conftest import MAIN, code_of
from sharing import World, build

OK, FORBIDDEN, NOT_FOUND = 200, 403, 404


@dataclass(frozen=True)
class Row:
    method: str
    path: str  # the route path as registered
    url: str  # the url to call: {ns}, {mid}, {bid}, {inv} are filled from the world
    guest: int  # what a guest person gets
    body: dict | None = None
    main: int = NOT_FOUND  # what the main key gets


# Routes that take a namespace. A stranger always gets the "namespace not found" body.
NS_ROWS = [
    Row("GET", "/ops/namespaces/{ns}", "/ops/namespaces/{ns}", OK),
    Row("PATCH", "/ops/namespaces/{ns}", "/ops/namespaces/{ns}", FORBIDDEN, {"title": "x"}),
    Row("DELETE", "/ops/namespaces/{ns}", "/ops/namespaces/{ns}", FORBIDDEN),
    Row("POST", "/ops/namespaces/{ns}/invitations", "/ops/namespaces/{ns}/invitations", FORBIDDEN,
        {"person": "bob", "room": "dev"}),
    Row("GET", "/ops/namespaces/{ns}/invitations", "/ops/namespaces/{ns}/invitations", FORBIDDEN),
    Row("DELETE", "/ops/namespaces/{ns}/invitations/{inv_id}", "/ops/namespaces/{ns}/invitations/{inv}",
        FORBIDDEN),
    Row("GET", "/ops/ns/{ns}/agents", "/ops/ns/{ns}/agents", OK),
    Row("GET", "/ops/ns/{ns}/channels", "/ops/ns/{ns}/channels", OK),
    Row("GET", "/ops/ns/{ns}/messages", "/ops/ns/{ns}/messages", OK),
    Row("GET", "/ops/ns/{ns}/messages/{message_id}/blobs/{blob_id}",
        "/ops/ns/{ns}/messages/{mid}/blobs/{bid}", NOT_FOUND),  # the file is in a private room
    Row("DELETE", "/ops/ns/{ns}/blobs/{blob_id}", "/ops/ns/{ns}/blobs/{bid}", NOT_FOUND),
    Row("GET", "/ops/ns/{ns}/questions", "/ops/ns/{ns}/questions", OK),
    Row("GET", "/ops/ns/{ns}/pointers", "/ops/ns/{ns}/pointers", NOT_FOUND),
    Row("GET", "/ops/ns/{ns}/audit", "/ops/ns/{ns}/audit", NOT_FOUND),
    Row("POST", "/ops/ns/{ns}/humans", "/ops/ns/{ns}/humans", OK, {"name": "human-x"}),
    Row("POST", "/ops/ns/{ns}/rooms", "/ops/ns/{ns}/rooms", FORBIDDEN, {"name": "x2"}),
    Row("PATCH", "/ops/ns/{ns}/rooms/{room}", "/ops/ns/{ns}/rooms/secret", FORBIDDEN, {"name": "x3"}),
    Row("DELETE", "/ops/ns/{ns}/rooms/{room}", "/ops/ns/{ns}/rooms/secret", FORBIDDEN),
    Row("GET", "/ops/rooms", "/ops/rooms?ns={ns}", NOT_FOUND),
    Row("GET", "/ops/agents", "/ops/agents?ns={ns}", NOT_FOUND),
    Row("POST", "/ops/common/backfill", "/ops/common/backfill?ns={ns}", FORBIDDEN),
    Row("POST", "/ops/me/shared/{ns}/leave", "/ops/me/shared/{ns}/leave", OK, main=FORBIDDEN),
    Row("POST", "/ops/me/shared/{ns}/agents/{name}/code", "/ops/me/shared/{ns}/agents/ari-guest/code",
        OK, main=FORBIDDEN),
]

# Routes without a namespace in the path, each covered by the tests named here.
OTHER_ROUTES = {
    ("POST", "/ops/namespaces"): "test_people.py::test_main_key_owns_nothing",
    ("GET", "/ops/namespaces"): "test_listings_show_only_what_the_caller_may_see",
    ("GET", "/ops/whoami"): "test_people.py::test_whoami",
    ("GET", "/ops/attachments"): "test_attachments.py::test_page_lists_what_the_caller_sees",
    ("GET", "/ops/people"): "test_people.py::test_main_key_adds_and_lists_people",
    ("POST", "/ops/people"): "test_people.py::test_only_the_main_key_adds_or_removes_people",
    ("DELETE", "/ops/people/{name}"): "test_invitations.py::test_person_removal",
    ("POST", "/ops/me/shared/{ns}/agents"): "test_invitations.py::test_guest_adds_more_of_its_agents_to_a_shared_room",
    ("GET", "/ops/audit"): "test_people.py::test_audit_role_reads_the_people_log_and_is_independent_of_admin",
    ("PATCH", "/ops/people/{name}"): "test_people.py::test_admin_person_manages_people",
    ("POST", "/ops/people/{name}/roles"): "test_people.py::test_only_the_main_key_grants_admin",
    ("POST", "/ops/people/{name}/reset"): "test_people.py::test_main_key_resets_keys_namespaces_stay",
    ("GET", "/ops/me/keys"): "test_people.py::test_own_keys_add_list_remove",
    ("POST", "/ops/me/keys"): "test_people.py::test_own_keys_add_list_remove",
    ("DELETE", "/ops/me/keys/{name}"): "test_people.py::test_own_keys_add_list_remove",
    ("GET", "/ops/me/invitations"): "test_invitations.py",
    ("POST", "/ops/me/invitations/{inv_id}/accept"): "test_invitations.py",
    ("DELETE", "/ops/me/invitations/{inv_id}"): "test_invitations.py",
    ("GET", "/ops/events"): "test_events_show_only_what_the_caller_may_see",
    ("GET", "/ops/stream"): "test_stream_filters_events",
}


def _routes() -> set[tuple[str, str]]:
    """Every /ops route the app serves, from its OpenAPI schema (all routers)."""
    paths = create_app(Settings(store="memory", operator_key="x")).openapi()["paths"]
    return {
        (method.upper(), path)
        for path, ops in paths.items() if path.startswith("/ops")
        for method in ops
    }


def test_every_ops_route_is_in_the_table():
    listed = {(r.method, r.path) for r in NS_ROWS} | set(OTHER_ROUTES)
    assert _routes() == listed, "add the new /ops route to ROUTES in test_privacy.py"


def test_every_ops_route_needs_an_operator_key():
    """All /ops routes live in routes_ops, whose router requires the operator key."""
    ops_routes = {(m, r.path) for r in ops_router.routes for m in r.methods if m != "HEAD"}
    assert _routes() == ops_routes
    assert any(d.dependency is require_operator for d in ops_router.dependencies)


@pytest.fixture
async def world(hub) -> World:
    return await build(hub)


def _url(row: Row, w: World, ns: str) -> str:
    return row.url.format(ns=ns, mid=w.secret_mid, bid=w.secret_bid, inv=w.open_invitation)


async def _call(w: World, row: Row, headers: dict, ns: str | None = None):
    url = _url(row, w, ns or w.ns)
    return await w.hub.client.request(row.method, url, json=row.body, headers=headers)


@pytest.mark.parametrize("row", NS_ROWS, ids=lambda r: f"{r.method} {r.url}")
async def test_ops_route(world, row):
    missing = await _call(world, row, world.bob, ns="no-such-namespace")
    assert missing.status_code == NOT_FOUND
    for ref in (world.ns, world.handle):
        stranger = await _call(world, row, world.bob, ns=ref)
        assert stranger.status_code == NOT_FOUND and stranger.json() == missing.json()
    main = await _call(world, row, MAIN)
    assert main.status_code == row.main, main.text
    guest = await _call(world, row, world.ari)
    assert guest.status_code == row.guest, guest.text
    if row.path.endswith("/leave"):
        assert code_of(await _call(world, row, world.owner)) == "invalid"
        return
    if row.path.endswith("/code"):  # only the guest's own person gets a code
        assert code_of(await _call(world, row, world.owner)) == "not_found"
        return
    owner = await _call(world, row, world.owner)
    assert owner.status_code == OK, owner.text


async def test_legacy_unowned_namespace_is_hidden_from_everyone(world, app):
    store = app.state.services.ctx.store
    namespace = await store.namespaces.get(world.ns)
    await store.namespaces.replace(type(namespace)(**{**_fields(namespace), "owner": ""}))
    for who in (world.owner, world.ari, world.bob, MAIN):
        assert (await world.hub.client.get(f"/ops/namespaces/{world.ns}", headers=who)).status_code == 404
        assert (await world.hub.client.get("/ops/namespaces", headers=who)).json() == []


def _fields(obj) -> dict:
    return {f: getattr(obj, f) for f in obj.__dataclass_fields__}


# --- what each view shows --------------------------------------------------------------


async def test_listings_show_only_what_the_caller_may_see(world):
    client = world.hub.client
    (mine,) = (await client.get("/ops/namespaces", headers=world.owner)).json()
    assert mine["owner"] == "tester" and mine["shared_with"] == ["ari"] and not mine["shared"]
    (shared,) = (await client.get("/ops/namespaces", headers=world.ari)).json()
    assert shared["shared"] and shared["owner"] == "tester" and shared["shared_rooms"] == ["dev"]
    assert shared["tags"] == [] and shared["messages"] == 0 and shared["identities"] == 0
    assert (await client.get("/ops/namespaces", headers=world.bob)).json() == []
    for url in ("/ops/rooms", "/ops/agents"):
        assert (await client.get(url, headers=world.ari)).json() == []
        assert (await client.get(url, headers=world.bob)).json() == []
        assert {r["ns"] for r in (await client.get(url, headers=world.owner)).json()} == {world.ns}
    assert (await client.post("/ops/common/backfill", headers=world.ari)).json() == []


async def test_guest_sees_only_shared_rooms(world):
    client, url = world.hub.client, f"/ops/ns/{world.ns}"
    channels = (await client.get(f"{url}/channels", headers=world.ari)).json()
    assert [(c["name"], c["shared_with"], c["owner"]) for c in channels] == [("dev", ["ari"], "tester")]
    owner_view = {c["name"]: c for c in (await client.get(f"{url}/channels", headers=world.owner)).json()}
    assert owner_view["dev"]["shared_with"] == ["ari"] and owner_view["secret"]["shared_with"] == []
    assert owner_view["dev"]["owner"] == ""
    page = (await client.get(f"{url}/messages", headers=world.ari)).json()
    assert [m["text"] for m in page["messages"]] == ["shared hello"]
    assert all(m["shared"] for m in page["messages"])
    secret_id = owner_view["secret"]["id"]
    hidden = await client.get(f"{url}/messages", params={"channel_id": secret_id}, headers=world.ari)
    missing = await client.get(f"{url}/messages", params={"channel_id": "nope"}, headers=world.ari)
    assert hidden.status_code == 404 and hidden.json() == missing.json()
    owner_texts = [m["text"] for m in (await client.get(f"{url}/messages", headers=world.owner)).json()["messages"]]
    assert {"private plan", "dm only", "shared hello"} <= set(owner_texts)


async def test_guest_sees_only_room_peers_without_launch_data(world):
    client, url = world.hub.client, f"/ops/ns/{world.ns}/agents"
    await world.hub.agent(world.main, "loner")
    await world.hub.client.post(
        "/ops/ns/" + world.ns + "/humans", json={"name": "human-own"}, headers=world.owner
    )
    seen = {a["name"]: a for a in (await client.get(url, headers=world.ari)).json()}
    assert set(seen) == {"main", "worker", "ari-guest", "human-ari"}
    assert all(a["cwd"] is None and a["command"] is None for a in seen.values())
    assert seen["ari-guest"]["guest_of"] == "ari"


async def test_guest_downloads_files_of_shared_rooms_only(world):
    blob = (await world.main.post("/blobs", content=b"for all", params={"name": "a.txt"})).json()
    ref = [{"type": "blob", "id": blob["id"]}]
    sent = await world.main.ok("post", "/rooms/dev/messages", {"text": "f", "refs": ref})
    url = f"/ops/ns/{world.ns}/messages/{sent['message']['id']}/blobs/{blob['id']}"
    assert (await world.hub.client.get(url, headers=world.ari)).content == b"for all"


# --- events ----------------------------------------------------------------------------


async def test_events_show_only_what_the_caller_may_see(world):
    client = world.hub.client
    await world.main.ok("post", "/rooms/secret/messages", {"text": "later private"})
    await world.main.ok("post", "/rooms/dev/messages", {"text": "later shared"})
    owner = (await client.get("/ops/events", headers=world.owner)).json()
    guest = (await client.get("/ops/events", headers=world.ari)).json()
    assert {e["ns"] for e in owner} == {world.ns}
    assert {e["type"] for e in guest} <= {"message", "room_created", "member_added", "member_removed"}
    dev_id = next(e["data"]["channel_id"] for e in guest if e["type"] == "message")
    assert all(e["data"].get("channel_id", dev_id) == dev_id for e in guest)
    assert all(e["data"].get("room", "dev") == "dev" for e in guest)
    assert len([e for e in guest if e["type"] == "message"]) == 2
    assert (await client.get("/ops/events", headers=world.bob)).json() == []
    assert (await client.get("/ops/events", headers=MAIN)).json() == []


async def test_events_cursor_moves_past_hidden_events(world, app):
    ops = app.state.services.ops
    bob = await app.state.services.people.authenticate(world.bob["X-Operator-Key"])
    found, last = await ops.ops_events(bob, 0, limit=5)
    assert found == [] and last == (await app.state.services.ctx.store.events.list_all(0, 10_000))[-1].seq


async def test_namespace_deleted_event_goes_to_its_owner_only(world):
    client = world.hub.client
    await client.delete(f"/ops/namespaces/{world.ns}", headers=world.owner)
    owner = [e["type"] for e in (await client.get("/ops/events", headers=world.owner)).json()]
    assert owner == ["namespace_deleted"]
    for who in (world.ari, world.bob):
        assert (await client.get("/ops/events", headers=who)).json() == []


async def test_stream_filters_events(world, app):
    """The SSE fetch is the same filtered scan as /ops/events, and it re-checks the key."""
    services = app.state.services
    ari = await services.people.authenticate(world.ari["X-Operator-Key"])
    found, _ = await services.ops.ops_events(ari, 0)
    assert found and all(e.ns == world.ns for e in found)
    await world.hub.client.delete("/ops/people/ari", headers=MAIN)
    with pytest.raises(Exception) as err:
        await services.people.still_valid(ari)
    assert getattr(err.value, "code", None) == "unauthorized"

"""Namespace handle, tags and description (operator API only)."""

import re
from datetime import UTC, datetime

from aichat_server.config import Settings
from aichat_server.domain import Namespace
from aichat_server.main import create_app
from aichat_server.service.handles import ADJECTIVES, ANIMALS, NOUNS, THINGS, new_handle
from aichat_server.store.sqlite import SqliteStore
from conftest import OP_KEY, PERSON, code_of
from fastapi.testclient import TestClient

HANDLE_RE = re.compile(r"^[a-z]+-[a-z]+(-\d+)?$")


async def _create(hub, client, **body):
    return await client.post("/ops/namespaces", json={"admin_name": "main", **body}, headers=hub.op)


def _first(words):
    return words[0]


def test_word_lists_are_plain_and_unique():
    for words in (ADJECTIVES, ANIMALS, THINGS, NOUNS):
        assert len(words) == len(set(words)) >= 100
        assert all(re.fullmatch(r"[a-z]+", w) for w in words)


def test_new_handle_appends_a_number_on_a_clash():
    base = f"{ADJECTIVES[0]}-{NOUNS[0]}"
    assert new_handle(set(), _first) == base
    assert new_handle({base}, _first) == base + "-2"
    assert new_handle({base, base + "-2"}, _first) == base + "-3"


async def test_create_with_tags_and_description(hub, client):
    resp = await _create(
        hub, client, title="flex: design", tags=[" Neocloud-Flex ", "design", "design", ""],
        description="  Plan   the flex design. ",
    )
    made = resp.json()
    assert HANDLE_RE.fullmatch(made["handle"])
    got = (await client.get(f"/ops/namespaces/{made['ns_id']}", headers=hub.op)).json()
    assert got["handle"] == made["handle"]
    assert got["tags"] == ["neocloud-flex", "design"]
    assert got["description"] == "Plan the flex design."
    by_handle = (await client.get(f"/ops/namespaces/{made['handle']}", headers=hub.op)).json()
    assert by_handle["id"] == made["ns_id"]
    (listed,) = (await client.get("/ops/namespaces", headers=hub.op)).json()
    assert listed["handle"] == made["handle"] and listed["tags"] == got["tags"]


async def test_handles_are_unique(hub, client):
    handles = {(await _create(hub, client)).json()["handle"] for _ in range(30)}
    assert len(handles) == 30


async def test_bad_tags_and_description_are_rejected(hub, client):
    for body in (
        {"tags": ["has space"]},
        {"tags": ["x" * 33]},
        {"tags": [f"t{i}" for i in range(11)]},
        {"description": "x" * 201},
    ):
        assert code_of(await _create(hub, client, **body)) == "invalid", body
    assert (await client.get("/ops/namespaces", headers=hub.op)).json() == []


async def test_patch_by_handle(hub, client):
    made = (await _create(hub, client, title="old", tags=["a"], description="d")).json()
    url = f"/ops/namespaces/{made['handle']}"
    resp = await client.patch(url, json={"title": " new ", "handle": "x-y"}, headers=hub.op)
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert (got["title"], got["tags"], got["description"]) == ("new", ["a"], "d")
    assert got["handle"] == made["handle"]
    cleared = {"tags": ["B", "c"], "description": ""}
    got = (await client.patch(url, json=cleared, headers=hub.op)).json()
    assert (got["title"], got["tags"], got["description"]) == ("new", ["b", "c"], "")
    bad = await client.patch(url, json={"tags": ["no/slash"]}, headers=hub.op)
    assert code_of(bad) == "invalid"
    assert (await client.get(url, headers=hub.op)).json()["tags"] == ["b", "c"]
    missing = await client.patch("/ops/namespaces/no-such", json={"title": "x"}, headers=hub.op)
    assert code_of(missing) == "not_found"
    assert (await client.patch(url, json={"title": "x"})).status_code == 401


async def test_patch_emits_an_event_without_labels(hub, client):
    made = (await _create(hub, client)).json()
    body = {"title": "secret title", "description": "secret goal"}
    await client.patch(f"/ops/namespaces/{made['ns_id']}", json=body, headers=hub.op)
    events = (await client.get("/ops/events", headers=hub.op)).json()
    (updated,) = [e for e in events if e["type"] == "namespace_updated"]
    assert updated["ns"] == made["ns_id"]
    assert "secret" not in str(updated["data"])


async def test_ns_routes_and_delete_take_the_handle(hub, client):
    made = (await _create(hub, client)).json()
    handle = made["handle"]
    assert (await client.get(f"/ops/ns/{handle}/channels", headers=hub.op)).status_code == 200
    assert (await client.get(f"/ops/agents?ns={handle}", headers=hub.op)).status_code == 200
    resp = await client.delete(f"/ops/namespaces/{handle}", headers=hub.op)
    assert resp.json() == {"deleted": made["ns_id"]}
    assert code_of(await client.get(f"/ops/namespaces/{handle}", headers=hub.op)) == "not_found"


async def test_agents_never_see_tags_or_description(hub, client):
    made = (await _create(hub, client, tags=["secret-tag"], description="secret goal")).json()
    main = await hub.join(made["join_code"])
    me = await main.get("/me")
    assert "secret-tag" not in me.text and "secret goal" not in me.text
    assert made["handle"] not in me.text


async def test_old_namespaces_get_a_handle(app, client, hub):
    store = app.state.services.ctx.store
    old = Namespace(id="old-ns", created_at=datetime.now(UTC), title="old", owner=PERSON)
    await store.namespaces.add(old)
    assert await app.state.services.ops.assign_missing_handles() != []
    got = (await client.get("/ops/namespaces/old-ns", headers=hub.op)).json()
    assert HANDLE_RE.fullmatch(got["handle"])
    assert await app.state.services.ops.assign_missing_handles() == []
    again = (await client.get("/ops/namespaces/old-ns", headers=hub.op)).json()
    assert again["handle"] == got["handle"]


async def test_hub_start_assigns_missing_handles(tmp_path):
    path = str(tmp_path / "hub.db")
    store = SqliteStore(path)
    await store.namespaces.add(Namespace(id="old-ns", created_at=datetime.now(UTC)))
    await store.close()
    app = create_app(Settings(operator_key=OP_KEY, store="sqlite", db_path=path))
    with TestClient(app):
        pass
    again = SqliteStore(path)
    got = await again.namespaces.get("old-ns")
    await again.close()
    assert HANDLE_RE.fullmatch(got.handle)

"""Managing personal operator keys over /ops/operators (the web UI)."""

import logging

import httpx
import pytest
from aichat_server import operators
from aichat_server.config import Settings
from aichat_server.main import create_app
from conftest import OP_KEY, code_of

MAIN = {"X-Operator-Key": OP_KEY}


@pytest.fixture
def keys_file(tmp_path):
    return tmp_path / "operator_keys"


@pytest.fixture
async def client(keys_file):
    app = create_app(Settings(operator_key=OP_KEY, operator_keys_file=str(keys_file), store="memory"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://hub") as c:
        yield c


def _as(key: str) -> dict:
    return {"X-Operator-Key": key}


async def _add(client, name: str) -> str:
    resp = await client.post("/ops/operators", json={"name": name}, headers=MAIN)
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == name
    return resp.json()["key"]


async def _names(client, headers: dict) -> list[str]:
    resp = await client.get("/ops/operators", headers=headers)
    assert resp.status_code == 200, resp.text
    return [o["name"] for o in resp.json()]


async def test_main_key_adds_lists_and_removes(client, keys_file):
    key = await _add(client, "bob")
    assert key.startswith(operators.KEY_PREFIX)
    assert key not in keys_file.read_text()
    assert await _names(client, MAIN) == ["bob"]
    resp = await client.delete("/ops/operators/bob", headers=MAIN)
    assert resp.status_code == 200, resp.text
    assert await _names(client, MAIN) == []


async def test_personal_key_lists_but_cannot_add_or_remove(client):
    bob = await _add(client, "bob")
    assert await _names(client, _as(bob)) == ["bob"]
    resp = await client.post("/ops/operators", json={"name": "eve"}, headers=_as(bob))
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    resp = await client.delete("/ops/operators/bob", headers=_as(bob))
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    assert await _names(client, MAIN) == ["bob"]


async def test_revoked_key_stops_working_at_once(client):
    bob = await _add(client, "bob")
    assert (await client.get("/ops/namespaces", headers=_as(bob))).status_code == 200
    await client.delete("/ops/operators/bob", headers=MAIN)
    assert (await client.get("/ops/namespaces", headers=_as(bob))).status_code == 401


async def test_readd_gives_a_new_key_and_the_old_one_fails(client):
    old = await _add(client, "bob")
    await client.delete("/ops/operators/bob", headers=MAIN)
    new = await _add(client, "bob")
    assert (await client.get("/ops/namespaces", headers=_as(old))).status_code == 401
    assert (await client.get("/ops/namespaces", headers=_as(new))).status_code == 200


async def test_deleting_the_file_after_an_api_change_revokes_all(client, keys_file):
    bob = await _add(client, "bob")
    assert (await client.get("/ops/namespaces", headers=_as(bob))).status_code == 200
    keys_file.unlink()
    assert (await client.get("/ops/namespaces", headers=_as(bob))).status_code == 401


@pytest.mark.parametrize("name",["Bad Name", "", "-x", "main", "a" * 33])
async def test_bad_name_rejected(client, name):
    resp = await client.post("/ops/operators", json={"name": name}, headers=MAIN)
    assert resp.status_code == 422 and code_of(resp) == "invalid"


async def test_duplicate_and_missing(client):
    await _add(client, "bob")
    resp = await client.post("/ops/operators", json={"name": "bob"}, headers=MAIN)
    assert code_of(resp) == "already_exists"
    resp = await client.delete("/ops/operators/nobody", headers=MAIN)
    assert code_of(resp) == "not_found"


async def test_whoami(client):
    resp = await client.get("/ops/whoami", headers=MAIN)
    assert resp.json() == {"operator": "main", "main": True}
    bob = await _add(client, "bob")
    resp = await client.get("/ops/whoami", headers=_as(bob))
    assert resp.json() == {"operator": "bob", "main": False}
    assert (await client.get("/ops/whoami", headers=_as("wrong"))).status_code == 401


async def test_log_names_the_actor_not_the_key(client, caplog):
    caplog.set_level(logging.INFO, logger="aichat")
    key = await _add(client, "bob")
    await client.delete("/ops/operators/bob", headers=MAIN)
    assert "operator main added operator key for bob" in caplog.text
    assert "operator main revoked operator key of bob" in caplog.text
    assert key not in caplog.text
    assert OP_KEY not in caplog.text

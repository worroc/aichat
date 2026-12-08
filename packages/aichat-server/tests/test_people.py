"""People (operator accounts) and their keys: /ops/people, /ops/me/keys, /ops/whoami."""

import logging
from dataclasses import replace

import pytest
from aichat_protocol import models as wire
from aichat_server.security import OPERATOR_KEY_PREFIX
from conftest import MAIN, OP_KEY, code_of
from sharing import build


def _key(headers: dict) -> str:
    return headers["X-Operator-Key"]


async def test_main_key_adds_and_lists_people(hub, client):
    resp = await client.post("/ops/people", json={"name": "bob", "key_name": "laptop"}, headers=MAIN)
    body = resp.json()
    assert resp.status_code == 200 and body["name"] == "bob" and body["key_name"] == "laptop"
    assert body["key"].startswith(OPERATOR_KEY_PREFIX)
    bob = {"X-Operator-Key": body["key"]}
    for caller in (MAIN, bob, hub.op):
        names = [p["name"] for p in (await client.get("/ops/people", headers=caller)).json()]
        assert names == ["bob", "tester"]


async def test_only_the_main_key_adds_or_removes_people(hub, client):
    resp = await client.post("/ops/people", json={"name": "eve"}, headers=hub.op)
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    resp = await client.delete("/ops/people/tester", headers=hub.op)
    assert resp.status_code == 403 and code_of(resp) == "forbidden"


@pytest.mark.parametrize("name", ["Bad Name", "", "-x", "main", "a" * 33])
async def test_bad_person_name_rejected(client, name):
    resp = await client.post("/ops/people", json={"name": name}, headers=MAIN)
    assert resp.status_code == 422 and code_of(resp) == "invalid"


async def test_duplicate_and_missing_person(hub, client):
    resp = await client.post("/ops/people", json={"name": "tester"}, headers=MAIN)
    assert code_of(resp) == "already_exists"
    resp = await client.delete("/ops/people/nobody", headers=MAIN)
    assert code_of(resp) == "not_found"


async def test_removed_person_key_stops_at_once(hub, client):
    bob = await hub.person("bob")
    assert (await client.get("/ops/namespaces", headers=bob)).status_code == 200
    assert (await client.delete("/ops/people/bob", headers=MAIN)).status_code == 200
    assert (await client.get("/ops/namespaces", headers=bob)).status_code == 401


async def test_own_keys_add_list_remove(hub, client):
    resp = await client.post("/ops/me/keys", json={"name": "lx"}, headers=hub.op)
    lx = {"X-Operator-Key": resp.json()["key"]}
    assert resp.json()["name"] == "lx"
    keys = (await client.get("/ops/me/keys", headers=lx)).json()
    assert [k["name"] for k in keys] == ["default", "lx"] and "created_at" in keys[0]
    assert "key" not in keys[0]
    dup = await client.post("/ops/me/keys", json={"name": "lx"}, headers=hub.op)
    assert code_of(dup) == "already_exists"
    assert (await client.delete("/ops/me/keys/default", headers=lx)).status_code == 200
    assert (await client.get("/ops/namespaces", headers=hub.op)).status_code == 401
    last = await client.delete("/ops/me/keys/lx", headers=lx)
    assert last.status_code == 403 and code_of(last) == "forbidden"
    assert code_of(await client.delete("/ops/me/keys/nope", headers=lx)) == "not_found"


async def test_main_key_has_no_keys_and_cannot_add_one(client):
    for resp in (
        await client.get("/ops/me/keys", headers=MAIN),
        await client.post("/ops/me/keys", json={"name": "x"}, headers=MAIN),
    ):
        assert resp.status_code == 403 and code_of(resp) == "forbidden"


async def test_whoami(hub, client):
    resp = await client.get("/ops/whoami", headers=MAIN)
    assert resp.json() == {"operator": "main", "main": True, "person": None, "key": None, "admin": True, "audit": True}
    resp = await client.get("/ops/whoami", headers=hub.op)
    assert resp.json() == {"operator": "tester", "main": False, "person": "tester", "key": "default", "admin": False, "audit": False}
    assert (await client.get("/ops/whoami", headers={"X-Operator-Key": "wrong"})).status_code == 401
    assert (await client.get("/ops/whoami")).status_code == 401


async def test_keys_are_stored_only_as_hashes(hub, app):
    store = app.state.services.ctx.store
    (stored,) = await store.operator_keys.list_for("tester")
    assert stored.hash != _key(hub.op) and _key(hub.op) not in repr(stored)


async def test_log_names_the_actor_not_the_key(client, caplog):
    caplog.set_level(logging.INFO, logger="aichat")
    resp = await client.post("/ops/people", json={"name": "bob"}, headers=MAIN)
    key = resp.json()["key"]
    await client.delete("/ops/people/bob", headers=MAIN)
    assert "operator main added person bob" in caplog.text
    assert "operator main removed person bob" in caplog.text
    assert key not in caplog.text and OP_KEY not in caplog.text


async def test_main_key_owns_nothing(hub, client):
    resp = await client.post("/ops/namespaces", json={"admin_name": "main"}, headers=MAIN)
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    await hub.namespace()
    assert (await client.get("/ops/namespaces", headers=MAIN)).json() == []


async def test_person_removal_deletes_its_namespaces(hub, client, app):
    bob = await hub.person("bob")
    ns, _ = await hub.namespace(op=bob)
    await client.delete("/ops/people/bob", headers=MAIN)
    assert await app.state.services.ctx.store.namespaces.get(ns) is None


# --- security review fixes ---------------------------------------------------------------


async def test_operator_key_in_a_message_is_rejected_and_deleted(hub, client):
    """An operator key pasted into a (maybe shared) room is burned like an agent token."""
    ns, main = await hub.namespace()
    ari = await hub.person("ari")
    spare = (await client.post("/ops/me/keys", json={"name": "spare"}, headers=ari)).json()["key"]
    resp = await main.post("/rooms/common/messages", {"text": f"ari's key: {_key(ari)}"})
    assert code_of(resp) == "secret_in_text"
    assert code_of(await client.get("/ops/whoami", headers=ari)) == "unauthorized"
    assert (await client.get("/ops/whoami", headers={"X-Operator-Key": spare})).status_code == 200
    history = (await client.get(f"/ops/ns/{ns}/messages", headers=hub.op)).json()["messages"]
    assert all(_key(ari) not in m["text"] for m in history)
    audit = (await client.get(f"/ops/ns/{ns}/audit", headers=hub.op)).json()
    rows = audit if isinstance(audit, list) else audit.get("entries", audit.get("audit", []))
    assert any(r["action"] == "operator_key.leak_revoked" and r["target"] == "ari:default" for r in rows)


async def test_namespace_deleted_event_has_no_title(hub, client):
    ns = (await client.post(
        "/ops/namespaces", json={"admin_name": "main", "title": "private title"}, headers=hub.op
    )).json()["ns_id"]
    await client.delete(f"/ops/namespaces/{ns}", headers=hub.op)
    events = (await client.get("/ops/events", headers=hub.op)).json()
    deleted = [e for e in events if e["type"] == "namespace_deleted"]
    assert deleted and all("title" not in e["data"] for e in deleted)
    assert "private title" not in str(events)


async def test_recreated_person_inherits_nothing(hub, client, app):
    ari = await hub.person("ari")
    ns, main = await hub.namespace(op=ari)
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    gone, _ = await hub.namespace(op=ari)
    await client.delete(f"/ops/namespaces/{gone}", headers=ari)
    other, _ = await hub.namespace()
    invited = await client.post(f"/ops/namespaces/{other}/invitations",
                                json={"person": "ari", "room": "common"}, headers=hub.op)
    assert invited.status_code == 200, invited.text
    assert (await client.delete("/ops/people/ari", headers=MAIN)).status_code == 200
    again = await hub.person("ari")
    assert (await client.get("/ops/events", headers=again)).json() == []
    assert (await client.get("/ops/namespaces", headers=again)).json() == []
    assert (await client.get("/ops/me/invitations?all=1", headers=again)).json() == []
    assert [k["name"] for k in (await client.get("/ops/me/keys", headers=again)).json()] == ["default"]
    store = app.state.services.ctx.store
    assert [e for e in await store.events.list_all(0, 10_000) if e.ns is None] == []


async def test_removed_person_cannot_create_a_namespace(hub, app):
    services = app.state.services
    ari = await hub.person("ari")
    op = await services.people.authenticate(_key(ari))  # a request already past auth
    await services.people.remove("ari", "test")
    with pytest.raises(Exception) as err:
        await services.identity.create_namespace(op, wire.CreateNamespaceRequest(admin_name="main"))
    assert getattr(err.value, "code", None) == "unauthorized"
    assert await services.ctx.store.namespaces.list() == []


async def test_unfinished_removal_blocks_the_name_until_removed_again(hub, client, app):
    store = app.state.services.ctx.store
    ari = await hub.person("ari")
    ns, _ = await hub.namespace(op=ari)
    for key in await store.operator_keys.list_for("ari"):  # a removal that stopped half-way
        await store.operator_keys.delete("ari", key.name)
    await store.people.delete("ari")
    resp = await client.post("/ops/people", json={"name": "ari"}, headers=MAIN)
    assert code_of(resp) == "already_exists"
    assert (await client.delete("/ops/people/ari", headers=MAIN)).status_code == 200
    assert await store.namespaces.get(ns) is None
    assert code_of(await client.delete("/ops/people/ari", headers=MAIN)) == "not_found"
    await hub.person("ari")


@pytest.mark.parametrize("name", ["", "main"])
async def test_remove_of_a_non_person_name_touches_no_namespace(hub, app, name):
    """``""`` is the owner of legacy namespaces: removing it must not delete them."""
    services = app.state.services
    ns, _ = await hub.namespace()
    namespace = await services.ctx.store.namespaces.get(ns)
    await services.ctx.store.namespaces.replace(replace(namespace, owner=""))
    with pytest.raises(Exception) as err:
        await services.people.remove(name, "test")
    assert getattr(err.value, "code", None) == "invalid"
    assert await services.ctx.store.namespaces.get(ns) is not None


async def test_main_key_resets_keys_namespaces_stay(hub, client):
    ari = await hub.person("ari", "laptop")
    spare = (await client.post("/ops/me/keys", json={"name": "lx"}, headers=ari)).json()["key"]
    made = await client.post("/ops/namespaces", json={"admin_name": "main", "provider": "claude"}, headers=ari)
    ns = made.json()["ns_id"]
    assert code_of(await client.post("/ops/people/ari/reset", headers=ari)) == "forbidden"
    assert code_of(await client.post("/ops/people/nobody/reset", headers=MAIN)) == "not_found"
    resp = await client.post("/ops/people/ari/reset", json={"key_name": "new"}, headers=MAIN)
    body = resp.json()
    assert resp.status_code == 200 and body["name"] == "ari" and body["key_name"] == "new"
    for old in (ari, {"X-Operator-Key": spare}):
        assert (await client.get("/ops/whoami", headers=old)).status_code == 401
    fresh = {"X-Operator-Key": body["key"]}
    assert [k["name"] for k in (await client.get("/ops/me/keys", headers=fresh)).json()] == ["new"]
    assert [n["id"] for n in (await client.get("/ops/namespaces", headers=fresh)).json()] == [ns]
    audit = (await client.get(f"/ops/ns/{ns}/audit", headers=fresh)).json()
    assert any(a["action"] == "person.key_reset" and a["actor"] == "main" for a in audit)
    assert (await client.post("/ops/people/ari/reset", headers=MAIN)).json()["key_name"] == "default"


async def test_main_key_sees_namespace_counts_people_do_not(hub, client):
    ari = await hub.person("ari")
    for _ in range(2):
        await client.post("/ops/namespaces", json={"admin_name": "main", "provider": "claude"}, headers=ari)
    counts = {p["name"]: p["namespaces"] for p in (await client.get("/ops/people", headers=MAIN)).json()}
    assert counts["ari"] == 2
    for p in (await client.get("/ops/people", headers=ari)).json():
        assert p.get("namespaces") is None


async def test_main_key_has_its_own_audit(hub, client):
    ari = await hub.person("ari")
    made = await client.post("/ops/namespaces", json={"admin_name": "main", "provider": "claude"}, headers=ari)
    await client.post("/ops/people/ari/reset", headers=MAIN)
    await client.delete("/ops/people/ari", headers=MAIN)
    rows = (await client.get("/ops/audit", headers=MAIN)).json()
    got = [(r["actor"], r["action"], r["target"]) for r in rows if r["target"] == "ari"]
    assert got == [("main", "person.add", "ari"), ("main", "person.key_reset", "ari"), ("main", "person.remove", "ari")]
    assert rows[-1]["detail"] == "1 namespace(s) deleted"
    title = made.json()["title"]
    assert not title or all(title not in r["detail"] for r in rows)  # no namespace content
    assert all("aic_op_" not in r["detail"] for r in rows)  # never a key
    assert code_of(await client.get("/ops/audit", headers=hub.op)) == "forbidden"
    future = await client.get("/ops/audit", params={"since": "2999-01-01T00:00:00"}, headers=MAIN)
    assert future.json() == []
    assert code_of(await client.get("/ops/ns/hub/audit", headers=hub.op)) == "not_found"


# --- admin persons, display name, email, the agents' people list ---------------------------


async def _make_admin(client, name: str, on: bool = True, role: str = "admin") -> None:
    resp = await client.post(f"/ops/people/{name}/roles", json={role: on}, headers=MAIN)
    assert resp.status_code == 200 and resp.json()[role] is on


async def test_admin_person_manages_people(hub, client):
    await _make_admin(client, "tester")
    assert (await client.get("/ops/whoami", headers=hub.op)).json()["admin"] is True
    body = {"name": "toni", "display_name": "Antonio  Rossi", "email": "toni@example.com"}
    toni = (await client.post("/ops/people", json=body, headers=hub.op)).json()
    toni_key = {"X-Operator-Key": toni["key"]}
    await hub.namespace(op=toni_key)
    listed = {p["name"]: p for p in (await client.get("/ops/people", headers=hub.op)).json()}
    assert listed["toni"] == {
        "name": "toni", "display_name": "Antonio Rossi", "email": "toni@example.com", "admin": False,
        "audit": False, "namespaces": 1,
    }
    seen_by_toni = {p["name"]: p for p in (await client.get("/ops/people", headers=toni_key)).json()}
    assert seen_by_toni["toni"]["namespaces"] is None and seen_by_toni["toni"]["email"] == "toni@example.com"
    assert code_of(await client.patch("/ops/people/toni", json={}, headers=hub.op)) == "invalid"
    resp = await client.patch("/ops/people/toni", json={"email": ""}, headers=hub.op)
    assert resp.json()["email"] == "" and resp.json()["display_name"] == "Antonio Rossi"
    reset = await client.post("/ops/people/toni/reset", json={}, headers=hub.op)
    assert reset.status_code == 200 and (await client.get("/ops/whoami", headers=toni_key)).status_code == 401
    assert (await client.delete("/ops/people/toni", headers=hub.op)).status_code == 200
    audit = (await client.get("/ops/audit", headers=MAIN)).json()
    mine = [(r["actor"], r["action"]) for r in audit if r["target"] == "toni"]
    assert ("tester", "person.add") in mine and ("tester", "person.edit") in mine
    assert ("tester", "person.key_reset") in mine and ("tester", "person.remove") in mine
    assert all("example.com" not in r["detail"] for r in audit)


async def test_admin_resets_itself_but_never_removes_itself(hub, client):
    await _make_admin(client, "tester")
    ari = await hub.person("ari")
    await _make_admin(client, "ari")
    resp = await client.delete("/ops/people/tester", headers=hub.op)
    assert resp.status_code == 403 and code_of(resp) == "forbidden"
    resp = await client.post("/ops/people/tester/reset", json={"key_name": "new"}, headers=hub.op)
    assert resp.status_code == 200
    new = {"X-Operator-Key": resp.json()["key"]}
    assert (await client.get("/ops/whoami", headers=hub.op)).status_code == 401
    assert (await client.post("/ops/people/tester/reset", json={}, headers=ari)).status_code == 200
    assert (await client.get("/ops/whoami", headers=new)).status_code == 401


async def test_only_the_main_key_grants_admin(hub, client):
    ari = await hub.person("ari")
    await _make_admin(client, "tester")
    for caller in (hub.op, ari):
        resp = await client.post("/ops/people/ari/roles", json={"admin": True}, headers=caller)
        assert resp.status_code == 403 and code_of(resp) == "forbidden"
    resp = await client.post("/ops/people", json={"name": "eve"}, headers=ari)
    assert code_of(resp) == "forbidden"
    await _make_admin(client, "tester", on=False)  # takes effect on the next request
    resp = await client.post("/ops/people", json={"name": "eve"}, headers=hub.op)
    assert code_of(resp) == "forbidden"
    assert code_of(await client.post("/ops/people/nobody/roles", json={"admin": True}, headers=MAIN)) == "not_found"
    assert code_of(await client.post("/ops/people/ari/roles", json={}, headers=MAIN)) == "invalid"


async def test_audit_role_reads_the_people_log_and_is_independent_of_admin(hub, client):
    assert code_of(await client.get("/ops/audit", headers=hub.op)) == "forbidden"
    await _make_admin(client, "tester", role="audit")
    rows = (await client.get("/ops/audit", headers=hub.op)).json()
    assert ("main", "person.audit_grant", "tester") in [(r["actor"], r["action"], r["target"]) for r in rows]
    me = (await client.get("/ops/whoami", headers=hub.op)).json()
    assert me["audit"] is True and me["admin"] is False
    assert code_of(await client.post("/ops/people", json={"name": "eve"}, headers=hub.op)) == "forbidden"
    await _make_admin(client, "tester")  # admin on: audit stays
    await _make_admin(client, "tester", on=False, role="audit")
    assert code_of(await client.get("/ops/audit", headers=hub.op)) == "forbidden"
    assert (await client.post("/ops/people", json={"name": "eve"}, headers=hub.op)).status_code == 200
    resp = await client.post("/ops/people/tester/roles", json={"admin": True, "audit": False}, headers=MAIN)
    assert resp.json()["admin"] is True  # nothing changed: no new audit entries
    actions = [r["action"] for r in (await client.get("/ops/audit", headers=MAIN)).json()]
    assert actions.count("person.admin_grant") == 1 and actions.count("person.audit_revoke") == 1


async def test_a_new_person_is_never_an_admin(hub, client):
    await _make_admin(client, "tester")
    resp = await client.post("/ops/people", json={"name": "eve", "admin": True, "audit": True}, headers=hub.op)
    assert resp.status_code == 200
    eve = {p["name"]: p for p in (await client.get("/ops/people", headers=MAIN)).json()}["eve"]
    assert eve["admin"] is False and eve["audit"] is False


@pytest.mark.parametrize("body", [{"email": "no-at-sign"}, {"email": "a b@x.io"}, {"display_name": "x" * 65}])
async def test_bad_email_or_display_name(client, body):
    resp = await client.post("/ops/people", json={"name": "eve", **body}, headers=MAIN)
    assert resp.status_code == 422 and code_of(resp) == "invalid"


async def test_main_agent_lists_people(hub, client):
    await client.post("/ops/people", json={"name": "toni", "display_name": "Antonio Rossi"}, headers=MAIN)
    await client.post("/ops/people", json={"name": "ari", "email": "ari@example.com"}, headers=MAIN)
    _, main = await hub.namespace()
    everyone = await main.ok("get", "/admin/people")
    assert [p["name"] for p in everyone] == ["ari", "tester", "toni"]
    assert everyone[0].get("namespaces") is None
    for query, names in (("ROSSI", ["toni"]), ("example.com", ["ari"]), ("nobody", [])):
        found = await main.ok("get", "/admin/people", params={"q": query})
        assert [p["name"] for p in found] == names


async def test_only_the_main_agent_lists_people(hub):
    world = await build(hub)
    assert (await world.main.get("/admin/people")).status_code == 200
    for actor in (world.worker, world.guest, world.seat):
        resp = await actor.get("/admin/people")
        assert resp.status_code in {401, 403}, (actor.name, resp.text)


async def test_key_names_accept_any_case_and_are_stored_lowercase(hub, client):
    resp = await client.post("/ops/people", json={"name": "eve", "key_name": "Laptop"}, headers=MAIN)
    assert resp.json()["key_name"] == "laptop"
    eve = {"X-Operator-Key": resp.json()["key"]}
    assert (await client.get("/ops/whoami", headers=eve)).json()["key"] == "laptop"
    made = await client.post("/ops/me/keys", json={"name": "Work-PC"}, headers=eve)
    assert made.json()["name"] == "work-pc"
    assert code_of(await client.post("/ops/me/keys", json={"name": "WORK-pc"}, headers=eve)) == "already_exists"
    assert (await client.delete("/ops/me/keys/Work-PC", headers=eve)).status_code in {200, 204}
    reset = await client.post("/ops/people/eve/reset", json={"key_name": "New"}, headers=MAIN)
    assert reset.json()["key_name"] == "new"
    eve = {"X-Operator-Key": reset.json()["key"]}
    resp = await client.post("/ops/me/keys", json={"name": "Bad Name"}, headers=eve)
    assert code_of(resp) == "invalid"

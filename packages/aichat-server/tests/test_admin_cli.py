"""`aichat-server person ...` and `aichat-server namespace set-owner` (the migration commands)."""

import asyncio
import hashlib
from datetime import UTC, datetime

import httpx
import pytest
from aichat_server.config import Settings
from aichat_server.control import run
from aichat_server.domain import Namespace
from aichat_server.main import create_app
from aichat_server.store.sqlite import SqliteStore
from conftest import OP_KEY
from fastapi.testclient import TestClient


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "hub.db"
    monkeypatch.setenv("AICHAT_STORE", "sqlite")
    monkeypatch.setenv("AICHAT_DB_PATH", str(path))
    return path


def _ops(db, key: str, url: str) -> httpx.Response:
    """A call to a hub on the same db file (as the live hub would see the CLI's changes)."""
    app = create_app(Settings(operator_key=OP_KEY, store="sqlite", db_path=str(db)))
    with TestClient(app) as client:
        return client.get(url, headers={"X-Operator-Key": key})


async def _legacy_namespaces(db) -> None:
    store = SqliteStore(str(db))
    for ns_id in ("a", "b"):
        await store.namespaces.add(Namespace(id=ns_id, created_at=datetime.now(UTC), handle=f"h-{ns_id}"))
    await store.close()


def _key_from(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("aic_op_"))


def test_person_edit_and_roles(db, capsys):
    run(["person", "add", "toni", "--display-name", "Antonio Rossi", "--email", "toni@example.com"])
    key = _key_from(capsys.readouterr().out)
    run(["person", "edit", "toni", "--email", ""])
    assert "toni: Antonio Rossi <->" in capsys.readouterr().out
    run(["person", "role", "toni", "admin", "on"])
    assert "toni has the role admin" in capsys.readouterr().out
    run(["person", "role", "toni", "audit", "on"])
    me = _ops(db, key, "/ops/whoami").json()
    assert me["admin"] is True and me["audit"] is True
    run(["person", "role", "toni", "admin", "off"])
    assert "toni does not have the role admin" in capsys.readouterr().out
    run(["person", "list"])
    assert capsys.readouterr().out.split()[:4] == ["toni", "audit", "Antonio", "Rossi"]
    with pytest.raises(SystemExit):
        run(["person", "edit", "toni"])


def test_person_add_list_remove(db, capsys):
    run(["person", "add", "bob", "--key-name", "laptop"])
    key = _key_from(capsys.readouterr().out)
    assert (_ops(db, key, "/ops/whoami")).json()["key"] == "laptop"
    run(["person", "list"])
    assert capsys.readouterr().out.split() == ["bob", "keys:", "laptop", "namespaces:", "0"]
    with pytest.raises(SystemExit):
        run(["person", "add", "bob"])
    assert "exists" in capsys.readouterr().err
    run(["person", "reset", "bob", "--key-name", "lx"])
    new = _key_from(capsys.readouterr().out)
    assert (_ops(db, key, "/ops/whoami")).status_code == 401
    assert (_ops(db, new, "/ops/whoami")).json()["key"] == "lx"
    run(["person", "remove", "bob"])
    assert (_ops(db, new, "/ops/whoami")).status_code == 401
    with pytest.raises(SystemExit):
        run(["person", "remove", "bob"])


def test_import_legacy_keeps_old_keys_working(db, tmp_path, capsys):
    old_key = "aic_op_old-laptop-key"
    legacy = tmp_path / "operator_keys"
    digest = hashlib.sha256(old_key.encode()).hexdigest()
    legacy.write_text(f"ilya-laptop {digest}\nstranger {'b' * 64}\n")
    run(["person", "import-legacy", "--file", str(legacy), "--map", "ilya-laptop=ilya:laptop",
         "--map", "nobody=x:y"])
    out = capsys.readouterr().out
    assert "imported ilya-laptop as ilya:laptop" in out
    assert "skipped stranger: not in --map" in out and "skipped --map nobody" in out
    got = (_ops(db, old_key, "/ops/whoami")).json()
    assert got == {"operator": "ilya", "main": False, "person": "ilya", "key": "laptop", "admin": False, "audit": False}
    run(["person", "import-legacy", "--file", str(legacy), "--map", "ilya-laptop=ilya:laptop"])
    assert "already imported ilya-laptop as ilya:laptop" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run(["person", "import-legacy", "--file", str(legacy), "--map", "ilya-laptop=ilya:lx"])
    assert "stored already as ilya:laptop" in capsys.readouterr().err


def test_set_owner_of_unowned_and_one(db, capsys):
    asyncio.run(_legacy_namespaces(db))
    run(["person", "add", "ilya"])
    key = _key_from(capsys.readouterr().out)
    assert (_ops(db, key, "/ops/namespaces")).json() == []
    with pytest.raises(SystemExit):
        run(["namespace", "set-owner", "--unowned", "nobody"])
    run(["namespace", "set-owner", "--unowned", "ilya"])
    assert "h-a" in capsys.readouterr().out
    assert [n["owner"] for n in (_ops(db, key, "/ops/namespaces")).json()] == ["ilya", "ilya"]
    run(["person", "add", "ari"])
    run(["namespace", "set-owner", "h-b", "ari"])
    assert [n["id"] for n in (_ops(db, key, "/ops/namespaces")).json()] == ["a"]


def test_memory_store_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("AICHAT_STORE", "memory")
    with pytest.raises(SystemExit):
        run(["person", "list"])
    assert "keeps nothing" in capsys.readouterr().err


def test_old_operator_command_points_to_person(capsys):
    with pytest.raises(SystemExit):
        run(["operator", "add", "bob"])
    assert "aichat-server person" in capsys.readouterr().err


def test_remove_of_an_owner_asks_for_the_name(db, capsys, monkeypatch):
    run(["person", "add", "bob"])
    asyncio.run(_legacy_namespaces(db))
    run(["namespace", "set-owner", "--unowned", "bob"])
    capsys.readouterr()
    monkeypatch.setattr("builtins.input", lambda _: "nope")
    with pytest.raises(SystemExit):
        run(["person", "remove", "bob"])
    out = capsys.readouterr()
    assert "owns 2 namespace(s)" in out.out and "not removed" in out.err
    monkeypatch.setattr("builtins.input", lambda _: "bob")
    run(["person", "remove", "bob"])
    assert "removed bob" in capsys.readouterr().out


def test_cli_actions_are_in_the_main_key_audit(db, capsys):
    run(["person", "add", "bob"])
    asyncio.run(_legacy_namespaces(db))
    run(["namespace", "set-owner", "--unowned", "bob"])
    rows = _ops(db, OP_KEY, "/ops/audit").json()
    assert [(r["actor"], r["action"], r["detail"]) for r in rows] == [
        ("server-cli", "person.add", "key default"),
        ("server-cli", "namespace.set_owner", "2 namespace(s)"),
    ]

"""Extra per-person operator keys: accepted, revoked, re-read on change."""

import os

import httpx
import pytest
from aichat_server import operators
from aichat_server.config import Settings
from aichat_server.control import run
from aichat_server.main import create_app
from conftest import OP_KEY


def _app(keys_file):
    return create_app(Settings(operator_key=OP_KEY, operator_keys_file=str(keys_file), store="memory"))


async def _status(app, key: str | None) -> int:
    headers = {"X-Operator-Key": key} if key else {}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://hub") as c:
        return (await c.get("/ops/namespaces", headers=headers)).status_code


def _touch_later(path) -> None:
    """Move the mtime forward so a change within the same tick is still seen."""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


async def test_extra_key_works_and_main_key_still_works(tmp_path):
    keys_file = tmp_path / "operator_keys"
    bob = operators.add(keys_file, "bob")
    app = _app(keys_file)
    assert await _status(app, bob) == 200
    assert await _status(app, OP_KEY) == 200
    assert await _status(app, "wrong") == 401
    assert await _status(app, None) == 401


async def test_key_added_and_removed_without_restart(tmp_path):
    keys_file = tmp_path / "operator_keys"
    app = _app(keys_file)
    bob = operators.add(keys_file, "bob")
    assert await _status(app, bob) == 200
    operators.remove(keys_file, "bob")
    _touch_later(keys_file)
    assert await _status(app, bob) == 401


async def test_deleting_the_file_revokes_all(tmp_path):
    keys_file = tmp_path / "operator_keys"
    bob = operators.add(keys_file, "bob")
    app = _app(keys_file)
    assert await _status(app, bob) == 200
    keys_file.unlink()
    assert await _status(app, bob) == 401


def test_file_keeps_only_hashes_and_is_private(tmp_path):
    keys_file = tmp_path / "operator_keys"
    key = operators.add(keys_file, "bob")
    text = keys_file.read_text()
    assert key not in text
    assert text.startswith("bob ")
    assert keys_file.stat().st_mode & 0o777 == 0o600


def test_bad_lines_are_skipped(tmp_path):
    keys_file = tmp_path / "operator_keys"
    keys_file.write_text("# comment\nnot a valid line\nalice " + "a" * 64 + "\n")
    assert operators.read(keys_file) == {"alice": "a" * 64}


def test_name_rules(tmp_path):
    keys_file = tmp_path / "operator_keys"
    operators.add(keys_file, "bob")
    with pytest.raises(operators.OperatorKeyError):
        operators.add(keys_file, "bob")
    with pytest.raises(operators.OperatorKeyError):
        operators.add(keys_file, "Bad Name")
    with pytest.raises(operators.OperatorKeyError):
        operators.remove(keys_file, "nobody")


def test_cli_add_list_remove(tmp_path, monkeypatch, capsys):
    keys_file = tmp_path / "operator_keys"
    monkeypatch.setenv("AICHAT_OPERATOR_KEYS_FILE", str(keys_file))
    run(["operator", "add", "bob"])
    out = capsys.readouterr().out
    key = next(line for line in out.splitlines() if line.startswith(operators.KEY_PREFIX))
    assert operators.OperatorKeys(keys_file).name_for(key) == "bob"
    run(["operator", "list"])
    assert capsys.readouterr().out.split() == ["bob"]
    run(["operator", "remove", "bob"])
    assert operators.read(keys_file) == {}
    with pytest.raises(SystemExit):
        run(["operator", "remove", "bob"])


def test_dev_mode_uses_dev_keys_file():
    assert Settings(store="memory", operator_keys_file="").operator_keys_file.endswith("/operator_keys")
    assert Settings(dev=True, store="memory", operator_keys_file="").operator_keys_file.endswith("/operator_keys.dev")

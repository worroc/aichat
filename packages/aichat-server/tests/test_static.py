"""AICHAT_STATIC_DIR: the hub serves a built UI at / while API routes still win."""

import pytest
from aichat_server.config import Settings
from aichat_server.lifecycle import LifecycleError
from aichat_server.main import create_app
from fastapi.testclient import TestClient


def _app(static_dir: str):
    return create_app(Settings(operator_key="k", store="memory", static_dir=static_dir))


def test_serves_index_and_assets(tmp_path):
    (tmp_path / "index.html").write_text("<html>ui</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    with TestClient(_app(str(tmp_path))) as client:
        index = client.get("/")
        assert index.text == "<html>ui</html>" and index.headers["cache-control"] == "no-cache"
        asset = client.get("/assets/app.js")
        assert asset.text == "console.log(1)" and "cache-control" not in asset.headers
        assert client.get("/index.html").headers["cache-control"] == "no-cache"


def test_api_routes_win(tmp_path):
    (tmp_path / "index.html").write_text("<html>ui</html>")
    with TestClient(_app(str(tmp_path))) as client:
        assert client.get("/health").json() == {"ok": True}
        assert client.get("/me").status_code == 401


def test_no_static_dir_means_api_only():
    with TestClient(_app("")) as client:
        assert client.get("/").status_code == 404


def test_folder_without_index_is_refused(tmp_path):
    with pytest.raises(LifecycleError):
        _app(str(tmp_path))

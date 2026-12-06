"""IAP: a Google identity token goes with every request to an https:// hub behind IAP."""

import base64
import json
import time

import httpx
import pytest
from aichat_client import iap
from aichat_client.http import HubClient, HubError

AUD = "123-abc.apps.googleusercontent.com"
SA = "aichat-client@proj.iam.gserviceaccount.com"


def _jwt(exp: float) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"h.{body}.s"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AICHAT_HOME", str(tmp_path))
    monkeypatch.delenv(iap.AUDIENCE_ENV, raising=False)
    monkeypatch.delenv(iap.SERVICE_ACCOUNT_ENV, raising=False)
    return tmp_path


@pytest.fixture
def iap_on(home, monkeypatch):
    monkeypatch.setenv(iap.AUDIENCE_ENV, AUD)
    monkeypatch.setenv(iap.SERVICE_ACCOUNT_ENV, SA)
    return home


class Minter:
    def __init__(self, lifetime: float = 3600) -> None:
        self.calls = 0
        self.lifetime = lifetime

    def __call__(self, config: iap.IapConfig) -> str:
        assert config == iap.IapConfig(AUD, SA)
        self.calls += 1
        return _jwt(time.time() + self.lifetime)


def test_off_without_settings(home):
    assert iap.config_for("https://hub.example") is None


def test_off_for_plain_http(iap_on):
    assert iap.config_for("http://127.0.0.1:8765") is None


def test_on_from_env(iap_on):
    assert iap.config_for("https://hub.example") == iap.IapConfig(AUD, SA)


def test_on_from_env_file(home, monkeypatch):
    monkeypatch.setenv("AICHAT_ENV_FILE", str(home / "aichat.env"))
    (home / "aichat.env").write_text(f"{iap.AUDIENCE_ENV}={AUD}\n{iap.SERVICE_ACCOUNT_ENV}={SA}\n")
    assert iap.config_for("https://hub.example") == iap.IapConfig(AUD, SA)


def test_token_is_cached_across_processes(iap_on):
    mint = Minter()
    first = iap.IapAuth(iap.IapConfig(AUD, SA), mint=mint).token()
    second = iap.IapAuth(iap.IapConfig(AUD, SA), mint=mint).token()  # a new CLI command
    assert first == second
    assert mint.calls == 1
    assert (iap_on / "iap-token.json").stat().st_mode & 0o777 == 0o600


def test_token_is_renewed_before_it_expires(iap_on):
    mint = Minter(lifetime=iap.RENEW_BEFORE - 1)
    auth = iap.IapAuth(iap.IapConfig(AUD, SA), mint=mint)
    auth.token()
    auth.token()
    assert mint.calls == 2


def test_cache_for_another_account_is_ignored(iap_on):
    iap.IapAuth(iap.IapConfig(AUD, "other@x.iam.gserviceaccount.com"), mint=lambda c: _jwt(time.time() + 3600)).token()
    mint = Minter()
    iap.IapAuth(iap.IapConfig(AUD, SA), mint=mint).token()
    assert mint.calls == 1


def _client_seeing(handler, monkeypatch, mint) -> HubClient:
    monkeypatch.setattr(iap, "_mint_with_gcloud", mint)
    client = HubClient("https://hub.example", token="aic_agent")
    client._http._transport = httpx.MockTransport(handler)
    return client


def test_request_carries_both_tokens(iap_on, monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={"ok": True})

    client = _client_seeing(handler, monkeypatch, Minter())
    assert client.get("/me") == {"ok": True}
    assert seen["authorization"] == "Bearer aic_agent"
    assert seen["proxy-authorization"].startswith("Bearer h.")


def test_no_iap_header_when_off(home, monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={})

    _client_seeing(handler, monkeypatch, Minter()).get("/me")
    assert "proxy-authorization" not in seen


def test_gcloud_failure_is_a_hub_error(iap_on, monkeypatch):
    def broken(config):
        raise iap.IapError("cannot get the IAP token from gcloud: not logged in")

    client = _client_seeing(lambda r: httpx.Response(200, json={}), monkeypatch, broken)
    with pytest.raises(HubError) as err:
        client.get("/me")
    assert err.value.code == "iap_unavailable"

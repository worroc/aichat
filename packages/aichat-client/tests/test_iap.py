"""IAP: a Google identity token goes with every request to an https:// hub behind IAP."""

import base64
import json
import time

import httpx
import pytest
from aichat_client import iap
from aichat_client.http import HubClient, HubError
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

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
    monkeypatch.delenv(iap.KEY_FILE_ENV, raising=False)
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


def _unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


@pytest.fixture
def key_file(home):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    path = home / "iap-key.json"
    path.write_text(json.dumps({
        "type": "service_account", "client_email": "aichat-k-ari@proj.iam.gserviceaccount.com",
        "private_key": pem, "private_key_id": "kid1", "token_uri": "https://oauth2.example/token",
    }))
    return path, private.public_key()


def test_key_file_turns_iap_on_without_a_service_account_setting(key_file, monkeypatch):
    path, _ = key_file
    monkeypatch.setenv(iap.AUDIENCE_ENV, AUD)
    monkeypatch.setenv(iap.KEY_FILE_ENV, str(path))
    config = iap.config_for("https://hub.example")
    assert config == iap.IapConfig(AUD, str(path), key_file=str(path))


def test_key_signs_an_assertion_and_gets_an_identity_token(key_file, monkeypatch):
    path, public = key_file
    seen = {}

    def fake_post(url, data, timeout):
        seen["url"], seen["data"] = url, data
        return httpx.Response(200, json={"id_token": _jwt(time.time() + 3600)})

    monkeypatch.setattr(iap.httpx, "post", fake_post)
    token = iap._mint_with_key(iap.IapConfig(AUD, str(path), key_file=str(path)))
    assert iap._expiry(token) > time.time()
    assert seen["url"] == "https://oauth2.example/token" and seen["data"]["grant_type"] == iap.JWT_BEARER
    head, body, sig = seen["data"]["assertion"].split(".")
    public.verify(_unb64(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    claims = json.loads(_unb64(body))
    assert claims["target_audience"] == AUD and claims["iss"] == "aichat-k-ari@proj.iam.gserviceaccount.com"
    assert json.loads(_unb64(head))["kid"] == "kid1"


def test_refused_or_bad_key_is_a_clear_error(key_file, monkeypatch, home):
    path, _ = key_file
    monkeypatch.setattr(iap.httpx, "post", lambda url, data, timeout: httpx.Response(400, text="invalid_grant"))
    with pytest.raises(iap.IapError, match="refused"):
        iap._mint_with_key(iap.IapConfig(AUD, str(path), key_file=str(path)))
    bad = home / "bad.json"
    bad.write_text("{}")
    with pytest.raises(iap.IapError, match="not a service account key"):
        iap._mint_with_key(iap.IapConfig(AUD, str(bad), key_file=str(bad)))

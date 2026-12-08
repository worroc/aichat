"""Get through Google Identity-Aware Proxy (IAP) in front of a hub.

A hub behind IAP (see ``deploy/gcp``) first needs a Google identity token,
then the usual aichat token. The client gets the Google token from ``gcloud``
by impersonating a service account that IAP lets through. Who may impersonate
it is decided in GCP (the IAP group), so nothing secret is stored here.

Turn it on per host, in ``~/.config/aichat/aichat.env`` or the environment:

    AICHAT_IAP_AUDIENCE=<IAP OAuth client id>.apps.googleusercontent.com
    AICHAT_IAP_SERVICE_ACCOUNT=aichat-client@<project>.iam.gserviceaccount.com

Both must be set, and only https:// hubs get the token.

A host without a person's gcloud login (an agent box) uses a service account
key instead. The account's only right is to pass IAP to aichat
(``deploy/gcp/client-key.sh`` makes it); ``install-client.sh --iap-key-file``
installs the key (mode 600) and sets:

    AICHAT_IAP_AUDIENCE=<IAP OAuth client id>.apps.googleusercontent.com
    AICHAT_IAP_KEY_FILE=~/.config/aichat/iap-key.json

The client signs a short assertion with the key and trades it at Google for
an identity token; no gcloud is needed. The key is a long-lived secret: delete
it in GCP to cut the host off. It goes in
``Proxy-Authorization``, since the aichat token uses ``Authorization``.

A token lives about an hour. It is cached in ``iap-token.json`` (mode 600)
next to the profiles, so each short CLI command does not run ``gcloud``, and
it is renewed 5 minutes before it expires.
"""

import base64
import json
import os
import shutil
import subprocess
import time
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

import httpx
from aichat_protocol import envfile
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .profile import config_dir

AUDIENCE_ENV = "AICHAT_IAP_AUDIENCE"
SERVICE_ACCOUNT_ENV = "AICHAT_IAP_SERVICE_ACCOUNT"
KEY_FILE_ENV = "AICHAT_IAP_KEY_FILE"
JWT_BEARER = "urn:ietf:params:oauth:grant-type:jwt-bearer"
RENEW_BEFORE = 300.0  # seconds before expiry when a cached token is renewed
GCLOUD_TIMEOUT = 60.0


class IapError(Exception):
    """No Google token: gcloud is missing, not logged in, or may not impersonate; or the key is bad."""


@dataclass(frozen=True)
class IapConfig:
    audience: str
    service_account: str  # with a key file: the key's path (it names the cached token)
    key_file: str = ""  # a service account key: sign here, no gcloud


def config_for(url: str) -> IapConfig | None:
    """The IAP settings for this hub URL, or None when IAP is off or the URL is not https://."""
    if not url.startswith("https://"):
        return None
    audience, account = _setting(AUDIENCE_ENV), _setting(SERVICE_ACCOUNT_ENV)
    key_file = _setting(KEY_FILE_ENV)
    if audience and key_file:
        path = str(Path(key_file).expanduser())
        return IapConfig(audience, path, key_file=path)
    if not audience or not account:
        return None
    return IapConfig(audience, account)


def _setting(name: str) -> str:
    """The environment wins; else the host's aichat.env (not every entry point loads it)."""
    if name in os.environ:
        return os.environ[name]
    try:
        return envfile.parse(envfile.env_file_path().read_text()).get(name, "")
    except FileNotFoundError:
        return ""


class IapAuth(httpx.Auth):
    """Adds ``Proxy-Authorization: Bearer <Google identity token>`` to every request."""

    def __init__(self, config: IapConfig, mint=None) -> None:
        self.config = config
        self._mint = mint or (_mint_with_key if config.key_file else _mint_with_gcloud)
        self._token = ""
        self._expires = 0.0

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Proxy-Authorization"] = f"Bearer {self.token()}"
        yield request

    def token(self) -> str:
        if self._fresh(self._expires):
            return self._token
        cached = _read_cache(self.config)
        if cached and self._fresh(cached[1]):
            self._token, self._expires = cached
            return self._token
        token = self._mint(self.config)
        self._token, self._expires = token, _expiry(token)
        _write_cache(self.config, token, self._expires)
        return token

    @staticmethod
    def _fresh(expires: float) -> bool:
        return expires - RENEW_BEFORE > time.time()


def _mint_with_gcloud(config: IapConfig) -> str:
    gcloud = shutil.which("gcloud")
    if gcloud is None:
        raise IapError("this hub is behind IAP and needs gcloud: install it and run `gcloud auth login`")
    cmd = [
        gcloud, "auth", "print-identity-token", "--quiet",
        f"--impersonate-service-account={config.service_account}",
        f"--audiences={config.audience}", "--include-email",
    ]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=GCLOUD_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise IapError("gcloud did not answer in time while getting the IAP token") from None
    token = done.stdout.strip()
    if done.returncode != 0 or not token:
        reason = (done.stderr.strip().splitlines() or ["no output"])[-1]
        raise IapError(f"cannot get the IAP token from gcloud: {reason}")
    return token


def _mint_with_key(config: IapConfig) -> str:
    """A Google identity token for the key's service account, with the IAP client as audience."""
    key = _read_key(config.key_file)
    now = int(time.time())
    claims = {
        "iss": key["client_email"], "sub": key["client_email"], "aud": key["token_uri"],
        "iat": now, "exp": now + 3600, "target_audience": config.audience,
    }
    assertion = _sign_jwt(claims, key["private_key"], key.get("private_key_id", ""))
    try:
        resp = httpx.post(key["token_uri"], data={"grant_type": JWT_BEARER, "assertion": assertion},
                          timeout=GCLOUD_TIMEOUT)
    except httpx.HTTPError as exc:
        raise IapError(f"cannot reach Google to get the IAP token: {exc}") from None
    token = resp.json().get("id_token", "") if resp.status_code == 200 else ""
    if not token:
        raise IapError(f"Google refused the IAP key {config.key_file}: {resp.status_code} {resp.text[:200]}")
    return token


def _read_key(path: str) -> dict:
    try:
        key = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise IapError(f"cannot read the IAP key {path}: {exc}") from None
    missing = {"client_email", "private_key", "token_uri"} - set(key)
    if key.get("type") != "service_account" or missing:
        raise IapError(f"{path} is not a service account key (missing: {', '.join(sorted(missing)) or 'type'})")
    return key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _sign_jwt(claims: dict, private_key_pem: str, key_id: str) -> str:
    """RS256, as Google's token endpoint wants it."""
    header = {"alg": "RS256", "typ": "JWT", **({"kid": key_id} if key_id else {})}
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    try:
        private_key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise IapError(f"the IAP key's private_key cannot be read: {exc}") from None
    if not isinstance(private_key, rsa.RSAPrivateKey):
        raise IapError("the IAP key is not an RSA key")
    signature = private_key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64(signature)}"


def _expiry(token: str) -> float:
    """The token's ``exp`` claim; 0 (renew next time) when it cannot be read."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, ValueError, KeyError, TypeError):
        return 0.0


def _cache_path() -> Path:
    return config_dir() / "iap-token.json"


def _read_cache(config: IapConfig) -> tuple[str, float] | None:
    try:
        data = json.loads(_cache_path().read_text())
    except (FileNotFoundError, ValueError):
        return None
    if data.get("audience") != config.audience or data.get("service_account") != config.service_account:
        return None
    return str(data.get("token", "")), float(data.get("expires", 0))


def _write_cache(config: IapConfig, token: str, expires: float) -> None:
    """Best effort: a failed write only means the next command runs gcloud again."""
    path = _cache_path()
    data = {"audience": config.audience, "service_account": config.service_account,
            "token": token, "expires": expires}
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(data))
        os.replace(tmp, path)
    except OSError:
        pass

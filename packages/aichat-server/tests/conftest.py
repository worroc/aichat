from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from aichat_server.config import Settings
from aichat_server.main import create_app

OP_KEY = "test-operator-key"  # the main key: manages people only
MAIN = {"X-Operator-Key": OP_KEY}
PERSON = "tester"  # the default person: owns the namespaces made through Hub


@pytest.fixture(autouse=True)
def _no_host_env_file(tmp_path, monkeypatch):
    """Never read the developer's ~/.config/aichat/aichat.env or operator_keys in tests."""
    monkeypatch.setenv("AICHAT_ENV_FILE", str(tmp_path / "no-aichat.env"))
    monkeypatch.setenv("AICHAT_OPERATOR_KEYS_FILE", str(tmp_path / "no-operator_keys"))


@dataclass
class Actor:
    name: str
    token: str
    client: httpx.AsyncClient
    headers: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.headers = {"Authorization": f"Bearer {self.token}"}

    async def get(self, url: str, **kw: Any) -> httpx.Response:
        headers = {**self.headers, **kw.pop("headers", {})}
        return await self.client.get(url, headers=headers, **kw)

    async def post(self, url: str, json: Any = None, **kw: Any) -> httpx.Response:
        headers = {**self.headers, **kw.pop("headers", {})}
        return await self.client.post(url, json=json, headers=headers, **kw)

    async def put(self, url: str, json: Any = None) -> httpx.Response:
        return await self.client.put(url, json=json, headers=self.headers)

    async def delete(self, url: str, json: Any = None) -> httpx.Response:
        return await self.client.request("DELETE", url, json=json, headers=self.headers)

    async def ok(self, method: str, url: str, json: Any = None, **kw: Any) -> Any:
        if method == "get":
            resp = await self.get(url, **kw)
        else:
            resp = await getattr(self, method)(url, json, **kw)
        assert resp.status_code == 200, resp.text
        return resp.json()


class Hub:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.main = MAIN
        self.op: dict[str, str] = {}  # the default person's key, set by the fixture

    async def person(self, name: str, key_name: str = "default") -> dict[str, str]:
        """Add a person with the main key; returns its X-Operator-Key header."""
        body = {"name": name, "key_name": key_name}
        resp = await self.client.post("/ops/people", json=body, headers=MAIN)
        assert resp.status_code == 200, resp.text
        return {"X-Operator-Key": resp.json()["key"]}

    async def namespace(self, admin: str = "main", op: dict[str, str] | None = None) -> tuple[str, Actor]:
        resp = await self.client.post(
            "/ops/namespaces", json={"admin_name": admin}, headers=op or self.op
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        return body["ns_id"], await self.join(body["join_code"])

    async def join(self, code: str) -> Actor:
        resp = await self.client.post("/join", json={"code": code})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        return Actor(body["name"], body["token"], self.client)

    async def agent(self, creator: Actor, name: str, **extra: Any) -> Actor:
        body = await creator.ok("post", "/admin/agents", {"name": name, **extra})
        return await self.join(body["join_code"])

    async def child(self, parent: Actor, name: str, **extra: Any) -> Actor:
        body = await parent.ok("post", "/agents/children", {"name": name, **extra})
        return await self.join(body["join_code"])

    async def leave_common(self, admin: Actor, *names: str) -> None:
        """Take agents out of the default ``common`` room, so they do not see each other."""
        for name in names:
            await admin.ok("delete", f"/admin/rooms/common/members/{name}")

    async def human(self, ns: str, name: str = "human-alice", op: dict[str, str] | None = None) -> Actor:
        resp = await self.client.post(
            f"/ops/ns/{ns}/humans", json={"name": name}, headers=op or self.op
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        return Actor(body["name"], body["token"], self.client)


@pytest.fixture(params=["memory", "sqlite"])
def settings(request) -> Settings:
    return Settings(
        operator_key=OP_KEY,
        store=request.param,
        db_path=":memory:",
        rate_per_sec=10_000,
        rate_burst=10_000,
        join_rate_per_sec=10_000,
        join_rate_burst=10_000,
        max_wait=5,
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://hub") as c:
        yield c


@pytest.fixture
async def hub(client) -> Hub:
    made = Hub(client)
    made.op = await made.person(PERSON)
    return made


def code_of(resp: httpx.Response) -> str:
    return resp.json()["error"]["code"]

"""A namespace of person ``tester`` with one room shared with person ``ari``.

* ``dev``: shared. Members: main, worker, ari's guest agent and ari's guest human seat.
* ``secret``: private. Members: main, worker. Holds a message with a file.
* a DM main <-> worker.
* ``bob``: a person who is neither owner nor guest (with an open invitation to secret).
"""

from dataclasses import dataclass

from conftest import Actor, Hub


@dataclass
class World:
    hub: Hub
    ns: str
    handle: str
    main: Actor
    worker: Actor
    guest: Actor  # ari's guest agent in dev
    seat: Actor  # ari's guest human seat
    owner: dict[str, str]
    ari: dict[str, str]
    bob: dict[str, str]
    secret_mid: str
    secret_bid: str
    dev_mid: str
    invitation: str  # the accepted invitation's id
    open_invitation: str  # bob's open invitation to secret


async def invite(hub: Hub, ns: str, person: str, room: str, **extra) -> dict:
    body = {"person": person, "room": room, **extra}
    resp = await hub.client.post(f"/ops/namespaces/{ns}/invitations", json=body, headers=hub.op)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def accept(hub: Hub, who: dict[str, str], inv_id: str) -> dict:
    resp = await hub.client.post(f"/ops/me/invitations/{inv_id}/accept", headers=who)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def build(hub: Hub) -> World:
    ns, main = await hub.namespace()
    handle = (await hub.client.get(f"/ops/namespaces/{ns}", headers=hub.op)).json()["handle"]
    await main.ok("post", "/admin/rooms", {"name": "dev"})
    await main.ok("post", "/admin/rooms", {"name": "secret"})
    worker = await hub.agent(main, "worker", rooms=["dev", "secret"])
    resp = await main.post("/blobs", content=b"top secret", params={"name": "s.txt"})
    blob = resp.json()
    ref = [{"type": "blob", "id": blob["id"]}]
    secret = await main.ok("post", "/rooms/secret/messages", {"text": "private plan", "refs": ref})
    await main.ok("post", "/dm/worker", {"text": "dm only"})
    ari, bob = await hub.person("ari"), await hub.person("bob")
    inv = await invite(hub, ns, "ari", "dev", message="please help")
    accepted = await accept(hub, ari, inv["id"])
    guest = await hub.join(accepted["join_code"])
    seat = await hub.human(ns, "human-ari", op=ari)
    pending = await invite(hub, ns, "bob", "secret")
    dev = await main.ok("post", "/rooms/dev/messages", {"text": "shared hello"})
    return World(
        hub=hub, ns=ns, handle=handle, main=main, worker=worker, guest=guest, seat=seat,
        owner=hub.op, ari=ari, bob=bob, secret_mid=secret["message"]["id"],
        secret_bid=blob["id"], dev_mid=dev["message"]["id"], invitation=inv["id"],
        open_invitation=pending["id"],
    )

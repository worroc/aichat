"""Contract tests every store backend must pass."""

import asyncio
import inspect
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest
from aichat_protocol.errors import ErrorCode
from aichat_server.domain import (
    AuditEntry,
    Blob,
    BlobGone,
    Channel,
    ChannelKind,
    Closed,
    DomainError,
    History,
    Identity,
    Kind,
    Membership,
    MessageFilter,
    MessageMetadata,
    Invitation,
    InvitationState,
    MsgKind,
    Namespace,
    NewMessage,
    OperatorKey,
    Person,
    Ref,
    Role,
    State,
)
from aichat_server.store.base import NS_EXEMPT
from aichat_server.store.memory import MemoryStore
from aichat_server.store.sqlite import SCHEMA, SqliteStore
from hypothesis import given, settings
from hypothesis import strategies as st

BACKENDS = {"memory": MemoryStore, "sqlite": SqliteStore}


@pytest.fixture(params=sorted(BACKENDS))
def make_store(request):
    return BACKENDS[request.param]


async def _room(store, ns="ns1", cid="c1") -> Channel:
    channel = Channel(
        ns=ns, id=cid, kind=ChannelKind.ROOM, name=cid, history=History.FULL,
        created_at=datetime.now(UTC),
    )
    await store.channels.add(ns, channel)
    return channel


def _msg(cid="c1", sender="a", kind=MsgKind.INFORMATION, **kw) -> NewMessage:
    return NewMessage(
        channel_id=cid, sender=sender, sender_role=Role.AGENT, kind=kind, text="hi", **kw
    )


async def test_seq_strictly_increasing_under_concurrency(make_store):
    store = make_store()
    await _room(store)
    results = await asyncio.gather(*(store.messages.add("ns1", _msg()) for _ in range(50)))
    assert sorted(m.seq for m in results) == list(range(1, 51))


async def test_seq_is_per_channel(make_store):
    store = make_store()
    await _room(store, cid="c1")
    await _room(store, cid="c2")
    a = await store.messages.add("ns1", _msg("c1"))
    b = await store.messages.add("ns1", _msg("c2"))
    assert a.seq == b.seq == 1


async def test_namespaces_are_isolated(make_store):
    store = make_store()
    await _room(store, ns="ns1")
    msg = await store.messages.add("ns1", _msg())
    assert await store.messages.get("ns2", msg.id) is None
    assert await store.channels.get("ns2", "c1") is None


@settings(max_examples=30, deadline=None)
@given(total=st.integers(0, 40), page=st.integers(1, 10))
def test_paging_backwards_never_skips(total, page):
    async def run(store):
        await _room(store)
        for _ in range(total):
            await store.messages.add("ns1", _msg())
        seen: list[int] = []
        before = None
        while True:
            flt = MessageFilter(channel_id="c1", before_seq=before, limit=page, newest=True)
            chunk = await store.messages.search("ns1", flt)
            if not chunk:
                break
            seen = [m.seq for m in chunk] + seen
            before = chunk[0].seq
        assert seen == list(range(1, total + 1))

    for backend in BACKENDS.values():
        asyncio.run(run(backend()))


async def test_pointer_only_moves_forward(make_store):
    store = make_store()
    assert await store.pointers.advance("ns1", "a", "c1", 5) == 5
    assert await store.pointers.advance("ns1", "a", "c1", 3) == 5
    assert await store.pointers.get("ns1", "a", "c1") == 5


async def test_answer_cap_and_uniqueness_under_concurrency(make_store):
    store = make_store()
    await _room(store)
    question = await store.messages.add(
        "ns1", _msg(kind=MsgKind.QUESTION, max_agents_answers=3)
    )

    async def answer(who: str):
        try:
            return await store.messages.add_answer(
                "ns1", _msg(sender=who, kind=MsgKind.ANSWER, reply_to=question.id)
            )
        except DomainError as exc:
            return exc.code

    senders = [f"s{i % 5}" for i in range(20)]  # 5 distinct senders, each 4 times
    results = await asyncio.gather(*(answer(s) for s in senders))
    accepted = [r for r in results if not isinstance(r, ErrorCode)]
    assert len(accepted) == 3
    assert len({a.sender for a in accepted}) == 3
    closed = await store.messages.get("ns1", question.id)
    assert closed.closed_reason is Closed.MAX_ANSWERS


def test_every_store_method_takes_ns_first():
    store = MemoryStore()
    for repo_name, repo in vars(store).items():
        if repo_name.startswith("_"):
            continue
        for method_name, method in inspect.getmembers(repo, inspect.iscoroutinefunction):
            if method_name.startswith("_") or (repo_name, method_name) in NS_EXEMPT:
                continue
            params = list(inspect.signature(method).parameters)
            assert params and params[0] == "ns", f"{repo_name}.{method_name} must take ns first"


async def test_delete_namespace_removes_only_that_namespace(make_store):
    store = make_store()
    for ns in ("ns1", "ns2"):
        await store.namespaces.add(Namespace(id=ns, created_at=datetime.now(UTC)))
        await _room(store, ns=ns)
        await store.messages.add(ns, _msg())
        await store.pointers.advance(ns, "a", "c1", 1)
        await store.events.add(ns, "test", {})
    await store.delete_namespace("ns1")
    assert await store.namespaces.get("ns1") is None
    assert await store.channels.list("ns1") == []
    assert await store.messages.usage("ns1") == (0, 0)
    assert await store.pointers.list("ns1") == []
    assert await store.events.list("ns1", 0) == []
    assert await store.channels.get("ns2", "c1") is not None
    assert await store.messages.usage("ns2") == (1, 2)


async def test_identity_lifetime_fields_round_trip(make_store):
    store = make_store()
    ident = Identity(
        ns="ns1", uid="u1", name="lead", role=Role.AGENT, kind=Kind.PROCESS, parent="main",
        depth=0, state=State.ACTIVE, tags=frozenset(), provider="claude", description="",
        session_ref=None, resume_template=None, created_at=datetime.now(UTC),
        depends_on=frozenset({"r1", "r2"}), guest_of="ari",
    )
    await store.identities.add("ns1", ident)
    assert await store.identities.get("ns1", "lead") == ident
    changed = replace(
        ident, state=State.PARKED, done_requested=True, machine="pc-a", cwd="/w", command="claude"
    )
    await store.identities.replace("ns1", changed)
    assert await store.identities.get("ns1", "lead") == changed


async def test_sqlite_keeps_data_after_reopen(tmp_path):
    path = str(tmp_path / "hub.db")
    store = SqliteStore(path)
    await store.namespaces.add(Namespace(id="ns1", created_at=datetime.now(UTC), title="t"))
    await _room(store)
    sent = await store.messages.add("ns1", _msg(refs=()))
    await store.close()
    again = SqliteStore(path)
    assert (await again.namespaces.get("ns1")).title == "t"
    assert await again.messages.get("ns1", sent.id) == sent
    await again.close()


def _blob(data: bytes, blob_id: str = "b1", name: str = "a.txt") -> Blob:
    return Blob(
        ns="", id=blob_id, name=name, size=len(data), sha256=f"sha-{data.hex()}",
        uploader="a", created_at=datetime.now(UTC), data=data,
    )


async def test_blobs_store_one_per_upload_and_isolation(make_store):
    store = make_store()
    stored = await store.blobs.add("ns1", _blob(b"hello"))
    assert stored.id == "b1" and stored.ns == "ns1" and stored.data == b""
    again = await store.blobs.add("ns1", _blob(b"hello", "b2", "other.txt"))
    assert again.id == "b2" and again.name == "other.txt" and again.sha256 == stored.sha256
    assert (await store.blobs.get("ns1", "b1")).data == b""
    assert (await store.blobs.read("ns1", "b1")).data == b"hello"
    assert [b.id for b in await store.blobs.list("ns1")] == ["b1", "b2"]
    assert await store.blobs.read("ns2", "b1") is None
    await store.blobs.add("ns2", _blob(b"hello", "b3"))
    assert (await store.blobs.get("ns2", "b3")).ns == "ns2"
    assert await store.blobs.usage("ns1") == 10
    await store.delete_namespace("ns1")
    assert await store.blobs.get("ns1", "b1") is None and await store.blobs.usage("ns1") == 0
    assert await store.blobs.usage("ns2") == 5


async def test_blobs_attach_once(make_store):
    store = make_store()
    await store.blobs.add("ns1", _blob(b"x"))
    assert await store.blobs.attach("ns1", "b1", "m1", "c1")
    assert await store.blobs.attach("ns1", "b1", "m1", "c1")  # the same message again
    assert not await store.blobs.attach("ns1", "b1", "m2", "c1")
    assert not await store.blobs.attach("ns1", "missing", "m1", "c1")
    got = await store.blobs.get("ns1", "b1")
    assert (got.message_id, got.channel_id) == ("m1", "c1")


async def test_blobs_delete_keeps_metadata(make_store):
    store = make_store()
    at = datetime.now(UTC)
    await store.blobs.add("ns1", _blob(b"hello"))
    deleted = await store.blobs.delete("ns1", "b1", BlobGone.USER, "ilya", at)
    assert (deleted.deleted_reason, deleted.deleted_by, deleted.deleted_at) == (BlobGone.USER, "ilya", at)
    assert deleted.name == "a.txt" and deleted.size == 5
    assert (await store.blobs.read("ns1", "b1")).data == b""
    assert await store.blobs.usage("ns1") == 0
    later = await store.blobs.delete("ns1", "b1", BlobGone.TTL, None, at + timedelta(minutes=1))
    assert later.deleted_reason is BlobGone.USER  # the first reason wins
    assert await store.blobs.delete("ns1", "missing", BlobGone.USER, "x", at) is None


async def test_blobs_purge_expired(make_store):
    store = make_store()
    t0 = datetime.now(UTC)
    await store.blobs.add("ns1", replace(_blob(b"old", "b1"), expires_at=t0 - timedelta(seconds=1)))
    await store.blobs.add("ns1", replace(_blob(b"new", "b2"), expires_at=t0 + timedelta(minutes=5)))
    await store.blobs.add("ns1", _blob(b"keep", "b3"))
    await store.blobs.add("ns1", replace(_blob(b"aged", "b5"), created_at=t0 - timedelta(days=800)))
    await store.blobs.add("ns2", replace(_blob(b"other", "b4"), expires_at=t0 - timedelta(seconds=1)))
    assert await store.blobs.purge_expired("ns1", t0, t0 - timedelta(days=730)) == 2
    aged = await store.blobs.read("ns1", "b5")
    assert aged.data == b"" and aged.deleted_reason is BlobGone.TTL and aged.deleted_at == t0
    gone = await store.blobs.read("ns1", "b1")
    assert gone.data == b"" and gone.deleted_reason is BlobGone.TTL and gone.deleted_at == gone.expires_at
    assert (await store.blobs.read("ns1", "b2")).data == b"new"
    assert (await store.blobs.read("ns2", "b4")).data == b"other"
    assert (await store.blobs.read("ns1", "b3")).data == b"keep"
    assert await store.blobs.purge_expired("ns1", t0, t0 - timedelta(days=730)) == 0


async def test_sqlite_migrates_old_blobs_table(tmp_path):
    """Old files: one content per namespace, no message link. The migration lifts the
    rule and links each file to the first message that points to it."""
    path = tmp_path / "old.db"
    new_table = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS blobs"):].split(";")[0]
    old_table = (
        "CREATE TABLE IF NOT EXISTS blobs (\n"
        "    ns TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL,\n"
        "    sha256 TEXT NOT NULL, uploader TEXT NOT NULL, created_at TEXT NOT NULL, data BLOB NOT NULL,\n"
        "    PRIMARY KEY (ns, id), UNIQUE (ns, sha256)\n)"
    )
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA.replace(new_table, old_table))
    now = datetime.now(UTC).isoformat()
    conn.execute("INSERT INTO blobs VALUES ('ns1', 'b1', 'a.txt', 2, 'h', 'a', ?, X'6869')", (now,))
    refs = '[{"type": "blob", "id": "b1"}]'
    for mid, seq in (("m1", 1), ("m2", 2)):
        conn.execute(
            "INSERT INTO messages (ns, id, channel_id, seq, time, sender, sender_role, kind, text,"
            " thread_id, recipients, refs, size) VALUES ('ns1', ?, 'c1', ?, ?, 'a', 'agent',"
            " 'information', 't', ?, '[]', ?, 1)",
            (mid, seq, now, mid, refs),
        )
    conn.commit()
    conn.close()
    store = SqliteStore(str(path))
    got = await store.blobs.read("ns1", "b1")
    assert got.data == b"hi" and (got.message_id, got.channel_id) == ("m1", "c1")
    (ref,) = (await store.messages.get("ns1", "m2")).refs  # m2 shared b1: it gets its own copy
    copy = await store.blobs.read("ns1", ref.id)
    assert ref.id != "b1" and copy.data == b"hi" and copy.message_id == "m2" and copy.uploader == "a"
    await store.blobs.add("ns1", replace(_blob(b"hi", "b2"), sha256="h"))  # same content: allowed now
    assert len(await store.blobs.list("ns1")) == 3
    await store.close()


async def test_message_machine_and_refs_round_trip(make_store):
    store = make_store()
    await _room(store)
    refs = (
        Ref(type="url", url="file:///tmp/x", machine="pc-a"),
        Ref(type="blob", id="b1", name="x.txt", size=3, sha256="abc"),
    )
    sent = await store.messages.add("ns1", _msg(refs=refs, sender_machine="pc-a"))
    got = await store.messages.get("ns1", sent.id)
    assert got == sent and got.refs == refs and got.sender_machine == "pc-a"
    await store.messages.replace("ns1", replace(got, sender_machine="pc-b"))
    assert (await store.messages.get("ns1", sent.id)).sender_machine == "pc-b"


async def test_message_metadata_round_trip(make_store):
    store = make_store()
    await _room(store)
    meta = MessageMetadata(bg_color="#ffeeaa", fg_color="#000", tags=("plan", "v2"), pinned=True)
    sent = await store.messages.add("ns1", _msg(metadata=meta))
    got = await store.messages.get("ns1", sent.id)
    assert got == sent and got.metadata == meta
    await store.messages.replace("ns1", replace(got, metadata=None))
    assert (await store.messages.get("ns1", sent.id)).metadata is None


async def test_set_metadata_changes_only_the_metadata(make_store):
    store = make_store()
    await _room(store)
    sent = await store.messages.add("ns1", _msg())
    await store.messages.close("ns1", sent.id, Closed.CLOSED)
    meta = MessageMetadata(pinned=True)
    got = await store.messages.set_metadata("ns1", sent.id, meta)
    assert got.metadata == meta and got.closed_reason is Closed.CLOSED and got.text == sent.text
    assert (await store.messages.get("ns1", sent.id)) == got
    cleared = await store.messages.set_metadata("ns1", sent.id, None)
    assert cleared.metadata is None
    with pytest.raises(DomainError):
        await store.messages.set_metadata("ns2", sent.id, meta)


async def test_sqlite_adds_machine_columns_to_an_old_file(tmp_path):
    path = tmp_path / "old.db"
    old = SCHEMA.replace("    machine TEXT, cwd TEXT, command TEXT,\n    guest_of TEXT, PRIMARY KEY", "    PRIMARY KEY").replace(
        "    sender_machine TEXT, metadata TEXT, UNIQUE", "    UNIQUE"
    )
    assert old != SCHEMA and "guest_of" not in old
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.close()
    store = SqliteStore(str(path))
    ident = Identity(
        ns="ns1", uid="u1", name="lead", role=Role.AGENT, kind=Kind.PROCESS, parent=None,
        depth=0, state=State.ACTIVE, tags=frozenset(), provider="p", description="",
        session_ref=None, resume_template=None, created_at=datetime.now(UTC), machine="pc-a",
        cwd="/w", command="claude", guest_of="ari",
    )
    await store.identities.add("ns1", ident)
    assert await store.identities.get("ns1", "lead") == ident
    await _room(store)
    meta = MessageMetadata(tags=("x",))
    sent = await store.messages.add("ns1", _msg(sender_machine="pc-a", metadata=meta))
    got = await store.messages.get("ns1", sent.id)
    assert got.sender_machine == "pc-a" and got.metadata == meta
    await store.close()


async def test_namespace_labels_round_trip(make_store):
    store = make_store()
    ns = Namespace(
        id="ns1", created_at=datetime.now(UTC), title="t", handle="blue-raccoon",
        tags=("neocloud-flex", "ab#154519"), description="one goal", owner="ilya",
    )
    await store.namespaces.add(ns)
    assert await store.namespaces.get("ns1") == ns
    changed = replace(ns, title="t2", tags=(), description="")
    await store.namespaces.replace(changed)
    assert await store.namespaces.list() == [changed]
    with pytest.raises(DomainError) as err:
        await store.namespaces.replace(replace(ns, id="nope"))
    assert err.value.code == ErrorCode.NOT_FOUND


async def test_sqlite_adds_namespace_label_columns_to_an_old_file(tmp_path):
    path = tmp_path / "old.db"
    old = SCHEMA.replace(
        "title TEXT NOT NULL DEFAULT '',\n    handle TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',\n"
        "    description TEXT NOT NULL DEFAULT '',\n    owner TEXT NOT NULL DEFAULT ''\n",
        "title TEXT NOT NULL DEFAULT ''\n",
    )
    assert old != SCHEMA
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.execute("INSERT INTO namespaces VALUES ('ns1', ?, 'old')", (datetime.now(UTC).isoformat(),))
    conn.commit()
    conn.close()
    store = SqliteStore(str(path))
    got = await store.namespaces.get("ns1")
    assert (got.title, got.handle, got.tags, got.description, got.owner) == ("old", "", (), "", "")
    await store.namespaces.replace(replace(got, handle="red-fox", tags=("x",), owner="ilya"))
    changed = await store.namespaces.get("ns1")
    assert (changed.handle, changed.owner) == ("red-fox", "ilya")
    await store.close()


async def test_people_add_get_list_delete(make_store):
    store = make_store()
    now = datetime.now(UTC)
    await store.people.add(Person(name="zoe", created_at=now))
    await store.people.add(Person(name="ari", created_at=now))
    with pytest.raises(DomainError) as err:
        await store.people.add(Person(name="ari", created_at=now))
    assert err.value.code == ErrorCode.ALREADY_EXISTS
    assert [p.name for p in await store.people.list()] == ["ari", "zoe"]
    assert await store.people.get("ari") == Person(name="ari", created_at=now)
    await store.people.delete("ari")
    assert await store.people.get("ari") is None
    await store.people.delete("nobody")


async def test_people_replace(make_store):
    store = make_store()
    now = datetime.now(UTC)
    await store.people.add(Person(name="toni", created_at=now, display_name="Antonio", email="t@x.io"))
    changed = Person(name="toni", created_at=now, display_name="Antonio Rossi", email="", admin=True)
    await store.people.replace(changed)
    assert await store.people.get("toni") == changed
    with pytest.raises(DomainError) as err:
        await store.people.replace(Person(name="nobody", created_at=now))
    assert err.value.code == ErrorCode.NOT_FOUND


async def test_sqlite_adds_person_fields_to_an_old_file(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("DROP TABLE people")
    conn.execute("CREATE TABLE people (name TEXT PRIMARY KEY, created_at TEXT NOT NULL)")
    conn.execute("INSERT INTO people VALUES ('ari', '2026-12-01T00:00:00+00:00')")
    conn.commit()
    conn.close()
    store = SqliteStore(str(path))
    assert await store.people.get("ari") == Person(name="ari", created_at=datetime(2026, 12, 1, tzinfo=UTC))
    await store.close()


async def test_operator_keys_by_hash_and_person(make_store):
    store = make_store()
    now = datetime.now(UTC)
    laptop = OperatorKey(hash="h1", person="ilya", name="laptop", created_at=now)
    await store.operator_keys.add(laptop)
    await store.operator_keys.add(OperatorKey(hash="h2", person="ilya", name="lx", created_at=now))
    await store.operator_keys.add(OperatorKey(hash="h3", person="ari", name="laptop", created_at=now))
    for dup in (OperatorKey(hash="h9", person="ilya", name="lx", created_at=now), replace(laptop, name="x")):
        with pytest.raises(DomainError) as err:
            await store.operator_keys.add(dup)
        assert err.value.code == ErrorCode.ALREADY_EXISTS
    assert await store.operator_keys.find("h1") == laptop
    assert await store.operator_keys.find("nope") is None
    assert [k.name for k in await store.operator_keys.list_for("ilya")] == ["laptop", "lx"]
    await store.operator_keys.delete("ilya", "laptop")
    assert await store.operator_keys.find("h1") is None
    assert await store.operator_keys.find("h3") is not None


def _invitation(inv_id: str, ns: str = "ns1", person: str = "ari", **kw) -> Invitation:
    now = datetime.now(UTC)
    return Invitation(
        id=inv_id, ns=ns, room=kw.pop("room", "dev"), person=person, agent_name="ari-guest", message="hi",
        inviter="ilya", created_at=kw.pop("created_at", now), expires_at=now, **kw,
    )


async def test_invitations_round_trip_and_compare_and_set(make_store):
    store = make_store()
    first = _invitation("i1")
    await store.invitations.add("ns1", first)
    await store.invitations.add("ns2", _invitation("i2", ns="ns2"))
    await store.invitations.add("ns1", _invitation("i3", person="zoe"))
    assert await store.invitations.get("ns1", "i1") == first
    assert await store.invitations.get("ns2", "i1") is None
    assert [i.id for i in await store.invitations.list("ns1")] == ["i1", "i3"]
    assert [i.id for i in await store.invitations.list_for_person("ari")] == ["i1", "i2"]
    open_, accepted = InvitationState.OPEN, InvitationState.ACCEPTED
    assert await store.invitations.set_state("ns1", "i1", open_, accepted)
    assert not await store.invitations.set_state("ns1", "i1", open_, accepted)
    assert not await store.invitations.set_state("ns2", "i3", open_, accepted)
    assert (await store.invitations.get("ns1", "i1")).state is accepted
    assert not await store.invitations.delete("ns1", "i1", open_)  # not open any more
    assert not await store.invitations.delete("ns2", "i3", open_)  # another namespace
    assert await store.invitations.delete("ns1", "i3", open_)
    assert await store.invitations.get("ns1", "i3") is None
    assert [i.id for i in await store.invitations.list("ns1")] == ["i1"]


async def test_concurrent_accepts_only_one_wins(make_store):
    store = make_store()
    await store.invitations.add("ns1", _invitation("i1"))
    results = await asyncio.gather(
        *(store.invitations.set_state("ns1", "i1", InvitationState.OPEN, InvitationState.ACCEPTED)
          for _ in range(10))
    )
    assert results.count(True) == 1


async def test_delete_namespace_removes_its_invitations(make_store):
    store = make_store()
    for ns in ("ns1", "ns2"):
        await store.namespaces.add(Namespace(id=ns, created_at=datetime.now(UTC)))
        await store.invitations.add(ns, _invitation(f"i-{ns}", ns=ns))
    await store.delete_namespace("ns1")
    assert await store.invitations.list("ns1") == []
    assert [i.id for i in await store.invitations.list_for_person("ari")] == ["i-ns2"]


async def test_delete_invitations_of_a_person(make_store):
    store = make_store()
    await store.invitations.add("ns1", _invitation("i1"))
    await store.invitations.add("ns2", _invitation("i2", ns="ns2"))
    await store.invitations.add("ns1", _invitation("i3", person="zoe"))
    await store.invitations.delete_for_person("ari")
    assert await store.invitations.list_for_person("ari") == []
    assert [i.id for i in await store.invitations.list("ns1")] == ["i3"]


async def test_events_last_seq_and_delete_global_for_owner(make_store):
    store = make_store()
    assert await store.events.last_seq() == 0
    await store.events.add("ns1", "message", {"owner": "ari"})
    await store.events.add(None, "namespace_deleted", {"ns": "a", "owner": "ari"})
    await store.events.add(None, "namespace_deleted", {"ns": "b", "owner": "bob"})
    last = await store.events.add(None, "namespace_deleted", {"ns": "c", "owner": "ari"})
    assert await store.events.last_seq() == last.seq
    assert await store.events.delete_global_for_owner("ari") == 2
    left = await store.events.list_all(0)
    assert [(e.ns, e.data.get("ns")) for e in left] == [("ns1", None), (None, "b")]
    assert await store.events.last_seq() == last.seq  # never goes back: cursors stay valid
    again = await store.events.add(None, "x", {})
    assert again.seq > last.seq


async def test_membership_joined_event_round_trips(make_store):
    store = make_store()
    await _room(store)
    await store.memberships.add("ns1", Membership(ns="ns1", channel_id="c1", name="a", joined_seq=3, joined_event=7))
    await store.memberships.add("ns1", Membership(ns="ns1", channel_id="c1", name="b", joined_seq=0))
    got = {m.name: m.joined_event for m in await store.memberships.list_for_channel("ns1", "c1")}
    assert got == {"a": 7, "b": 0}


async def test_sqlite_adds_joined_event_to_an_old_file(tmp_path):
    path = tmp_path / "old.db"
    old = SCHEMA.replace("joined_seq INTEGER NOT NULL, joined_event INTEGER NOT NULL DEFAULT 0,", "joined_seq INTEGER NOT NULL,")
    assert old != SCHEMA and "joined_event" not in old
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.execute("INSERT INTO memberships VALUES ('ns1', 'c1', 'old', 2)")
    conn.commit()
    conn.close()
    store = SqliteStore(str(path))
    assert await store.memberships.get("ns1", "c1", "old") == Membership(
        ns="ns1", channel_id="c1", name="old", joined_seq=2, joined_event=0
    )
    await store.close()


async def test_audit_time_range(make_store):
    store = make_store()
    base = datetime(2026, 12, 1, tzinfo=UTC)
    for day in range(5):
        await store.audit.add("ns1", AuditEntry(ts=base + timedelta(days=day), ns="ns1", actor="a", action=f"d{day}"))
    await store.audit.add("ns2", AuditEntry(ts=base, ns="ns2", actor="a", action="other"))

    async def actions(**kw) -> list[str]:
        return [e.action for e in await store.audit.list("ns1", **kw)]

    assert await actions() == ["d0", "d1", "d2", "d3", "d4"]
    assert await actions(since=base + timedelta(days=1), until=base + timedelta(days=3)) == ["d1", "d2"]
    assert await actions(since=base + timedelta(days=3)) == ["d3", "d4"]
    assert await actions(until=base + timedelta(days=1)) == ["d0"]
    assert await actions(since=base + timedelta(days=1), limit=2) == ["d3", "d4"]  # the newest
    plus2 = timezone(timedelta(hours=2))  # the same instant in another zone
    assert await actions(since=(base + timedelta(days=4)).astimezone(plus2)) == ["d4"]


async def _room_with_data(store, ns: str, cid: str) -> None:
    """A room named ``cid`` with a member, a question and its answer, a pointer and an invitation."""
    await _room(store, ns=ns, cid=cid)
    await store.memberships.add(ns, Membership(ns=ns, channel_id=cid, name="a", joined_seq=0))
    question = await store.messages.add(ns, _msg(cid=cid, kind=MsgKind.QUESTION))
    await store.messages.add_answer(ns, _msg(cid=cid, sender="b", reply_to=question.id, thread_id=question.id))
    await store.pointers.advance(ns, "a", cid, 2)
    await store.invitations.add(ns, _invitation(f"{ns}-{cid}", ns=ns, room=cid))


async def test_rename_room_moves_invitations(make_store):
    store = make_store()
    await _room_with_data(store, "ns1", "c1")
    await store.rename_room("ns1", "c1", "dev")
    assert await store.channels.get_room("ns1", "c1") is None
    assert (await store.channels.get_room("ns1", "dev")).id == "c1"
    assert (await store.invitations.get("ns1", "ns1-c1")).room == "dev"
    assert await store.messages.last_seq("ns1", "c1") == 2


async def test_rename_room_refuses_a_taken_name(make_store):
    store = make_store()
    await _room(store, cid="c1")
    await _room(store, cid="c2")
    with pytest.raises(DomainError) as err:
        await store.rename_room("ns1", "c1", "c2")
    assert err.value.code is ErrorCode.ALREADY_EXISTS
    assert (await store.channels.get_room("ns1", "c1")).id == "c1"
    with pytest.raises(DomainError) as err:
        await store.rename_room("ns1", "missing", "x")
    assert err.value.code is ErrorCode.NOT_FOUND


async def test_delete_room_removes_only_that_room(make_store):
    store = make_store()
    await _room_with_data(store, "ns1", "c1")
    await _room_with_data(store, "ns1", "c2")
    await _room_with_data(store, "ns2", "c1")
    await store.delete_room("ns1", "c1")
    assert await store.channels.get("ns1", "c1") is None
    assert await store.channels.get_room("ns1", "c1") is None
    assert await store.memberships.list_for_channel("ns1", "c1") == []
    assert await store.messages.search("ns1", MessageFilter(channel_id="c1")) == []
    assert await store.messages.last_seq("ns1", "c1") == 0
    assert [p for p in await store.pointers.list("ns1") if p[1] == "c1"] == []
    assert await store.invitations.get("ns1", "ns1-c1") is None
    assert await store.messages.usage("ns1") == (2, 4)
    assert len(await store.messages.search("ns1", MessageFilter(channel_id="c2"))) == 2
    assert await store.invitations.get("ns1", "ns1-c2") is not None
    assert await store.messages.usage("ns2") == (2, 4)
    await _room(store, cid="c1")  # the name is free again
    await store.delete_room("ns1", "missing")  # no-op

"""People (operator accounts) and their operator keys.

* The main key (``settings.operator_key``) is not a person. It manages people,
  and nothing else: it sees no namespace.
* An *admin* person manages people too: add, edit, reset keys, remove (any
  person, admins included; it may reset its own keys, never remove itself).
  Only the main key grants and revokes admin. An admin still sees only its
  own namespaces.
* A person with the *audit* role reads the people log (who added, edited,
  reset or removed whom). Only the main key grants it; it is independent of
  admin. It opens no namespace audit.
* Every person may list people (name, display name, email); so may the main
  agent of a person's session (``directory``), to find whom to invite.
* A person has one or more keys. Only the sha256 of a key is stored, in the
  store. A person adds and removes its own keys. A *reset* (all old keys go,
  one new key is made) is for a person who lost its keys. Each reset is in the
  audit log of the person's namespaces.
* Keys and email addresses are never logged; only who did what.
"""

import logging
import re
from dataclasses import replace
from datetime import datetime

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode

from ..domain import (
    DomainError,
    InvitationState,
    OperatorKey,
    Person,
    forbidden,
    invalid,
    not_found,
    unauthorized,
)
from ..notify import person_topic
from ..security import (
    MAIN_OPERATOR,
    OPERATOR_KEY_PREFIX,
    Operator,
    Principal,
    hash_secret,
    new_secret,
    operator_key_ok,
)
from ..store.base import Store
from .access import live_guests
from .context import HUB_AUDIT, Ctx, now
from .guests import Guests
from .ops import OpsService, read_audit

log = logging.getLogger("aichat")

NAME_RE = re.compile(wire.PERSON_NAME_PATTERN)
EMAIL_RE = re.compile(wire.EMAIL_PATTERN)


def check_name(name: str, what: str) -> str:
    if not NAME_RE.fullmatch(name):
        raise invalid(
            f"bad {what} {name!r}: use a-z, 0-9, '_', '.', '-' (max 32, starts with a letter or digit)"
        )
    return name


def check_key_name(name: str) -> str:
    """Any case is accepted and stored in lowercase, so "Laptop" and "laptop" are one key."""
    lower = name.lower()
    if not NAME_RE.fullmatch(lower):
        raise invalid(f"bad key name {name!r}: use letters, 0-9, '_', '.', '-' (max 32, starts with a letter or digit)")
    return lower


def check_person_name(name: str) -> str:
    check_name(name, "person name")
    if name == MAIN_OPERATOR:
        raise invalid(f"{MAIN_OPERATOR!r} is the main key; pick another name")
    return name


def check_display_name(value: str) -> str:
    value = " ".join(value.split())
    if len(value) > wire.DISPLAY_NAME_MAX:
        raise invalid(f"display name: at most {wire.DISPLAY_NAME_MAX} characters")
    return value


def check_email(value: str) -> str:
    value = value.strip()
    if value and (len(value) > wire.EMAIL_MAX or not EMAIL_RE.fullmatch(value)):
        raise invalid("bad email address")
    return value


def person_out(person: Person, namespaces: int | None = None) -> wire.PersonOut:
    return wire.PersonOut(
        name=person.name, display_name=person.display_name, email=person.email,
        admin=person.admin, audit=person.audit, namespaces=namespaces,
    )


def matches(person: Person, query: str) -> bool:
    """Case-insensitive: the query in the name, the display name or the email."""
    query = query.strip().lower()
    return not query or any(query in v.lower() for v in (person.name, person.display_name, person.email))


async def add_key(store: Store, person: str, key_name: str) -> str:
    """Make a key for ``person``, store its hash and return the key (shown once)."""
    key = new_secret(OPERATOR_KEY_PREFIX)
    await store.operator_keys.add(
        OperatorKey(hash=hash_secret(key), person=person, name=key_name, created_at=now())
    )
    return key


class PeopleService:
    def __init__(self, ctx: Ctx, ops: OpsService, guests: Guests) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.ops = ops
        self.guests = guests

    # --- authentication ---------------------------------------------------------

    async def authenticate(self, key: str | None) -> Operator:
        if operator_key_ok(key, self.ctx.settings.operator_key):
            return Operator(name=MAIN_OPERATOR, main=True)
        found = await self.store.operator_keys.find(hash_secret(key)) if key else None
        person = await self.store.people.get(found.person) if found else None
        if found is None or person is None:
            raise unauthorized("operator key required")
        return Operator(
            name=found.person, main=False, key=found.name, key_hash=found.hash, admin=person.admin, audit=person.audit
        )

    async def still_valid(self, op: Operator) -> None:
        """Re-check a person's key (for long streams): removed keys stop at once."""
        if op.main:
            return
        found = await self.store.operator_keys.find(op.key_hash)
        if found is None or found.person != op.name or await self.store.people.get(op.name) is None:
            raise unauthorized("operator key required")

    def whoami(self, op: Operator) -> wire.OperatorWhoAmI:
        return wire.OperatorWhoAmI(
            operator=op.name, main=op.main, person=op.person, key=op.key or None,
            admin=op.manages_people, audit=op.reads_people_log,
        )

    # --- people (main key and admins) -------------------------------------------------

    async def list_people(self, op: Operator) -> list[wire.PersonOut]:
        """Name, display name and email for everyone. The main key and admins also get each
        person's namespace count (no titles), so they see what a remove would delete."""
        people = await self.store.people.list()
        if not op.manages_people:
            return [person_out(p) for p in people]
        counts = await self.owned_counts()
        return [person_out(p, counts.get(p.name, 0)) for p in people]

    async def directory(self, p: Principal, query: str) -> list[wire.PersonOut]:
        """For the main (admin) agent of a person's session: whom it may invite."""
        await self.ctx.identity(p)
        namespace = await self.store.namespaces.get(p.ns)
        if p.guest or namespace is None or not namespace.owner:
            raise forbidden("only the main agent of a person's session may list people")
        found = [x for x in await self.store.people.list() if matches(x, query)]
        return [wire.PersonOut(name=x.name, display_name=x.display_name, email=x.email) for x in found]

    async def owned_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for namespace in await self.store.namespaces.list():
            counts[namespace.owner] = counts.get(namespace.owner, 0) + 1
        return counts

    async def add_person(self, op: Operator, req: wire.CreatePersonRequest) -> wire.CreatePersonResponse:
        _require_people_admin(op)
        name, key_name = check_person_name(req.name), check_key_name(req.key_name)
        person = Person(
            name=name, created_at=now(), display_name=check_display_name(req.display_name),
            email=check_email(req.email),
        )
        key = await self.create(person, key_name, op.name)
        log.info("operator %s added person %s", op.name, name)
        return wire.CreatePersonResponse(name=name, key_name=key_name, key=key)

    async def create(self, person: Person, key_name: str, actor: str) -> str:
        """Add the person (never an admin) with one key. Used by the API and by
        `aichat-server person add`. A new person never inherits what an old person
        of the same name left behind."""
        name = person.name
        async with self.store.tx():
            if await self.store.people.get(name) is None:
                await self._clean_slate(name)
            await self.store.people.add(replace(person, admin=False, audit=False))
            key = await add_key(self.store, name, key_name)
        await self.ctx.hub_audit(actor, "person.add", name, detail=f"key {key_name}")
        return key

    async def update_person(self, op: Operator, name: str, req: wire.UpdatePersonRequest) -> wire.PersonOut:
        _require_people_admin(op)
        changes = {}
        if req.display_name is not None:
            changes["display_name"] = check_display_name(req.display_name)
        if req.email is not None:
            changes["email"] = check_email(req.email)
        if not changes:
            raise invalid("nothing to change: give display_name and/or email")
        person = await self.update(name, changes, op.name)
        return person_out(person)

    async def update(self, name: str, changes: dict, actor: str) -> Person:
        """Change display name and/or email. The audit names the fields, never the email."""
        async with self.store.tx():
            person = await self.store.people.get(check_person_name(name))
            if person is None:
                raise not_found("person")
            person = replace(person, **changes)
            await self.store.people.replace(person)
        fields = ", ".join(sorted(k.replace("_", " ") for k in changes)) or "nothing"
        await self.ctx.hub_audit(actor, "person.edit", name, detail=f"changed: {fields}")
        return person

    async def set_roles(self, op: Operator, name: str, req: wire.SetRolesRequest) -> wire.PersonOut:
        _require_main(op)
        roles = req.model_dump(exclude_none=True)
        if not roles:
            raise invalid("give admin and/or audit")
        return person_out(await self.grant_roles(name, roles, op.name))

    async def grant_roles(self, name: str, roles: dict[str, bool], actor: str) -> Person:
        """Main key only (API and `aichat-server person role`). ``roles``: {"admin"|"audit": on}.
        Each real change is one audit entry, e.g. ``person.audit_grant``."""
        async with self.store.tx():
            person = await self.store.people.get(check_person_name(name))
            if person is None:
                raise not_found("person")
            changed = {role: on for role, on in roles.items() if getattr(person, role) != on}
            person = replace(person, **roles)
            await self.store.people.replace(person)
        await self.ctx.notifier.publish(person_topic(name))
        for role, on in sorted(changed.items()):
            await self.ctx.hub_audit(actor, f"person.{role}_{'grant' if on else 'revoke'}", name)
        return person

    async def reset_person_keys(
        self, op: Operator, name: str, req: wire.ResetPersonKeysRequest
    ) -> wire.CreatePersonResponse:
        _require_people_admin(op)
        key_name = check_key_name(req.key_name)
        key = await self.reset_keys(name, key_name, op.name)
        log.info("operator %s reset the keys of person %s", op.name, name)
        return wire.CreatePersonResponse(name=name, key_name=key_name, key=key)

    async def reset_keys(self, name: str, key_name: str, actor: str) -> str:
        """Delete all keys of the person and make one new key; its namespaces stay.
        Used by the API and by `aichat-server person reset`."""
        check_person_name(name)
        async with self.store.tx():
            if await self.store.people.get(name) is None:
                raise not_found("person")
            for old in await self.store.operator_keys.list_for(name):
                await self.store.operator_keys.delete(name, old.name)
            key = await add_key(self.store, name, key_name)
        await self.ctx.notifier.publish(person_topic(name))  # open streams re-check their key
        for namespace in await self.store.namespaces.list():
            if namespace.owner == name:
                await self.ctx.audit(namespace.id, actor, "person.key_reset", name, detail=key_name)
        await self.ctx.hub_audit(actor, "person.key_reset", name, detail=f"new key {key_name}")
        return key

    async def hub_audit(
        self, op: Operator, limit: int, since: datetime | None, until: datetime | None
    ) -> list[wire.AuditOut]:
        """The people log: people added, edited, reset, removed, roles; migration commands.
        For the main key and persons with the audit role."""
        if not op.reads_people_log:
            raise forbidden("only the main key or a person with the audit role may read the people log")
        return await read_audit(self.store, HUB_AUDIT, limit, since, until)

    async def remove_person(self, op: Operator, name: str) -> None:
        _require_people_admin(op)
        _not_yourself(op, name, "remove yourself; ask another admin")
        await self.remove(name, op.name)
        log.info("operator %s removed person %s", op.name, name)

    async def remove(self, name: str, actor: str) -> None:
        """Remove a person and everything it has: keys first (it stops at once), then its
        namespaces, its guests in other namespaces and its invitations.
        Used by the API and by `aichat-server person remove`."""
        check_person_name(name)  # never "": that would match every legacy unowned namespace
        if await self.store.people.get(name) is None and not await self._leftovers(name):
            raise not_found("person")
        async with self.store.tx():
            for key in await self.store.operator_keys.list_for(name):
                await self.store.operator_keys.delete(name, key.name)
            await self.store.people.delete(name)
        await self.ctx.notifier.publish(person_topic(name))
        # From here on nothing new can be made for ``name`` (require_person), so one
        # pass over the namespaces finds everything. If it stops, run remove again.
        deleted = 0
        for namespace in await self.store.namespaces.list():
            if namespace.owner == name:
                await self.ops.remove_namespace(namespace)
                deleted += 1
            else:
                await self.guests.revoke_all(namespace.id, name, actor)
        await self._drop_invitations(name, actor)
        await self.store.events.delete_global_for_owner(name)
        await self.ctx.hub_audit(actor, "person.remove", name, detail=f"{deleted} namespace(s) deleted")

    async def _clean_slate(self, name: str) -> None:
        if await self._leftovers(name):
            raise DomainError(
                ErrorCode.ALREADY_EXISTS, f"person {name!r} was not fully removed; remove it again first"
            )
        await self.store.events.delete_global_for_owner(name)

    async def _leftovers(self, name: str) -> bool:
        """Anything an earlier, unfinished removal of ``name`` left behind."""
        if await self.store.invitations.list_for_person(name):
            return True
        for namespace in await self.store.namespaces.list():
            if namespace.owner == name or await live_guests(self.store, namespace.id, name):
                return True
        return False

    async def _drop_invitations(self, person: str, actor: str) -> None:
        """Delete every invitation of the person (a new person with the same name sees none)."""
        at = now()
        for inv in await self.store.invitations.list_for_person(person):
            if inv.current(at).state is InvitationState.OPEN:
                await self.ctx.audit(inv.ns, actor, "invitation.drop", f"{inv.room}:{person}", detail=inv.id)
        await self.store.invitations.delete_for_person(person)

    # --- own keys (a person) ----------------------------------------------------------

    async def my_keys(self, op: Operator) -> list[wire.KeyOut]:
        person = _require_person(op)
        keys = await self.store.operator_keys.list_for(person)
        return [wire.KeyOut(name=k.name, created_at=k.created_at) for k in keys]

    async def add_my_key(self, op: Operator, req: wire.CreateKeyRequest) -> wire.CreateKeyResponse:
        person = _require_person(op)
        key_name = check_key_name(req.name)
        key = await add_key(self.store, person, key_name)
        log.info("person %s added key %s", person, key_name)
        return wire.CreateKeyResponse(name=key_name, key=key)

    async def remove_my_key(self, op: Operator, name: str) -> None:
        person = _require_person(op)
        name = name.lower()  # key names are stored in lowercase
        async with self.store.tx():
            names = {k.name for k in await self.store.operator_keys.list_for(person)}
            if name not in names:
                raise not_found("key")
            if names == {name}:
                raise forbidden("this is your last key; add another one first")
            await self.store.operator_keys.delete(person, name)
        log.info("person %s removed key %s", person, name)


def _require_main(op: Operator) -> None:
    if not op.main:
        raise forbidden("only the main operator key may do this")


def _require_people_admin(op: Operator) -> None:
    if not op.manages_people:
        raise forbidden("only the main key or an admin may add, edit, reset or remove people")


def _not_yourself(op: Operator, name: str, what: str) -> None:
    if op.person == name:
        raise forbidden(f"you cannot {what}")


def _require_person(op: Operator) -> str:
    if op.person is None:
        raise forbidden("the main key has no keys of its own; use a person's key")
    return op.person

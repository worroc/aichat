"""`aichat-server person ...` and `aichat-server namespace set-owner`: run on the hub machine.

They open the hub's store the same way the hub does (``make_store(settings)``),
so they work while the hub runs: the hub reads people and keys from the store
on every request. Keys are printed once and stored only as hashes.
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

from . import operators
from .config import Settings
from .domain import DomainError, OperatorKey, Person
from .notify import MemoryNotifier
from .service import Services, build_services
from .service.context import now
from .service.namespaces import resolve
from .service.people import check_display_name, check_email, check_name, check_person_name
from .store import keeps_data, make_store

CLI_ACTOR = "server-cli"  # who did it, in the audit logs


class CliError(Exception):
    """A problem to print to the user (exit code 1)."""


def add_parsers(sub) -> None:
    _person_parser(sub)
    _namespace_parser(sub)


def _person_parser(sub) -> None:
    text = "manage people (operator accounts) and their keys in the hub's store"
    cmd = sub.add_parser("person", help=text, description=text)
    metavar = "{add,list,edit,role,reset,remove,import-legacy}"
    ops = cmd.add_subparsers(dest="person_action", metavar=metavar, required=True)
    add = ops.add_parser("add", help="add a person with one key; prints the key once")
    add.add_argument("name")
    add.add_argument("--key-name", default="default", help="the key's name, e.g. laptop (default: default)")
    add.add_argument("--display-name", default="", help='e.g. "Antonio Rossi"')
    add.add_argument("--email", default="", help="for notifications")
    edit = ops.add_parser("edit", help="change the display name and/or the email of a person")
    edit.add_argument("name")
    edit.add_argument("--display-name", default=None)
    edit.add_argument("--email", default=None, help='"" clears it')
    role = ops.add_parser("role", help="grant or revoke a role: admin (manages people), audit (reads the people log)")
    role.add_argument("name")
    role.add_argument("role", choices=["admin", "audit"])
    role.add_argument("state", choices=["on", "off"])
    ops.add_parser("list", help="show the people and the names of their keys")
    reset = ops.add_parser("reset", help="delete all keys of a person and make one new key; prints it once")
    reset.add_argument("name")
    reset.add_argument("--key-name", default="default", help="the new key's name (default: default)")
    remove = ops.add_parser("remove", help="remove a person: keys, owned namespaces (deleted forever), guests, invitations")
    remove.add_argument("name")
    remove.add_argument("--yes", action="store_true", help="do not ask; delete its namespaces without a question")
    legacy = ops.add_parser("import-legacy", help="store the hashes of the old operator_keys file as keys of people")
    legacy.add_argument("--map", action="append", default=[], metavar="OLD=PERSON:KEYNAME", required=True,
                        help="one old key name to a person and key name (repeatable)")
    legacy.add_argument("--file", default="", help="the old file (default: $AICHAT_OPERATOR_KEYS_FILE)")


def _namespace_parser(sub) -> None:
    text = "change who owns a namespace"
    cmd = sub.add_parser("namespace", help=text, description=text)
    ops = cmd.add_subparsers(dest="ns_action", metavar="{set-owner}", required=True)
    owner = ops.add_parser("set-owner", help="give namespaces to a person: one (NS PERSON) or all unowned")
    owner.add_argument("args", nargs="+", metavar="NS PERSON | PERSON")
    owner.add_argument("--unowned", action="store_true", help="every namespace without an owner (legacy)")


def run_person(args: argparse.Namespace) -> None:
    actions = {
        "add": _add, "list": _list, "edit": _edit, "role": _role, "reset": _reset, "remove": _remove,
        "import-legacy": _import_legacy,
    }
    _run("person", lambda services: actions[args.person_action](services, args))


def run_namespace(args: argparse.Namespace) -> None:
    _run("namespace", lambda services: _set_owner(services, args))


def _run(prog: str, action: Callable[[Services], Awaitable[None]]) -> None:
    try:
        asyncio.run(_with_services(action))
    except (CliError, DomainError, OSError) as exc:
        message = exc.message if isinstance(exc, DomainError) else str(exc)
        print(f"aichat-server {prog}: {message}", file=sys.stderr)
        raise SystemExit(1) from None


async def _with_services(action: Callable[[Services], Awaitable[None]]) -> None:
    settings = Settings()
    if not keeps_data(settings):
        raise CliError("this store keeps nothing (AICHAT_STORE=memory); run it against the hub's store")
    store = make_store(settings)
    await store.open()
    try:
        await action(build_services(store, MemoryNotifier(), settings))
    finally:
        await store.close()


async def _add(services: Services, args: argparse.Namespace) -> None:
    name, key_name = check_person_name(args.name), check_name(args.key_name, "key name")
    person = Person(
        name=name, created_at=now(), display_name=check_display_name(args.display_name),
        email=check_email(args.email),
    )
    key = await services.people.create(person, key_name, CLI_ACTOR)
    print(f"operator key {key_name!r} of {name} (shown once; give it over a private channel):\n{key}")
    print("they put it in ~/.config/aichat/operator_key or $AICHAT_OPERATOR_KEY; the hub keeps only its hash")


async def _edit(services: Services, args: argparse.Namespace) -> None:
    changes = {}
    if args.display_name is not None:
        changes["display_name"] = check_display_name(args.display_name)
    if args.email is not None:
        changes["email"] = check_email(args.email)
    if not changes:
        raise CliError("nothing to change: give --display-name and/or --email")
    person = await services.people.update(args.name, changes, CLI_ACTOR)
    print(f"{person.name}: {person.display_name or '-'} <{person.email or '-'}>")


ROLE_TEXT = {"admin": "admin (manages people)", "audit": "audit (reads the people log)"}


async def _role(services: Services, args: argparse.Namespace) -> None:
    person = await services.people.grant_roles(args.name, {args.role: args.state == "on"}, CLI_ACTOR)
    has = "has" if getattr(person, args.role) else "does not have"
    print(f"{person.name} {has} the role {ROLE_TEXT[args.role]}")


async def _reset(services: Services, args: argparse.Namespace) -> None:
    key_name = check_name(args.key_name, "key name")
    key = await services.people.reset_keys(check_person_name(args.name), key_name, CLI_ACTOR)
    print(f"all old keys of {args.name} are deleted; their namespaces stay.")
    print(f"new operator key {key_name!r} of {args.name} (shown once; give it over a private channel):\n{key}")


async def _list(services: Services, _: argparse.Namespace) -> None:
    store = services.ctx.store
    counts = await services.people.owned_counts()
    for person in await store.people.list():
        keys = ", ".join(k.name for k in await store.operator_keys.list_for(person.name))
        about = " ".join(x for x in (person.display_name, f"<{person.email}>" if person.email else "") if x)
        admin = "".join(f"  {role}" for role in ("admin", "audit") if getattr(person, role))
        about = f"  {about}" if about else ""
        print(f"{person.name}{admin}{about}  keys: {keys or '-'}  namespaces: {counts.get(person.name, 0)}")


async def _remove(services: Services, args: argparse.Namespace) -> None:
    owned = (await services.people.owned_counts()).get(args.name, 0) if args.name else 0
    if owned and not args.yes:
        print(f"{args.name} owns {owned} namespace(s). Removing {args.name} deletes them FOREVER,")
        print("with every agent, room and message. Lost keys? Use `person reset` instead.")
        if input(f"type {args.name} to remove: ").strip() != args.name:
            raise CliError("not removed")
    await services.people.remove(args.name, CLI_ACTOR)
    print(f"removed {args.name}: keys, owned namespaces, guests and open invitations")


def _parse_map(raw: list[str]) -> dict[str, tuple[str, str]]:
    mapping: dict[str, tuple[str, str]] = {}
    for item in raw:
        old, _, target = item.partition("=")
        person, _, key_name = target.partition(":")
        if not old or not person or not key_name:
            raise CliError(f"bad --map {item!r}: use OLD=PERSON:KEYNAME")
        mapping[old] = (check_person_name(person), check_name(key_name, "key name"))
    return mapping


async def _import_legacy(services: Services, args: argparse.Namespace) -> None:
    path = Path(args.file or services.ctx.settings.operator_keys_file).expanduser()
    entries = operators.read(path)
    if not entries:
        raise CliError(f"{path}: no keys found")
    mapping = _parse_map(args.map)
    for old in sorted(set(entries) - set(mapping)):
        print(f"skipped {old}: not in --map")
    for old in sorted(set(mapping) - set(entries)):
        print(f"skipped --map {old}: not in {path}")
    for old in sorted(set(entries) & set(mapping)):
        person, key_name = mapping[old]
        done = await _import_one(services, entries[old], person, key_name)
        print(f"{'imported' if done else 'already imported'} {old} as {person}:{key_name}")


async def _import_one(services: Services, digest: str, person: str, key_name: str) -> bool:
    """Store one old key; False when it is stored already under this person and key name."""
    store = services.ctx.store
    async with store.tx():
        found = await store.operator_keys.find(digest)
        if found is not None and (found.person, found.name) == (person, key_name):
            return False
        if found is not None:
            raise CliError(f"this key is stored already as {found.person}:{found.name}")
        if await store.people.get(person) is None:
            await store.people.add(Person(name=person, created_at=now()))
        await store.operator_keys.add(OperatorKey(hash=digest, person=person, name=key_name, created_at=now()))
    await services.ctx.hub_audit(CLI_ACTOR, "person.import_legacy", person, detail=f"key {key_name}")
    return True


async def _set_owner(services: Services, args: argparse.Namespace) -> None:
    store = services.ctx.store
    if args.unowned:
        if len(args.args) != 1:
            raise CliError("use: namespace set-owner --unowned PERSON")
        targets, person = [n for n in await store.namespaces.list() if not n.owner], args.args[0]
    else:
        if len(args.args) != 2:
            raise CliError("use: namespace set-owner NS PERSON")
        targets, person = [await resolve(store, args.args[0])], args.args[1]
    if await store.people.get(person) is None:
        raise CliError(f"no person {person!r}; add it first (person add or import-legacy)")
    async with store.tx():
        for namespace in targets:
            await store.namespaces.replace(replace(namespace, owner=person))
    if targets:  # a count, no titles: the main key sees no namespace
        await services.ctx.hub_audit(CLI_ACTOR, "namespace.set_owner", person, detail=f"{len(targets)} namespace(s)")
    for namespace in targets:
        print(f"{namespace.handle or namespace.id} ({namespace.title or 'untitled'}) -> {person}")
    if not targets:
        print("no namespace changed")

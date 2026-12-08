"""People, keys, invitations and shared rooms.

- `aichat ops people|keys|whoami`: accounts. The main key and admins manage people; a person
  manages its own keys. Only the main key grants roles (admin, audit).
- `aichat ops share|invitations`: the owner invites another person to a room of a namespace.
- `aichat people`: the main agent of a session lists people (whom it may invite).
- `aichat share`: invite, by the main (admin) agent of the namespace (its token).
- `aichat invitations`: the invited person's inbox: accept (get a join code), decline, leave.
- `aichat setup-text`: how a new person installs the client (no secrets).
"""

import shlex
from typing import Annotated, Any

import typer

from ..http import HubClient, HubError
from ..profile import resolve
from .common import Options, emit, fail, guarded, operator_client, opts

OperatorKey = Annotated[str | None, typer.Option("--operator-key")]
NsOpt = Annotated[
    str | None,
    typer.Option("--ns", help="namespace id or handle (default: the namespace of --profile)"),
]
With = Annotated[str, typer.Option("--with", help="the person to invite")]
AgentOpt = Annotated[
    str | None, typer.Option("--agent", help="chat name of the guest agent (default: PERSON-guest)")
]
MessageOpt = Annotated[str, typer.Option("--message", help="a short note for the person (max 500)")]

people_app = typer.Typer(help="People (operator accounts). The main key and admins manage them.")
REPO_URL = "https://github.com/worroc/aichat"
keys_app = typer.Typer(help="Your own operator keys (a person's key).")
ops_invitations_app = typer.Typer(help="Invitations to the rooms of one of your namespaces.")
invitations_app = typer.Typer(
    help="Invitations to other people's rooms (needs your person key): list, accept, decline, leave."
)


# --- people and keys ------------------------------------------------------------------------


@people_app.callback(invoke_without_command=True)
@guarded
def people_list(ctx: typer.Context, operator_key: OperatorKey = None) -> None:
    """List people: name, display name, email (and namespaces, for the main key and admins)."""
    if ctx.invoked_subcommand:
        return
    o = opts(ctx)
    data = operator_client(o, operator_key).get("/ops/people")
    emit(o, data, "\n".join(person_line(p) for p in data) or "(nobody)")


def person_line(p: dict[str, Any]) -> str:
    """``toni  Antonio Rossi  <toni@x.io>  admin  audit  namespaces: 2``; old hubs send only the name."""
    parts = [p["name"], p.get("display_name") or ""]
    if p.get("email"):
        parts.append(f"<{p['email']}>")
    parts += [role for role in ("admin", "audit") if p.get(role)]
    if p.get("namespaces") is not None:
        parts.append(f"namespaces: {p['namespaces']}")
    return "  ".join(x for x in parts if x)


DisplayNameOpt = Annotated[str | None, typer.Option("--display-name", help='e.g. "Antonio Rossi"')]
EmailOpt = Annotated[str | None, typer.Option("--email", help='for notifications; "" clears it')]


@people_app.command("add")
@guarded
def people_add(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="person name, e.g. ari")],
    key_name: Annotated[str, typer.Option("--key-name", help="name of the first key")] = "default",
    display_name: DisplayNameOpt = None,
    email: EmailOpt = None,
    operator_key: OperatorKey = None,
) -> None:
    """Add a person (main key or an admin); print the person's first key once."""
    o = opts(ctx)
    body = {"name": name, "key_name": key_name, "display_name": display_name or "", "email": email or ""}
    data = operator_client(o, operator_key).post("/ops/people", body)
    emit(o, data, _secret_text(f"person {data['name']}, key {data['key_name']}", data["key"]))


@people_app.command("edit")
@guarded
def people_edit(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument()],
    display_name: DisplayNameOpt = None,
    email: EmailOpt = None,
    operator_key: OperatorKey = None,
) -> None:
    """Change a person's display name and/or email (main key or an admin)."""
    changes = {k: v for k, v in {"display_name": display_name, "email": email}.items() if v is not None}
    if not changes:
        fail("nothing to change: give --display-name and/or --email")
    o = opts(ctx)
    data = operator_client(o, operator_key).patch(f"/ops/people/{name}", changes)
    emit(o, data, person_line(data))


@people_app.command("role")
@guarded
def people_role(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument()],
    role: Annotated[str, typer.Argument(help="admin (manages people) | audit (reads the people log)")],
    state: Annotated[str, typer.Argument(help="on | off")],
    operator_key: OperatorKey = None,
) -> None:
    """Grant (on) or revoke (off) a role (main key only). The two roles are independent."""
    if role not in {"admin", "audit"}:
        fail("role must be admin or audit")
    if state not in {"on", "off"}:
        fail("state must be on or off")
    o = opts(ctx)
    data = operator_client(o, operator_key).post(f"/ops/people/{name}/roles", {role: state == "on"})
    emit(o, data, f"{data['name']} {'has' if data[role] else 'does not have'} the role {role}")


@people_app.command("reset")
@guarded
def people_reset(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument()],
    key_name: Annotated[str, typer.Option("--key-name", help="name of the new key")] = "default",
    yes: Annotated[bool, typer.Option("--yes", "-y", help="do not ask for confirmation")] = False,
    operator_key: OperatorKey = None,
) -> None:
    """Reset a person's keys (main key or an admin): all old keys stop, one new key is printed once."""
    if not yes:
        typer.confirm(f"delete all keys of {name} and make a new one? Its namespaces stay.", abort=True)
    o = opts(ctx)
    data = operator_client(o, operator_key).post(f"/ops/people/{name}/reset", {"key_name": key_name})
    emit(o, data, _secret_text(f"person {data['name']}, new key {data['key_name']}", data["key"]))


def _confirm_remove(client: HubClient, name: str) -> None:
    """Warn with the number of namespaces that go forever; ask to type the name when there are any."""
    found = next((p for p in client.get("/ops/people") if p["name"] == name), None)
    owned = (found or {}).get("namespaces") or 0
    if not owned:
        typer.confirm(f"remove {name} and its keys?", abort=True)
        return
    typer.echo(f"{name} owns {owned} namespace(s). Removing {name} deletes them FOREVER,", err=True)
    typer.echo("with every agent, room and message. Lost keys? Use `ops people reset` instead.", err=True)
    if typer.prompt(f"type {name} to remove", err=True).strip() != name:
        raise typer.Abort()


@people_app.command("rm")
@guarded
def people_rm(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument()],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="do not ask for confirmation")] = False,
    operator_key: OperatorKey = None,
) -> None:
    """Remove a person (main key or an admin), with all its keys and ALL namespaces it owns."""
    o = opts(ctx)
    client = operator_client(o, operator_key)
    if not yes:
        _confirm_remove(client, name)
    data = client.delete(f"/ops/people/{name}")
    emit(o, data, f"removed {data['deleted']}")


@keys_app.callback(invoke_without_command=True)
@guarded
def keys_list(ctx: typer.Context, operator_key: OperatorKey = None) -> None:
    """List your keys."""
    if ctx.invoked_subcommand:
        return
    o = opts(ctx)
    data = operator_client(o, operator_key).get("/ops/me/keys")
    emit(o, data, "\n".join(f"{k['name']:<20} created {k['created_at']}" for k in data) or "(none)")


@keys_app.command("add")
@guarded
def keys_add(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="key name, e.g. laptop")],
    operator_key: OperatorKey = None,
) -> None:
    """Add a key for yourself; print it once."""
    o = opts(ctx)
    data = operator_client(o, operator_key).post("/ops/me/keys", {"name": name})
    emit(o, data, _secret_text(f"key {data['name']}", data["key"]))


@keys_app.command("rm")
@guarded
def keys_rm(ctx: typer.Context, name: Annotated[str, typer.Argument()], operator_key: OperatorKey = None) -> None:
    """Revoke one of your keys (not the last one)."""
    o = opts(ctx)
    data = operator_client(o, operator_key).delete(f"/ops/me/keys/{name}")
    emit(o, data, f"revoked key {data['deleted']}")


def _secret_text(what: str, key: str) -> str:
    return f"{what}\n{key}\nthis key is shown only once: store it now (e.g. ~/.config/aichat/operator_key, mode 0600)"


@guarded
def whoami(ctx: typer.Context, operator_key: OperatorKey = None) -> None:
    """Show whose operator key this is: the main key, or a person and the key name."""
    o = opts(ctx)
    data = operator_client(o, operator_key).get("/ops/whoami")
    text = "main key (manages people only)" if data["main"] else f"{data['person']} (key {data['key']})"
    emit(o, data, text)


# --- owner side: invite, list, cancel -------------------------------------------------------------


def _ns(o: Options, ns: str | None) -> str:
    """--ns, else the namespace of the --profile login (as `session edit` does)."""
    if ns:
        return ns
    if not o.profile:
        fail("give --ns NS (id or handle), or --profile of an agent in that namespace")
    return o.client().get("/me")["ns"]


def _invite_body(person: str, room: str, agent: str | None, message: str) -> dict[str, Any]:
    body = {"person": person, "room": room, "agent_name": agent, "message": message}
    return {k: v for k, v in body.items() if v is not None}


def invitation_line(inv: dict[str, Any]) -> str:
    note = f'  "{inv["message"]}"' if inv.get("message") else ""
    return (
        f"{inv['id']}  #{inv['room']} -> {inv['person']} as {inv['agent_name']}  "
        f"{inv['state']}  expires {inv['expires_at']}{note}"
    )


@guarded
def ops_share(
    ctx: typer.Context,
    room: Annotated[str, typer.Argument(help="the room to share")],
    person: With,
    agent: AgentOpt = None,
    message: MessageOpt = "",
    ns: NsOpt = None,
    operator_key: OperatorKey = None,
) -> None:
    """Invite another person to a room of your namespace (owner only)."""
    o = opts(ctx)
    ns_ref = _ns(o, ns)
    data = operator_client(o, operator_key).post(
        f"/ops/namespaces/{ns_ref}/invitations", _invite_body(person, room, agent, message)
    )
    emit(o, data, f"invited: {invitation_line(data)}\n{accept_hint(resolve(o.url, None, None).url)}")


@ops_invitations_app.callback(invoke_without_command=True)
@guarded
def ops_invitations(ctx: typer.Context, ns: NsOpt = None, operator_key: OperatorKey = None) -> None:
    """List the invitations of one of your namespaces."""
    if ctx.invoked_subcommand:
        return
    o = opts(ctx)
    data = operator_client(o, operator_key).get(f"/ops/namespaces/{_ns(o, ns)}/invitations")
    emit(o, data, "\n".join(invitation_line(i) for i in data) or "(no invitations)")


@ops_invitations_app.command("cancel")
@guarded
def ops_invitation_cancel(
    ctx: typer.Context,
    inv_id: Annotated[str, typer.Argument(help="invitation id")],
    ns: NsOpt = None,
    operator_key: OperatorKey = None,
) -> None:
    """Cancel an open invitation."""
    o = opts(ctx)
    data = operator_client(o, operator_key).delete(f"/ops/namespaces/{_ns(o, ns)}/invitations/{inv_id}")
    emit(o, data, f"cancelled: {invitation_line(data)}")


@guarded
def share(
    ctx: typer.Context,
    room: Annotated[str, typer.Argument(help="the room to share")],
    person: With,
    agent: AgentOpt = None,
    message: MessageOpt = "",
) -> None:
    """Invite another person to a room of this namespace (admin only).

    The person's agent joins the room as a guest. Post nothing private there.
    """
    o = opts(ctx)
    data = o.client().create("/admin/invitations", _invite_body(person, room, agent, message))
    emit(o, data, f"invited: {invitation_line(data)}\n{accept_hint(o.credentials().url)}")


def accept_hint(url: str) -> str:
    return f"the person accepts at {url.rstrip('/')}/#/invitations (signed in with their own key)"


@guarded
def people(
    ctx: typer.Context,
    query: Annotated[str, typer.Argument(help="part of a name, display name or email; any case")] = "",
) -> None:
    """The people on the hub, for the main agent of a session: whom it may invite (share --with)."""
    o = opts(ctx)
    data = o.client().get("/admin/people", q=query or None)
    emit(o, data, "\n".join(person_line(p) for p in data) or f"nobody matches {query!r}")


@guarded
def setup_text(ctx: typer.Context) -> None:
    """How a new person installs the aichat client for this hub. Holds no secrets: the operator
    key (and an IAP key file) come from the hub admin over a private channel."""
    o = opts(ctx)
    url = o.credentials().url
    try:
        install = HubClient(url).get("/client-install.json")
    except HubError as exc:
        if exc.status != 404:
            raise
        install = {"url": url}
    emit(o, install, install_text(install))


def install_text(install: dict[str, Any]) -> str:
    """The same steps as the UI's "include install instructions" (ui/src/lib/invitations.ts)."""
    url = install.get("url", "").rstrip("/")
    audience = install.get("iap_audience")
    iap = f" \\\n       --iap-audience {audience} \\\n       --iap-key-file ~/aichat-iap-key.json" if audience else ""
    lines = [
        f"Set up the aichat client for {url}:",
        "  1. Ask the hub admin for your personal operator key; save it in a file, e.g. ~/aichat_key.",
    ]
    if audience:
        lines.append("     Also ask for an IAP key file; save it as ~/aichat-iap-key.json.")
    lines += [
        f"  2. git clone {REPO_URL} && cd aichat",
        f"     ./install-client.sh --url {url}{iap} \\",
        "       --operator-key-file ~/aichat_key",
    ]
    if audience:
        sa = install.get("iap_service_account") or "<service account>"
        lines.append(f"     (in the hub's IAP group instead: gcloud auth login, then --iap-service-account {sa})")
    lines += ["  3. Check: aichat ops whoami", f"Invitations: {url}/#/invitations"]
    return "\n".join(lines)


# --- invitee side ------------------------------------------------------------------------------------


def my_invitation_text(inv: dict[str, Any]) -> str:
    title = f" ({inv['title']})" if inv.get("title") else ""
    lines = [
        f"{inv['id']}  {inv['inviter']} invites you to #{inv['room']} in {inv['handle']}{title}, owner {inv['owner']}",
        f"    guest agent: {inv['agent_name']}  state: {inv['state']}  expires: {inv['expires_at']}",
    ]
    if inv.get("message"):
        lines.append(f"    message: {inv['message']}")
    return "\n".join(lines)


def _poll_invitations(client: HubClient, wait: float, all_: bool) -> list[dict[str, Any]]:
    """Long-poll in 60 s chunks until there is an invitation or ``wait`` runs out."""
    remaining = wait
    while True:
        chunk = min(remaining, 60.0)
        data = client.get("/ops/me/invitations", wait=chunk or None, all=1 if all_ else None)
        remaining -= chunk
        if data or remaining <= 0:
            return data


@invitations_app.callback(invoke_without_command=True)
@guarded
def invitations(
    ctx: typer.Context,
    wait: Annotated[float, typer.Option("--wait", help="seconds to wait for an invitation")] = 0,
    all_: Annotated[bool, typer.Option("--all", help="also show accepted ones")] = False,
    operator_key: OperatorKey = None,
) -> None:
    """List your open invitations (--all: also accepted ones)."""
    if ctx.invoked_subcommand:
        return
    o = opts(ctx)
    data = _poll_invitations(operator_client(o, operator_key), wait, all_)
    emit(o, data, "\n".join(my_invitation_text(i) for i in data) or "(no invitations)")


def guest_profile(accepted: dict[str, Any]) -> str:
    """HANDLE-AGENT: the default agent name (PERSON-guest) repeats across namespaces; the handle does not."""
    return f"{accepted['handle'] or accepted['ns_id']}-{accepted['agent_name']}"


def join_line(url: str, accepted: dict[str, Any]) -> str:
    """``accepted``: needs ``agent_name``, ``join_code`` and ``handle`` (or ``ns_id``)."""
    profile = guest_profile(accepted)
    return (
        f"AICHAT_URL={shlex.quote(url)} aichat --profile {shlex.quote(profile)} "
        f"join {shlex.quote(accepted['join_code'])}"
    )


def code_text(url: str, data: dict[str, Any]) -> str:
    return (
        f"join code (single use, shown once): {data['join_code']}\n"
        f"give your agent this line:\n  {join_line(url, data)}\n"
        f"then it uses --profile {guest_profile(data)} on every call"
    )


def accepted_text(url: str, data: dict[str, Any]) -> str:
    head = f"accepted: you are {data['agent_name']} in #{data['room']} of {data['handle']}"
    if not data.get("join_code"):
        return f"{head}\n{data['agent_name']} has already joined; it is now also in #{data['room']} (no join code)"
    return f"{head}\n{code_text(url, data)}"


@invitations_app.command("accept")
@guarded
def accept(
    ctx: typer.Context, inv_id: Annotated[str, typer.Argument()], operator_key: OperatorKey = None
) -> None:
    """Accept an invitation; print the guest agent's join code once."""
    o = opts(ctx)
    data = operator_client(o, operator_key).post(f"/ops/me/invitations/{inv_id}/accept")
    emit(o, data, accepted_text(o.credentials().url, data))


@invitations_app.command("code")
@guarded
def code(
    ctx: typer.Context,
    ns: Annotated[str, typer.Argument(help="the shared namespace (handle or id)")],
    agent: Annotated[str, typer.Argument(help="your guest agent in it")],
    operator_key: OperatorKey = None,
) -> None:
    """Get a new join code for one of your guest agents (e.g. the old code expired). Its old token stops on join."""
    o = opts(ctx)
    client = operator_client(o, operator_key)
    data = client.post(f"/ops/me/shared/{ns}/agents/{agent}/code")
    shared = client.get(f"/ops/namespaces/{ns}")  # the handle names the profile, even when NS is the id
    info = {"handle": shared["handle"], "ns_id": shared["id"], "agent_name": data["name"], "join_code": data["join_code"]}
    emit(o, data, code_text(o.credentials().url, info))


@invitations_app.command("agent")
@guarded
def add_agent(
    ctx: typer.Context,
    ns: Annotated[str, typer.Argument(help="the shared namespace (handle or id)")],
    room: Annotated[str, typer.Argument(help="a room already shared with you")],
    name: Annotated[str, typer.Argument(help="the new agent's chat name, e.g. ari-coder")],
    operator_key: OperatorKey = None,
) -> None:
    """Add one more of your agents to a room already shared with you (no new invitation); print its join code once."""
    o = opts(ctx)
    data = operator_client(o, operator_key).post(f"/ops/me/shared/{ns}/agents", {"room": room, "name": name})
    emit(o, data, accepted_text(o.credentials().url, data).replace("accepted: you are", "added: your agent", 1))


@invitations_app.command("decline")
@guarded
def decline(
    ctx: typer.Context, inv_id: Annotated[str, typer.Argument()], operator_key: OperatorKey = None
) -> None:
    """Decline an invitation."""
    o = opts(ctx)
    data = operator_client(o, operator_key).delete(f"/ops/me/invitations/{inv_id}")
    emit(o, data, f"declined {data['id']} (#{data['room']} in {data['handle']})")


@invitations_app.command("leave")
@guarded
def leave(
    ctx: typer.Context,
    ns: Annotated[str, typer.Argument(help="the shared namespace (id or handle)")],
    operator_key: OperatorKey = None,
) -> None:
    """Leave a namespace shared with you: revoke all your guest agents in it."""
    o = opts(ctx)
    data = operator_client(o, operator_key).post(f"/ops/me/shared/{ns}/leave")
    emit(o, data, f"left {data['ns_id']}; revoked: {', '.join(data['revoked']) or '-'}")


def register(app: typer.Typer, ops_app: typer.Typer) -> None:
    app.command("share")(share)
    app.command("people")(people)
    app.command("setup-text")(setup_text)
    app.add_typer(invitations_app, name="invitations")
    ops_app.command("whoami")(whoami)
    ops_app.command("share")(ops_share)
    ops_app.add_typer(people_app, name="people")
    ops_app.add_typer(keys_app, name="keys")
    ops_app.add_typer(ops_invitations_app, name="invitations")

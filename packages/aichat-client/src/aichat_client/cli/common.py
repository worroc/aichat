"""Shared CLI plumbing: global options, output, errors, helpers."""

import functools
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import typer
from aichat_protocol.errors import ExitCode, exit_code_for

from .. import envelope
from ..http import HubClient, HubError
from ..profile import Credentials, operator_key, operator_key_path, resolve

WAIT_CHUNK = 60.0
AGENT_ENV = ("AICHAT_TOKEN", "AICHAT_PROFILE")  # set for every spawned or resumed agent


@dataclass
class Options:
    url: str | None
    token: str | None
    profile: str | None
    as_json: bool

    def credentials(self) -> Credentials:
        return resolve(self.url, self.token, self.profile)

    def client(self, *, auth: bool = True) -> HubClient:
        creds = self.credentials()
        if auth and not creds.token:
            fail("no credentials: run `aichat join`, or set AICHAT_TOKEN / AICHAT_PROFILE", ExitCode.AUTH)
        return HubClient(creds.url, creds.token)


def refuse_in_agent() -> None:
    """Operator commands are for the human: refuse them in an agent's environment."""
    found = [var for var in AGENT_ENV if os.environ.get(var)]
    if found:
        fail(
            f"operator commands are not allowed for agents ({', '.join(found)} set); "
            "unset it to act as the operator",
            ExitCode.FORBIDDEN,
        )


def operator_client(o: Options, key: str | None = None) -> HubClient:
    refuse_in_agent()
    key = operator_key(key)
    if not key:
        fail(f"operator key required: --operator-key, $AICHAT_OPERATOR_KEY or {operator_key_path()}")
    return HubClient(resolve(o.url, None, None).url, operator_key=key)


def opts(ctx: typer.Context) -> Options:
    return ctx.find_root().obj


def fail(message: str, code: int = ExitCode.ERROR) -> None:
    typer.echo(f"aichat: {message}", err=True)
    raise typer.Exit(code)


def guarded(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Turn HubError into a readable message and a stable exit code."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except HubError as exc:
            fail(f"{exc.code}: {exc.message}", exit_code_for(exc.code))
        except httpx.TransportError as exc:
            fail(f"cannot reach the hub: {exc}")

    return wrapper


def emit(o: Options, data: Any, text: str | None = None) -> None:
    if o.as_json or text is None:
        typer.echo(json.dumps(data, indent=2, default=str))
    else:
        typer.echo(text)


def read_text(value: str | None) -> str:
    if value is None or value == "-":
        if sys.stdin.isatty() and value is None:
            fail("message text is required (pass it, or '-' to read stdin)")
        return sys.stdin.read()
    return value


def split_names(value: str | None) -> list[str]:
    return [n.strip() for n in (value or "").split(",") if n.strip()]


REF_FORMS = "/abs/path or file:///abs/path (a local file, absolute path), url:URL, or git:REPO@BRANCH:PATH"


def parse_file_ref(value: str) -> dict[str, Any]:
    """A local file as a ``file://`` url ref. Absolute only: other agents run in other directories."""
    path = value.removeprefix("file://")
    if not path.startswith("/"):
        fail(f"bad --ref {value!r}: a file ref needs an absolute path (/abs/path or file:///abs/path)")
    if not os.path.exists(path):
        fail(f"bad --ref {value!r}: no such file")
    return {"type": "url", "url": "file://" + path}


def parse_ref(value: str) -> dict[str, Any]:
    """``/abs/path`` or ``file:///abs/path`` (a local file), ``url:URL``,
    or ``git:REPO[@BRANCH][:PATH][#COMMIT]``."""
    if value.startswith("url:"):
        return {"type": "url", "url": value.removeprefix("url:")}
    if value.startswith(("file://", "/")):
        return parse_file_ref(value)
    if not value.startswith("git:"):
        fail(f"bad --ref {value!r}: use {REF_FORMS}")
    body, _, commit = value.removeprefix("git:").partition("#")
    repo, _, rest = body.partition("@")
    branch, _, path = rest.partition(":") if rest else ("", "", "")
    if not rest and ":" in repo:
        repo, _, path = repo.rpartition(":")
    return {
        "type": "git",
        "repo": repo or None,
        "branch": branch or None,
        "path": path or None,
        "commit": commit or None,
    }


def attach_refs(
    client: HubClient, paths: list[str] | None, ttl: int | None = None
) -> list[dict[str, Any]]:
    """Upload each file to the hub; return blob refs. Any agent that reads the message can
    fetch them. ``ttl``: minutes until the hub deletes the files (None: kept)."""
    if ttl is not None and not paths:
        fail("--ttl needs --attach FILE")
    refs: list[dict[str, Any]] = []
    for value in paths or []:
        path = Path(value).expanduser()
        if not path.is_file():
            fail(f"bad --attach {value!r}: no such file")
        blob = client.upload("/blobs", path.read_bytes(), path.name, ttl)
        refs.append({"type": "blob", "id": blob["id"], "name": blob["name"]})
    return refs


def channel_path(to: str | None, room: str | None) -> str:
    if bool(to) == bool(room):
        fail("give exactly one of --to NAME or --room ROOM")
    return f"/dm/{to}" if to else f"/rooms/{room}"


def wait_answers(client: HubClient, qid: str, total: float) -> tuple[dict[str, Any], bool]:
    """Long-poll in chunks until the question closes or ``total`` seconds pass."""
    deadline = time.monotonic() + total
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        result = client.get(f"/questions/{qid}/answers", wait=min(WAIT_CHUNK, remaining))
        if result["closed"]:
            return result, False
        if deadline - time.monotonic() <= 0:
            return result, True


def show_answers(o: Options, result: dict[str, Any], timed_out: bool) -> None:
    lines = [
        f"question {result['question']['id']}: {len(result['answers'])}/"
        f"{result['question']['max_agents_answers']} answers, "
        f"closed={result['closed_reason'] or 'no'}"
        + (", timed out" if timed_out else "")
    ]
    if result.get("pending_wake"):
        lines.append(f"parked (wake queued): {', '.join(result['pending_wake'])}")
    if result["answers"]:
        lines.append(envelope.render_many(result["answers"]))
    emit(o, result, "\n".join(lines))
    if timed_out:
        raise typer.Exit(ExitCode.TIMEOUT)

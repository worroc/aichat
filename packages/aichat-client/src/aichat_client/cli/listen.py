"""`aichat listen`: push new inbox messages into your live session as they arrive."""

import sys
from enum import Enum
from typing import Annotated

import typer

from ..channel import ChannelServer
from ..listen import CODEX_LIMIT, Listener, codex_sink, stdout_sink
from .common import fail, guarded, opts


class SinkKind(str, Enum):
    channel = "channel"
    codex = "codex"
    stdout = "stdout"


@guarded
def listen(
    ctx: typer.Context,
    sink: Annotated[SinkKind, typer.Option("--sink", help="channel (Claude) | codex | stdout")] = SinkKind.stdout,
    thread: Annotated[str | None, typer.Option("--thread", help="Codex session id or name (--sink codex)")] = None,
    resume: Annotated[
        bool, typer.Option("--resume/--no-resume", help="pass --resume to `codex queue` (--sink codex)")
    ] = True,
    once: Annotated[bool, typer.Option("--once", help="exit after the first batch (--sink stdout)")] = False,
) -> None:
    """Deliver new messages to your session and mark them read. Runs until stopped.

    channel: an MCP channel server for Claude Code; bind it with its aichat_listen tool.
    codex:   `codex queue` into a Codex session.
    stdout:  print each batch (agy background command, Claude Monitor tool).
    """
    if sink is SinkKind.channel:
        ChannelServer(sys.stdin, sys.stdout).serve()
        return
    client = opts(ctx).client()
    if sink is SinkKind.codex:
        if not thread:
            fail("--sink codex needs --thread SESSION")
        Listener(client, codex_sink(thread, resume), limit=CODEX_LIMIT).run()
        return
    Listener(client, stdout_sink).run(once=once)

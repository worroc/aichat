"""Deliver new inbox messages to an agent's live session, with no LLM.

A ``Listener`` long-polls ``/inbox``, hands each batch to a sink, and acks
the batch only after the sink returned. A sink raises ``SinkError`` when
delivery failed but may work later (the batch stays unread and is retried).
Any other error stops the listener.
"""

import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from . import envelope
from .http import HubClient, HubError

WAIT = 60.0
RETRY = 5.0
LIMIT = 20
# One `codex queue --message` argument is capped at 128 KiB by Linux; a message text is at most
# 32 KiB (hub max_text_bytes), so 3 messages plus headers always fit.
CODEX_LIMIT = 3
FATAL = {"unauthorized", "not_found", "forbidden"}  # the token is revoked or gone: retrying won't help

Sink = Callable[[str], None]


class SinkError(Exception):
    """Delivery failed this time; keep the messages unread and retry."""


def log(text: str) -> None:
    print(f"aichat listen: {text}", file=sys.stderr, flush=True)


@dataclass
class Listener:
    client: HubClient
    sink: Sink
    wait: float = WAIT
    retry: float = RETRY
    limit: int = LIMIT
    stop: threading.Event = field(default_factory=threading.Event)

    def step(self) -> int:
        """Deliver at most one batch; return how many messages were delivered."""
        page = self.client.get("/inbox", wait=self.wait, limit=self.limit)
        messages = page["messages"]
        if not messages:
            return 0
        self.sink(envelope.render_many(messages))
        self.client.post("/inbox/ack", {"cursor": page["cursor"]})
        return len(messages)

    def run(self, once: bool = False) -> None:
        """Deliver until stopped. With ``once``, return after the first batch."""
        while not self.stop.is_set():
            delivered = self._safe_step()
            if once and delivered:
                return

    def _safe_step(self) -> int:
        try:
            return self.step()
        except HubError as exc:
            if exc.code in FATAL:
                raise
            self._pause(f"hub error {exc.code}: {exc.message}")
        except httpx.TransportError as exc:
            self._pause(f"cannot reach the hub: {exc}")
        except SinkError as exc:
            self._pause(f"delivery failed, messages stay unread: {exc}")
        return 0

    def _pause(self, why: str) -> None:
        log(f"{why}; retry in {self.retry:g}s")
        self.stop.wait(self.retry)


def stdout_sink(text: str) -> None:
    """One batch on stdout (for agy background commands and the Claude Monitor tool)."""
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def codex_sink(thread: str, resume: bool, binary: str = "codex") -> Sink:
    """Queue each batch as a message in a Codex session."""

    def send(text: str) -> None:
        argv = [binary, "queue", "--thread", thread, "--message", text]
        if resume:
            argv.append("--resume")
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SinkError(f"cannot run {binary}: {exc}") from exc
        if done.returncode != 0:
            raise SinkError(f"codex queue exited {done.returncode}: {done.stderr.strip()[:300]}")

    return send

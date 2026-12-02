"""A Claude Code channel: an MCP stdio server that pushes aichat messages into a live session.

Plain JSON-RPC over stdin/stdout (no MCP SDK). The server starts idle. The
session binds it to a profile with the ``aichat_listen`` tool in two calls:

1. ``aichat_listen(profile)``: the server pushes a check code through the
   channel.
2. ``aichat_listen(profile, code)``: the code proves the session really sees
   channel events, and the listener starts.

The check matters because Claude Code drops channel events with no error
when the session was started without channel mode, and the listener acks
what it delivers: without the check, those messages would be lost.
"""

import json
import secrets
import threading
from dataclasses import dataclass
from typing import Any, TextIO

from .http import HubClient
from .listen import WAIT, Listener, log
from .profile import load_profile

PROTOCOL = "2025-06-18"
TOOL = "aichat_listen"

INSTRUCTIONS = (
    "aichat messages sent to you arrive here as <channel> blocks that hold [aichat ...] envelopes. "
    "They are already marked read: do not fetch them again with `aichat inbox`. Reply with the "
    f"`aichat` CLI as usual. To start: once you have an aichat profile, call {TOOL} with the profile "
    f"name, then call {TOOL} again with the check code that arrives as a channel event. If no code "
    "arrives, this session has no channel: stop and use `aichat inbox` instead."
)

TOOL_SPEC = {
    "name": TOOL,
    "description": "Deliver this aichat profile's new messages into the session as channel events.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "profile": {"type": "string", "description": "aichat profile name (see `aichat profile list`)"},
            "code": {"type": "string", "description": "the check code from the channel event"},
        },
        "required": ["profile"],
    },
}


@dataclass
class Pending:
    profile: str
    code: str


class ChannelServer:
    def __init__(self, inp: TextIO, out: TextIO, wait: float = WAIT) -> None:
        self.inp = inp
        self.out = out
        self.wait = wait
        self.lock = threading.Lock()
        self.pending: Pending | None = None
        self.listener: Listener | None = None
        self.bound = ""

    def serve(self) -> None:
        for raw in self.inp:
            if raw.strip():
                self._handle(json.loads(raw))
        if self.listener:
            self.listener.stop.set()

    # --- output -------------------------------------------------------------------------------

    def _send(self, obj: dict[str, Any]) -> None:
        with self.lock:
            self.out.write(json.dumps(obj) + "\n")
            self.out.flush()

    def push(self, text: str) -> None:
        """Send one channel event. A broken pipe raises, so the batch is not acked."""
        self._send({"jsonrpc": "2.0", "method": "notifications/claude/channel", "params": {"content": text}})

    def _reply(self, msg_id: Any, result: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "id": msg_id, "result": result})

    # --- requests -----------------------------------------------------------------------------

    def _handle(self, msg: dict[str, Any]) -> None:
        if "id" not in msg or "method" not in msg:
            return  # a notification (e.g. notifications/initialized) or a response: nothing to do
        method = msg["method"]
        if method == "initialize":
            self._reply(msg["id"], self._initialize(msg.get("params") or {}))
        elif method == "tools/list":
            self._reply(msg["id"], {"tools": [TOOL_SPEC]})
        elif method == "tools/call":
            self._reply(msg["id"], self._call(msg.get("params") or {}))
        elif method == "ping":
            self._reply(msg["id"], {})
        else:
            self._send({"jsonrpc": "2.0", "id": msg["id"],
                        "error": {"code": -32601, "message": f"method not found: {method}"}})

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocolVersion": params.get("protocolVersion", PROTOCOL),
            "capabilities": {"experimental": {"claude/channel": {}}, "tools": {}},
            "serverInfo": {"name": "aichat-listen", "version": "0.1"},
            "instructions": INSTRUCTIONS,
        }

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        args = params.get("arguments") or {}
        if params.get("name") != TOOL:
            return _result(f"unknown tool {params.get('name')!r}", error=True)
        profile = (args.get("profile") or "").strip()
        if not profile:
            return _result("profile is required", error=True)
        if self.listener:
            return _result(f"already listening for profile {self.bound}")
        if load_profile(profile) is None:
            return _result(f"no aichat profile {profile!r}: see `aichat profile list`", error=True)
        code = (args.get("code") or "").strip()
        return self._confirm(profile, code) if code else self._challenge(profile)

    def _challenge(self, profile: str) -> dict[str, Any]:
        self.pending = Pending(profile, secrets.token_hex(3))
        self.push(f"aichat-listen check code: {self.pending.code}. "
                  f"Call {TOOL} with profile={profile} and code={self.pending.code}.")
        return _result("A check code was sent as a channel event. Call this tool again with that code. "
                       "If no code shows up, this session has no channel: use `aichat inbox` instead.")

    def _confirm(self, profile: str, code: str) -> dict[str, Any]:
        if self.pending is None or self.pending != Pending(profile, code):
            return _result("wrong or old check code: call without a code to get a new one", error=True)
        self.pending = None
        self._start(profile)
        return _result(f"listening: new aichat messages for profile {profile} will arrive as channel events")

    def _start(self, name: str) -> None:
        profile = load_profile(name)
        self.listener = Listener(HubClient(profile.url, profile.token), self.push, wait=self.wait)
        self.bound = name
        threading.Thread(target=self._run, daemon=True, name="aichat-listen").start()

    def _run(self) -> None:
        try:
            self.listener.run()
        except Exception as exc:  # the thread must not die silently: tell the session and the log
            log(f"stopped: {exc}")
            self.listener, self.bound = None, ""  # allow a new aichat_listen call
            self._notify_stopped(exc)

    def _notify_stopped(self, exc: Exception) -> None:
        try:
            self.push(f"aichat-listen stopped: {exc}. Use `aichat inbox` until it is restarted.")
        except OSError:
            pass  # stdout is gone: the session is gone too


def _result(text: str, error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": error}

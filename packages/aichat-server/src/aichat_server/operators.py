"""Extra operator keys: one per person, so nobody needs the main key.

The file (``~/.config/aichat/operator_keys``; ``operator_keys.dev`` in dev
mode) has one line per person: ``<name> <sha256 of the key>``. Only hashes are
kept. The hub re-reads the file when its mtime changes, so adding or removing
a person needs no restart. A missing file means no extra keys.

``aichat-server operator add|list|remove`` and the operator UI
(``/ops/operators``, through ``service/operators.py``) edit the file.
"""

import hmac
import logging
import os
import re
from pathlib import Path

from .security import hash_secret, new_secret

log = logging.getLogger("aichat")

KEY_PREFIX = "aic_op_"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}")
HASH_RE = re.compile(r"[0-9a-f]{64}")


class OperatorKeyError(Exception):
    """A bad name, a name that exists already, or one that is missing."""


class BadOperatorName(OperatorKeyError):
    """The name does not match ``NAME_RE``."""


class OperatorExists(OperatorKeyError):
    """The name has a key already."""


class OperatorMissing(OperatorKeyError):
    """The name has no key."""


def _parse_line(line: str) -> tuple[str, str] | None:
    parts = line.split()
    if len(parts) != 2 or not NAME_RE.fullmatch(parts[0]) or not HASH_RE.fullmatch(parts[1]):
        return None
    return parts[0], parts[1]


def read(path: Path) -> dict[str, str]:
    """Name -> key hash. Bad lines are skipped with a warning."""
    if not path.is_file():
        return {}
    entries: dict[str, str] = {}
    for number, raw in enumerate(path.read_text().splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parsed = _parse_line(line)
        if parsed is None:
            log.warning("%s:%d: bad operator key line, skipped", path, number)
            continue
        entries[parsed[0]] = parsed[1]
    return entries


def _write(path: Path, entries: dict[str, str]) -> None:
    """Write atomically, readable only by the owner."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    body = "".join(f"{name} {digest}\n" for name, digest in sorted(entries.items()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(body)
    os.replace(tmp, path)


def add(path: Path, name: str) -> str:
    """Make a key for ``name``, store its hash and return the key (shown once)."""
    if not NAME_RE.fullmatch(name):
        raise BadOperatorName(f"bad name {name!r}: use a-z, 0-9, '_', '.', '-' (max 32, starts with a letter or digit)")
    entries = read(path)
    if name in entries:
        raise OperatorExists(f"{name!r} already has a key; remove it first")
    key = new_secret(KEY_PREFIX)
    entries[name] = hash_secret(key)
    _write(path, entries)
    return key


def remove(path: Path, name: str) -> None:
    entries = read(path)
    if name not in entries:
        raise OperatorMissing(f"{name!r} has no key")
    del entries[name]
    _write(path, entries)


class OperatorKeys:
    """The extra keys the hub accepts, re-read when the file changes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stamp: tuple[int, int] | None = None
        self._entries: dict[str, str] = {}

    def _stat(self) -> tuple[int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def _refresh(self, force: bool = False) -> None:
        stamp = self._stat()
        if stamp == self._stamp and not force:
            return
        self._entries = read(self.path) if stamp is not None else {}
        self._stamp = stamp

    def names(self) -> list[str]:
        self._refresh()
        return sorted(self._entries)

    def add(self, name: str) -> str:
        """Make a key for ``name`` (see ``add``); it works at once."""
        key = add(self.path, name)
        self._refresh(force=True)
        return key

    def remove(self, name: str) -> None:
        """Revoke ``name``'s key at once, even within one mtime tick."""
        remove(self.path, name)
        self._refresh(force=True)

    def name_for(self, key: str | None) -> str | None:
        """The person this key belongs to, or None."""
        if not key:
            return None
        self._refresh()
        digest = hash_secret(key)
        for name, stored in self._entries.items():
            if hmac.compare_digest(digest, stored):
                return name
        return None

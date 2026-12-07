"""The legacy operator key file, kept only for ``aichat-server person import-legacy``.

Before people existed, extra operator keys lived in a file
(``~/.config/aichat/operator_keys``; ``operator_keys.dev`` in dev mode) with
one line per key: ``<name> <sha256 of the key>``. The hub no longer reads it.
``import-legacy`` stores those hashes as keys of persons, so the keys keep
working and nobody needs a new one.
"""

import logging
import re
from pathlib import Path

log = logging.getLogger("aichat")

NAME_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}")
HASH_RE = re.compile(r"[0-9a-f]{64}")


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

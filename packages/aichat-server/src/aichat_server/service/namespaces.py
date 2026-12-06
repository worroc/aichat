"""Namespace lookup and the operator-only labels of a namespace: handle, tags, description.

Like the title, tags and description never leave the operator API.
"""

import re
from dataclasses import replace

from aichat_protocol import models as wire

from ..domain import Namespace, invalid, not_found
from ..store.base import Store
from .handles import new_handle

_TAG_RE = re.compile(wire.NS_TAG_PATTERN)


def clean_tags(raw: list[str]) -> tuple[str, ...]:
    """Trimmed, lowercase, unique tags in the given order; empty entries are skipped."""
    tags = tuple(dict.fromkeys(t.strip().lower() for t in raw if t.strip()))
    if len(tags) > wire.NS_MAX_TAGS:
        raise invalid(f"at most {wire.NS_MAX_TAGS} tags")
    for tag in tags:
        _check_tag(tag)
    return tags


def _check_tag(tag: str) -> None:
    if len(tag) > wire.NS_TAG_MAX:
        raise invalid(f"tag {tag[:wire.NS_TAG_MAX]!r}...: at most {wire.NS_TAG_MAX} characters")
    if not _TAG_RE.fullmatch(tag):
        raise invalid(f"tag {tag!r}: use only a-z 0-9 # . _ -")


def clean_description(raw: str) -> str:
    text = " ".join(raw.split())
    if len(text) > wire.NS_DESCRIPTION_MAX:
        raise invalid(f"description: at most {wire.NS_DESCRIPTION_MAX} characters")
    return text


async def resolve(store: Store, ref: str) -> Namespace:
    """The namespace with this id or handle; ``not_found`` when there is none."""
    found = await store.namespaces.get(ref)
    if found is not None:
        return found
    if ref:
        for namespace in await store.namespaces.list():
            if namespace.handle == ref:
                return namespace
    raise not_found("namespace")


async def pick_handle(store: Store) -> str:
    """A handle no namespace has. Call it inside ``store.tx()``, then store the namespace."""
    return new_handle({n.handle for n in await store.namespaces.list() if n.handle})


async def assign_missing_handles(store: Store) -> list[Namespace]:
    """Give a handle to every namespace that has none (made before handles existed)."""
    done: list[Namespace] = []
    async with store.tx():
        for namespace in await store.namespaces.list():
            if namespace.handle:
                continue
            updated = replace(namespace, handle=await pick_handle(store))
            await store.namespaces.replace(updated)
            done.append(updated)
    return done


def updated(namespace: Namespace, req: wire.UpdateNamespaceRequest) -> Namespace:
    """The namespace with the fields the request sets; validates them all first."""
    changes: dict = {}
    if req.title is not None:
        changes["title"] = req.title.strip()
    if req.tags is not None:
        changes["tags"] = clean_tags(req.tags)
    if req.description is not None:
        changes["description"] = clean_description(req.description)
    return replace(namespace, **changes)

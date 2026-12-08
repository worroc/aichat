"""Secrets, hashing and the authenticated Principal."""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field

from .domain import Kind, Role

TOKEN_PREFIX = "aic_ag_"
JOIN_PREFIX = "aic_join_"
HUMAN_PREFIX = "aic_hu_"

SECRET_RE = re.compile(r"aic_(?:ag|join|hu|op)_[A-Za-z0-9_-]{20,}")


def new_secret(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def find_secrets(text: str) -> set[str]:
    return set(SECRET_RE.findall(text))


def operator_key_ok(given: str | None, expected: str) -> bool:
    if not expected or not given:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling. Built only from a verified credential."""

    ns: str
    name: str
    role: Role
    kind: Kind
    guest_of: str | None = None  # a guest of another person: limited to its rooms

    @property
    def is_admin(self) -> bool:
        return self.role is Role.ADMIN

    @property
    def is_human(self) -> bool:
        return self.role is Role.HUMAN

    @property
    def guest(self) -> bool:
        return self.guest_of is not None

    @property
    def sees_everyone(self) -> bool:
        """The admin and the owner's humans see every name. A guest never does."""
        return self.role in {Role.ADMIN, Role.HUMAN} and not self.guest

    @property
    def reads_all_rooms(self) -> bool:
        """The owner's humans read every room. A guest human seat reads only its own rooms."""
        return self.is_human and not self.guest


OPERATOR_KEY_PREFIX = "aic_op_"
MAIN_OPERATOR = "main"


@dataclass(frozen=True, slots=True)
class Operator:
    """Who holds the operator key: the main key, or one key of a person."""

    name: str  # MAIN_OPERATOR for the main key, else the person's name
    main: bool
    key: str = ""  # the name of the person's key that was used; "" for the main key
    key_hash: str = field(default="", repr=False)  # to re-check the key during a long stream
    admin: bool = False  # a person with admin rights (read from the store on each request)
    audit: bool = False  # a person with the audit role (read from the store on each request)

    @property
    def person(self) -> str | None:
        return None if self.main else self.name

    @property
    def manages_people(self) -> bool:
        """The main key and admin persons add, edit, reset and remove people."""
        return self.main or self.admin

    @property
    def reads_people_log(self) -> bool:
        """The main key and persons with the audit role read the people log."""
        return self.main or self.audit

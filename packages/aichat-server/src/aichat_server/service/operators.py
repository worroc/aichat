"""Operator keys: who an ``X-Operator-Key`` belongs to, and managing personal keys.

The main key (``settings.operator_key``) may add and remove personal keys.
A personal key may only list them. Keys are never logged; only who did what.
"""

import logging

from aichat_protocol import models as wire
from aichat_protocol.errors import ErrorCode

from ..config import Settings
from ..domain import DomainError, forbidden, invalid, not_found, unauthorized
from ..operators import BadOperatorName, OperatorExists, OperatorKeys, OperatorMissing
from ..security import MAIN_OPERATOR, Operator, operator_key_ok

log = logging.getLogger("aichat")


class OperatorService:
    def __init__(self, settings: Settings, keys: OperatorKeys) -> None:
        self.settings = settings
        self.keys = keys

    def authenticate(self, key: str | None) -> Operator:
        if operator_key_ok(key, self.settings.operator_key):
            return Operator(name=MAIN_OPERATOR, main=True)
        name = self.keys.name_for(key)
        if name is None:
            raise unauthorized("operator key required")
        return Operator(name=name, main=False)

    def whoami(self, op: Operator) -> wire.OperatorWhoAmI:
        return wire.OperatorWhoAmI(operator=op.name, main=op.main)

    def list_all(self) -> list[wire.OperatorOut]:
        return [wire.OperatorOut(name=name) for name in self.keys.names()]

    def add(self, op: Operator, name: str) -> wire.CreateOperatorResponse:
        _require_main(op)
        if name == MAIN_OPERATOR:
            raise invalid(f"{MAIN_OPERATOR!r} is the main key; pick another name")
        try:
            key = self.keys.add(name)
        except BadOperatorName as exc:
            raise invalid(str(exc)) from None
        except OperatorExists as exc:
            raise DomainError(ErrorCode.ALREADY_EXISTS, str(exc)) from None
        log.info("operator %s added operator key for %s", op.name, name)
        return wire.CreateOperatorResponse(name=name, key=key)

    def remove(self, op: Operator, name: str) -> None:
        _require_main(op)
        try:
            self.keys.remove(name)
        except OperatorMissing:
            raise not_found("operator") from None
        log.info("operator %s revoked operator key of %s", op.name, name)


def _require_main(op: Operator) -> None:
    if not op.main:
        raise forbidden("only the main operator key may add or remove operator keys")

"""Emissor do token de entitlement do backup (ADR 0009). Sem I/O e sem Django."""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class Scope(StrEnum):
    BACKUP_RW = "backup:rw"
    BACKUP_RO = "backup:ro"


@dataclass(frozen=True, slots=True)
class Issuer:
    kid: str
    private_key: Ed25519PrivateKey = field(repr=True)
    iss: str
    aud: str

    def issue(self, account_id: uuid.UUID, scope: Scope, quota_bytes: int, now: int) -> str:
        return ""

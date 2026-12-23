"""Emissor do token de entitlement do backup (ADR 0009). Sem I/O e sem Django.

Quem verifica é o `arca-gateway`. O emissor recusa antes de assinar o que não deve virar token,
e as mensagens de erro nomeiam só o campo, nunca o valor.
"""

import re
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# O gateway recusa `exp` além de 3600 s no relógio dele, sem tolerância: os 60 s de folga deixam o
# relógio dele atrasar em relação ao nosso.
LIFETIME_SECONDS = 3540
TOKEN_TYPE = "arca-entitlement+jwt"  # noqa: S105 - é o `typ` do cabeçalho, não um segredo

_MAX_QUOTA = 2**63 - 1
# Um `now` em milissegundos passa deste teto.
_MAX_NOW = 2**33
# ASCII visível, mais estrito que o gateway: nada de espaço, controle ou texto fora do UTF-8.
_VISIBLE_ASCII = re.compile(r"[!-~]+")


class Scope(StrEnum):
    BACKUP_RW = "backup:rw"
    BACKUP_RO = "backup:ro"


@dataclass(frozen=True, slots=True)
class Issuer:
    """Configuração de assinatura de um ambiente, conferida na construção."""

    kid: str
    private_key: Ed25519PrivateKey = field(repr=False)
    iss: str
    aud: str

    def __post_init__(self):
        # Só Ed25519: o PyJWT também assinaria `EdDSA` com Ed448, que o gateway não verifica.
        if not isinstance(self.private_key, Ed25519PrivateKey):
            raise ValueError("invalid private_key")
        _check_text("kid", self.kid, 128)
        _check_text("iss", self.iss, 256)
        _check_text("aud", self.aud, 256)

    def issue(self, account_id: uuid.UUID, scope: Scope, quota_bytes: int, now: int) -> str:
        """Token que vale de `now` (segundos Unix) até `now + LIFETIME_SECONDS`."""
        # `version` é None fora da variante do RFC 9562.
        if not isinstance(account_id, uuid.UUID) or account_id.version != 7:
            raise ValueError("invalid account_id")
        if not isinstance(scope, Scope):
            raise ValueError("invalid scope")
        _check_int("quota_bytes", quota_bytes, _MAX_QUOTA)
        _check_int("now", now, _MAX_NOW)
        # A ordem das chaves é a dos vetores de teste.
        claims = {
            "iss": self.iss,
            "aud": self.aud,
            "sub": str(account_id),
            "exp": now + LIFETIME_SECONDS,
            "nbf": now,
            "iat": now,
            "scope": scope.value,
            "cota": 0 if scope is Scope.BACKUP_RO else quota_bytes,
        }
        return jwt.encode(
            claims,
            self.private_key,
            algorithm="EdDSA",
            headers={"typ": TOKEN_TYPE, "kid": self.kid},
        )


def _check_text(name: str, value: object, limit: int) -> None:
    if not (isinstance(value, str) and len(value) <= limit and _VISIBLE_ASCII.fullmatch(value)):
        raise ValueError(f"invalid {name}")


def _check_int(name: str, value: object, limit: int) -> None:
    # `type` e não `isinstance`: `True` é um `int` em Python.
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError(f"invalid {name}")

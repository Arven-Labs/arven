"""Carrega a chave privada que assina o token do backup, de um arquivo apontado pelo ambiente.

As mensagens nunca citam o conteúdo do arquivo.
"""

import hashlib
import logging
import os
import stat
from functools import cache

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)
from django.core.exceptions import ImproperlyConfigured

from apps.entitlements.issuer import Issuer

MAX_KEY_FILE_BYTES = 4096
# As duas chaves de teste são públicas (arca, `crates/arca-gateway/tests/token.rs`): quem assina
# com elas é qualquer um (PENDING P-11).
_TEST_PUBLIC_KEYS = frozenset(
    bytes.fromhex(key)
    for key in (
        "a1037dc94fb551c60fe40fb77c4b8f92c554f952026e9339094c5819024c3192",
        "e2c75b9e22b7fee576b30b93572deb302e1a10573aaf5b72e5baa83f045697d1",
    )
)

logger = logging.getLogger(__name__)


def _refused(reason):
    return ImproperlyConfigured(f"signing key: {reason}")


def _read(path):
    try:
        # `O_NONBLOCK`: abrir um FIFO sem ele esperaria um escritor para sempre.
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        raise _refused(f"cannot open the file ({error.strerror})") from None
    mode = os.fstat(descriptor).st_mode
    if not stat.S_ISREG(mode):
        os.close(descriptor)
        raise _refused("not a regular file")
    with os.fdopen(descriptor, "rb") as file:
        # Leitura ampla não é recusada: segredo montado por orquestrador costuma ser 0644.
        if mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise _refused("the file is writable by group or others")
        data = file.read(MAX_KEY_FILE_BYTES + 1)
    if len(data) > MAX_KEY_FILE_BYTES + 1:
        raise _refused("the file is too large")
    return data


def load_issuer(path, kid, iss, aud):
    data = _read(path)
    try:
        key = load_pem_private_key(data, password=None)
    except TypeError, ValueError, UnsupportedAlgorithm:
        raise _refused("not an unencrypted PKCS8 PEM private key") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise _refused("not an Ed25519 key")
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    if public in _TEST_PUBLIC_KEYS:
        raise _refused("this is a published test key")
    try:
        issuer = Issuer(kid=kid, private_key=key, iss=iss, aud=aud)
    except ValueError as error:
        raise _refused(str(error)) from None
    fingerprint = hashlib.sha256(public).hexdigest()[:16]
    logger.info("signing key loaded: kid=%s public_sha256=%s", kid, fingerprint)
    return issuer


def _env(name):
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(f"missing environment variable {name}")
    return value


@cache
def get_issuer():
    return load_issuer(
        _env("ARVEN_PORTAL_SIGNING_KEY_FILE"),
        _env("ARVEN_PORTAL_KID"),
        _env("ARVEN_PORTAL_ISS"),
        _env("ARVEN_PORTAL_AUD"),
    )

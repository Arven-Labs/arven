"""A chave de assinatura em arquivo, e o que impede o servidor de subir."""

import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path

import jwt
import pytest
from conftest import AUD, ISS, KID
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed448 import Ed448PrivateKey
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_der_private_key,
)
from django.core.exceptions import ImproperlyConfigured
from test_issuer import ACCOUNT, PRIVATE_DER

from apps.entitlements.issuer import Scope
from apps.entitlements.keys import get_issuer, load_issuer

PORTAL = Path(__file__).resolve().parent.parent
# A 2ª chave de teste publicada no arca (`crates/arca-gateway/tests/token.rs`, PRIV2). Sem valor.
SECOND_PRIVATE_DER = bytes.fromhex(
    "302e020100300506032b657004220420"
    "852ce8644f426132a8c7505de92676e968dc09ac720cec1f87093118e997e6e3"
)


def pem(key, encryption=None):
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, encryption or NoEncryption())


def write(path, data, mode=0o600):
    path.write_bytes(data)
    path.chmod(mode)
    return path


def load(path, kid=KID, iss=ISS, aud=AUD):
    return load_issuer(str(path), kid, iss, aud)


def secrets_of(data):
    """As linhas do conteúdo do arquivo que não podem aparecer numa mensagem."""
    return [line for line in data.decode("latin-1").splitlines() if len(line) > 20]


def test_a_key_file_becomes_an_issuer(tmp_path):
    key = Ed25519PrivateKey.generate()

    wrong = []
    for mode in [0o400, 0o600, 0o640, 0o644]:
        issuer = load(write(tmp_path / f"{mode:o}.pem", pem(key), mode))
        token = issuer and issuer.issue(ACCOUNT, Scope.BACKUP_RW, 1, 1_800_000_000)
        if not token:
            wrong.append(oct(mode))
            continue
        jwt.decode(
            token,
            key.public_key(),
            algorithms=["EdDSA"],
            audience=AUD,
            issuer=ISS,
            options={"verify_exp": False, "verify_nbf": False, "verify_iat": False},
        )

    assert not wrong, wrong


def test_the_size_limit_of_the_key_file_is_exact(tmp_path):
    good = pem(Ed25519PrivateKey.generate())
    limit = good + b"\n" * (4096 - len(good))

    assert load(write(tmp_path / "limite.pem", limit)) is not None
    with pytest.raises(ImproperlyConfigured, match="too large"):
        load(write(tmp_path / "acima.pem", limit + b"\n"))


def test_a_key_file_that_must_not_sign_is_refused_without_showing_it(tmp_path):
    good = pem(Ed25519PrivateKey.generate())
    public = Ed25519PrivateKey.generate().public_key()
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cases = {
        "vazio": b"",
        "lixo": b"isto nao e uma chave, e um texto qualquer",
        "publica": public.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo),
        "rsa": pem(rsa_key),
        "ed448": pem(Ed448PrivateKey.generate()),
        "cifrada": pem(Ed25519PrivateKey.generate(), BestAvailableEncryption(b"senha")),
        "der": PRIVATE_DER,
        "grande": good + b"\n" * 4096,
        "teste 1": pem(load_der_private_key(PRIVATE_DER, password=None)),
        "teste 2": pem(load_der_private_key(SECOND_PRIVATE_DER, password=None)),
    }
    paths = {
        name: (write(tmp_path / f"{index}.pem", data), data)
        for index, (name, data) in enumerate(cases.items())
    }
    for name, mode in [("grupo grava", 0o620), ("outros gravam", 0o602)]:
        paths[name] = (write(tmp_path / f"{mode:o}.pem", good, mode), good)
    os.mkfifo(tmp_path / "fifo", 0o600)
    paths["fifo"] = (tmp_path / "fifo", b"")
    paths["pasta"] = (tmp_path, b"")
    paths["ausente"] = (tmp_path / "nao-existe.pem", b"")

    wrong = []
    for name, (path, data) in paths.items():
        try:
            load(path)
        except ImproperlyConfigured as error:
            shown = [line for line in secrets_of(data) if line in str(error)]
            if shown:
                wrong.append((name, "mostrou o conteúdo"))
            if error.__context__ is not None and not error.__suppress_context__:
                wrong.append((name, "encadeou a exceção original"))
        except Exception as error:  # noqa: BLE001 - o tipo errado é o que se quer listar
            wrong.append((name, type(error).__name__))
        else:
            wrong.append((name, "aceitou"))

    assert not wrong, wrong


def test_a_bad_kid_issuer_or_audience_is_refused(tmp_path):
    path = write(tmp_path / "k.pem", pem(Ed25519PrivateKey.generate()))
    assert load(path) is not None

    wrong = []
    for name, changes in [("kid", {"kid": ""}), ("iss", {"iss": "a b"}), ("aud", {"aud": ""})]:
        try:
            load(path, **changes)
        except ImproperlyConfigured:
            continue
        except Exception as error:  # noqa: BLE001
            wrong.append((name, type(error).__name__))
        else:
            wrong.append((name, "aceitou"))

    assert not wrong, wrong


def test_the_issuer_comes_from_the_environment_once(signing_key, monkeypatch):
    issuer = get_issuer()

    assert issuer is not None and (issuer.kid, issuer.iss, issuer.aud) == (KID, ISS, AUD)
    assert get_issuer() is issuer

    wrong = []
    for name in ["SIGNING_KEY_FILE", "KID", "ISS", "AUD"]:
        with monkeypatch.context() as patch:
            patch.delenv(f"ARVEN_PORTAL_{name}")
            get_issuer.cache_clear()
            try:
                get_issuer()
            except ImproperlyConfigured as error:
                if f"ARVEN_PORTAL_{name}" in str(error):
                    continue
            wrong.append(name)

    assert not wrong, wrong


def test_loading_logs_the_kid_and_the_public_fingerprint(tmp_path, caplog):
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    caplog.set_level(logging.DEBUG)

    load(write(tmp_path / "k.pem", pem(key)))

    assert KID in caplog.text
    assert hashlib.sha256(raw).hexdigest()[:16] in caplog.text
    assert [line for line in secrets_of(pem(key)) if line in caplog.text] == []


def start(env):
    return subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", "import config.wsgi_token"],
        cwd=PORTAL,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_the_server_does_not_start_without_a_usable_key(signing_key, tmp_path):
    env = dict(os.environ)
    result = start(env)
    assert result.returncode == 0, result.stderr

    test_key = pem(load_der_private_key(PRIVATE_DER, password=None))
    path = write(tmp_path / "teste.pem", test_key)
    missing = {key: value for key, value in env.items() if key != "ARVEN_PORTAL_SIGNING_KEY_FILE"}

    wrong = []
    result = start(missing)
    if result.returncode == 0 or "ARVEN_PORTAL_SIGNING_KEY_FILE" not in result.stderr:
        wrong.append("sem a variável")
    result = start({**env, "ARVEN_PORTAL_SIGNING_KEY_FILE": str(path)})
    if result.returncode == 0:
        wrong.append("chave de teste")
    elif any(line in result.stderr for line in secrets_of(test_key)):
        wrong.append("mostrou a chave")

    assert not wrong, wrong

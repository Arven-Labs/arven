"""Contrato do emissor (ADR 0009, com a errata de 3540 s).

A chave e as constantes são as de teste publicadas em `crates/arca-gateway/tests/token.rs`
do arca. Os literais vêm de `project/vetores/entitlement_token.py` (assinados pelo `openssl`,
não pelo PyJWT). O teste do arca repete os dois literais, mas nada liga as cópias: quem mudar
o formato num lado tem de copiar os literais para o outro.
"""

import base64
import json
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric.ed448 import Ed448PrivateKey
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_der_private_key

from apps.entitlements.issuer import Issuer, Scope

PRIVATE_DER = bytes.fromhex(
    "302e020100300506032b657004220420"
    "cc80ae07ef9d56c87caf2235b2237c955fe0a18cfa6604693bee201d2e73aadc"
)
PUBLIC_RAW = bytes.fromhex("a1037dc94fb551c60fe40fb77c4b8f92c554f952026e9339094c5819024c3192")
KEY = load_der_private_key(PRIVATE_DER, password=None)
KID = "k1"
ISS = "https://arven.example"
AUD = "arca-backup-staging"
ACCOUNT = uuid.UUID("0190f3a2-7c1b-7d2e-8a3f-4b5c6d7e8f90")
NOW = 1_800_000_000
I64_MAX = 2**63 - 1
MAX_NOW = 2**33

HEADER_B64 = "eyJhbGciOiJFZERTQSIsImtpZCI6ImsxIiwidHlwIjoiYXJjYS1lbnRpdGxlbWVudCtqd3QifQ"
COMMON_B64 = (
    "eyJpc3MiOiJodHRwczovL2FydmVuLmV4YW1wbGUiLCJhdWQiOiJhcmNhLWJhY2t1cC1zdGFnaW5nIiwic3ViIjoi"
    "MDE5MGYzYTItN2MxYi03ZDJlLThhM2YtNGI1YzZkN2U4ZjkwIiwiZXhwIjoxODAwMDAzNTQwLCJuYmYiOjE4MDAw"
    "MDAwMDAsImlhdCI6MTgwMDAwMDAwMCwic2NvcGUiOiJiYWNrdXA6"
)
VECTOR_RW = ".".join(
    [
        HEADER_B64,
        COMMON_B64 + "cnciLCJjb3RhIjoxMDAwMDAwMH0",
        "dgFvLj_AueD0SDUM7gIRdMpxguSCoFIWyiXUuSbTicVUJ5LtiNn2eiCKXk1oBcRxbRYicwNOhoZ7tnHLHMfFBg",
    ]
)
VECTOR_RO = ".".join(
    [
        HEADER_B64,
        COMMON_B64 + "cm8iLCJjb3RhIjowfQ",
        "MwA_KtnvGEn8q4F0cugeSqLd56lEhKibl18GDfamK5FfuUCwwps_2JvIJSgO2PGFukUfZkBX4WJMxTqDiwBWDA",
    ]
)


def issuer(**changes):
    fields = {"kid": KID, "private_key": KEY, "iss": ISS, "aud": AUD} | changes
    return Issuer(**fields)


def issue(account_id=ACCOUNT, scope=Scope.BACKUP_RW, quota_bytes=10_000_000, now=NOW):
    return issuer().issue(account_id, scope, quota_bytes, now)


def decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def read(token):
    header, payload, _ = token.split(".")
    return json.loads(decode(header)), json.loads(decode(payload))


@pytest.mark.parametrize(
    ("scope", "quota", "vector"),
    [(Scope.BACKUP_RW, 10_000_000, VECTOR_RW), (Scope.BACKUP_RO, 0, VECTOR_RO)],
)
def test_matches_the_independent_vector(scope, quota, vector):
    assert issue(scope=scope, quota_bytes=quota) == vector


def test_the_token_has_exactly_the_claims_of_the_adr_and_a_valid_signature():
    token = issue()
    assert token.count(".") == 2
    header, payload = read(token)
    assert header == {"alg": "EdDSA", "kid": KID, "typ": "arca-entitlement+jwt"}
    assert payload == {
        "iss": ISS,
        "aud": AUD,
        "sub": str(ACCOUNT),
        "exp": NOW + 3540,
        "nbf": NOW,
        "iat": NOW,
        "scope": "backup:rw",
        "cota": 10_000_000,
    }
    signing_input, signature = token.rsplit(".", 1)
    public = Ed25519PublicKey.from_public_bytes(PUBLIC_RAW)
    public.verify(decode(signature), signing_input.encode())


@pytest.mark.parametrize(
    "key",
    [Ed448PrivateKey.generate(), KEY.public_key(), PRIVATE_DER, "segredo", None],
    ids=["ed448", "public", "bytes", "str", "none"],
)
def test_refuses_a_key_that_is_not_an_ed25519_private_key(key):
    with pytest.raises(ValueError, match="^invalid private_key$"):
        issuer(private_key=key)


@pytest.mark.parametrize(
    "account_id",
    [
        str(ACCOUNT),
        uuid.UUID("0190f3a2-7c1b-4d2e-8a3f-4b5c6d7e8f90"),
        uuid.UUID("0190f3a2-7c1b-7d2e-ca3f-4b5c6d7e8f90"),
        uuid.UUID("0190f3a2-7c1b-6d2e-8a3f-4b5c6d7e8f90"),
        uuid.UUID("0190f3a2-7c1b-8d2e-8a3f-4b5c6d7e8f90"),
        None,
    ],
    ids=["str", "v4", "variant", "v6", "v8", "none"],
)
def test_refuses_an_account_id_that_is_not_a_uuid_v7(account_id):
    with pytest.raises(ValueError, match="^invalid account_id$"):
        issue(account_id=account_id)


def test_the_subject_is_the_account_that_was_asked_for():
    other = uuid.UUID("01a2b3c4-d5e6-7f80-9a1b-2c3d4e5f6071")
    assert read(issue(account_id=other))[1]["sub"] == "01a2b3c4-d5e6-7f80-9a1b-2c3d4e5f6071"


def test_the_only_scopes_are_the_two_the_gateway_knows():
    assert {scope.value for scope in Scope} == {"backup:rw", "backup:ro"}


def test_the_issuer_does_not_change_the_quota_of_a_read_only_token():
    # "Conta cancelada tem cota 0" é política de conta, não do emissor.
    assert read(issue(scope=Scope.BACKUP_RO, quota_bytes=5))[1]["cota"] == 5


@pytest.mark.parametrize("scope", ["backup:rw", "admin", None])
def test_refuses_a_scope_that_is_not_a_scope(scope):
    with pytest.raises(ValueError, match="^invalid scope$"):
        issue(scope=scope)


@pytest.mark.parametrize("quota", [0, I64_MAX])
def test_accepts_the_quota_limits(quota):
    assert read(issue(quota_bytes=quota))[1]["cota"] == quota


@pytest.mark.parametrize("quota", [-1, I64_MAX + 1, True, 1.0, "1", None])
def test_refuses_a_quota_out_of_range(quota):
    with pytest.raises(ValueError, match="^invalid quota_bytes$"):
        issue(quota_bytes=quota)


@pytest.mark.parametrize("now", [0, MAX_NOW])
def test_accepts_the_now_limits(now):
    assert read(issue(now=now))[1]["iat"] == now


@pytest.mark.parametrize("now", [-1, MAX_NOW + 1, True, float(NOW), NOW * 1000, None])
def test_refuses_a_now_out_of_range(now):
    with pytest.raises(ValueError, match="^invalid now$"):
        issue(now=now)


TEXT_FIELDS = [("kid", 128), ("iss", 256), ("aud", 256)]


@pytest.mark.parametrize(("name", "limit"), TEXT_FIELDS)
@pytest.mark.parametrize("char", ["a", "!", "~"])
def test_accepts_visible_ascii_up_to_the_limit(name, limit, char):
    value = char * limit
    header, payload = read(issuer(**{name: value}).issue(ACCOUNT, Scope.BACKUP_RW, 1, NOW))
    assert (header | payload)[name] == value


@pytest.mark.parametrize(("name", "limit"), TEXT_FIELDS)
def test_refuses_text_that_is_not_short_visible_ascii(name, limit):
    wrong = ["a" * (limit + 1), "", " ", "a b", "é", "a\n", "a\x7f", "a\x85", "a\ud800"]
    wrong += [None, b"a", ["a"]]
    accepted = []
    for value in wrong:
        try:
            issuer(**{name: value})
        except ValueError as error:
            assert str(error) == f"invalid {name}"
        else:
            accepted.append(value)
    assert accepted == []


def test_the_largest_possible_token_fits_the_gateway_limit():
    # Aspas são o ASCII visível que mais cresce dentro do JSON.
    largest = Issuer(kid='"' * 128, private_key=KEY, iss='"' * 256, aud='"' * 256)
    token = largest.issue(ACCOUNT, Scope.BACKUP_RW, I64_MAX, MAX_NOW)
    # Com `a` no lugar das aspas o token tem cerca de 1200 bytes: o piso mostra que elas dobraram.
    assert len(token) > 2000
    assert len(token) <= 4096


def test_repr_does_not_show_the_private_key():
    text = repr(issuer())
    assert KID in text
    assert "private_key" not in text


def test_the_issuer_cannot_be_changed_after_it_is_checked():
    built = issuer()
    with pytest.raises(AttributeError):
        built.kid = ""

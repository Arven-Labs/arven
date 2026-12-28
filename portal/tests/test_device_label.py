"""O rótulo que a pessoa dá ao aparelho ao conectar (ADR 0011, item 12b)."""

import logging
import unicodedata

import idp as fake
import pytest
from django.db import connection
from django.test import Client
from test_authorize import (
    DEVICE,
    REDIRECT,
    page,
    provider,  # noqa: F401 - fixture
    returned,
    send,
    signed,
    url,
)
from test_code_exchange import VERIFIER, exchange_form
from test_login import get
from test_token_endpoint import answer, post

from apps.accounts.models import Account
from apps.oauth import devices
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import hash_token

pytestmark = pytest.mark.django_db

NAME = "Notebook do trabalho"
FIELD = 'Nome deste computador (opcional) <input name="label" maxlength="40" autocomplete="off"'
REFUSED = "Use até 40 letras, números ou sinais comuns."


def field(value):
    return f'{FIELD} value="{value}">'


def say(client, account, label):
    return send(client, {"account": str(account.id), "action": "connect", "label": label})


def redeem(response):
    """A troca do code que o consentimento entregou."""
    form = exchange_form(
        code=dict(returned(response))["code"],
        redirect_uri=REDIRECT,
        device_id=DEVICE,
        code_verifier=VERIFIER,
    )
    status, body = answer(post(Client(), form))
    assert status == 200, body
    return DeviceCredential.objects.get(account_id=body["account_id"], revoked_at__isnull=True)


def listed(client):
    return get(client, "/devices").content.decode()


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        (NAME, NAME),
        ("", ""),
        ("   ", ""),
        (f"  {NAME} ", NAME),
        (unicodedata.normalize("NFD", "Sótão"), "Sótão"),
        ("x" * 40, "x" * 40),
        (" " + "x" * 40 + " ", "x" * 40),
        # Decomposto são 80 caracteres; composto, 40.
        (unicodedata.normalize("NFD", "é" * 40), "é" * 40),
        ("PC da mãe 🏠", "PC da mãe 🏠"),
        # Na ponta é aparado, não recusado.
        ("nome\n", "nome"),
        ("\u2028nome", "nome"),
    ],
)
def test_a_name_is_kept_composed_and_without_the_edges(typed, kept):
    assert devices.clean_label(typed) == kept


@pytest.mark.parametrize(
    "typed",
    [
        "x" * 41,
        "duas\nlinhas",
        "com\ttab",
        "nulo\x00",
        "bidi\u202eexe",
        "invisível\u200b",
        "linha\u2028outra",
        "parágrafo\u2029outro",
        "privado\ue000",
        "não atribuído\u0378",
    ],
)
def test_a_name_with_hidden_characters_or_too_long_is_refused(typed):
    assert devices.clean_label(typed) is None


def test_the_consent_page_starts_with_an_empty_name(client, provider):  # noqa: F811
    signed(client, provider)

    body = page(get(client, url()))

    assert field("") in body
    assert REFUSED not in body


def test_the_name_goes_from_the_consent_to_the_list(client, provider, signing_key):  # noqa: F811
    account = signed(client, provider)

    row = redeem(say(client, account, f" {NAME} "))

    assert row.label == NAME
    assert f"<li><bdi>{NAME}</bdi>. Conectado em " in listed(client)


@pytest.mark.parametrize("sent", [{"label": ""}, {}])
def test_connecting_without_a_name_leaves_the_line_as_before(client, provider, signing_key, sent):  # noqa: F811
    account = signed(client, provider)

    row = redeem(send(client, {"account": str(account.id), "action": "connect"} | sent))

    assert row.label == ""
    body = listed(client)
    assert "<li>Conectado em " in body
    assert "<bdi>" not in body


@pytest.mark.parametrize("second", ["Computador novo", ""])
def test_connecting_the_same_device_again_brings_the_name_and_takes_the_new_one(
    client,
    provider,  # noqa: F811
    signing_key,
    second,
):
    account = signed(client, provider)
    redeem(say(client, account, NAME))

    assert field(NAME) in page(get(client, url()))
    row = redeem(say(client, account, second))

    assert row.label == second


def test_the_name_of_another_account_is_not_shown(client, provider):  # noqa: F811
    signed(client, provider)
    other = Account.objects.create()
    DeviceCredential.objects.create(
        account=other, device_id=DEVICE, token_hash=hash_token("alheio"), label=NAME
    )

    body = page(get(client, url()))

    assert field("") in body
    assert NAME not in body


def test_the_name_of_a_disconnected_device_is_not_brought_back(client, provider):  # noqa: F811
    account = signed(client, provider)
    row = DeviceCredential.objects.create(
        account=account, device_id=DEVICE, token_hash=hash_token("velho"), label=NAME
    )
    assert field(NAME) in page(get(client, url()))

    devices.disconnect(account.id, row.pk, row.created_at)

    assert field("") in page(get(client, url()))


@pytest.mark.parametrize("typed", ["x" * 41, "nulo\x00", "bidi\u202e", ["um", "dois"]])
def test_a_refused_name_shows_the_warning_and_issues_nothing(client, provider, typed):  # noqa: F811
    account = signed(client, provider)

    body = page(say(client, account, typed))

    assert REFUSED in body
    assert FIELD in body
    assert AuthorizationCode.objects.count() == 0


def test_the_refused_name_stays_in_the_field_escaped(client, provider):  # noqa: F811
    account = signed(client, provider)
    typed = '"><script>alert(1)</script>' + "x" * 20

    body = page(say(client, account, typed))

    assert field("&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;" + "x" * 20) in body
    assert "<script>" not in body


def test_a_name_that_looks_like_markup_is_escaped_in_the_list(client, provider, signing_key):  # noqa: F811
    account = signed(client, provider)

    redeem(say(client, account, "<script>x</script>"))

    body = listed(client)
    assert "<bdi>&lt;script&gt;x&lt;/script&gt;</bdi>" in body
    assert "<script>" not in body


def test_cancelling_ignores_the_name(client, provider):  # noqa: F811
    account = signed(client, provider)

    response = send(client, {"account": str(account.id), "action": "cancel", "label": "x" * 41})

    assert dict(returned(response))["error"] == "access_denied"


def test_using_another_account_ignores_the_name(client, provider):  # noqa: F811
    account = signed(client, provider)

    response = send(client, {"account": str(account.id), "action": "switch", "label": "x" * 41})

    assert response.status_code == 302
    assert response["Location"].startswith(fake.AUTHORIZE + "?")


def test_a_name_that_cannot_be_encoded_is_refused_without_breaking_the_page(
    client,
    provider,  # noqa: F811
):
    account = signed(client, provider)
    # Em UTF-7, `+2AA-` é meio par substituto, que só um pedido montado à mão traz: o `str` não
    # vira UTF-8 na resposta.
    fields = {"account": str(account.id), "action": "connect", "label": "+2AA-"}
    body = "".join(
        f'--x\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in fields.items()
    )

    response = client.post(
        url(),
        f"{body}--x--\r\n".encode(),
        # Sem o espaço antes de `charset`, o cliente de teste não recodifica o corpo, e o servidor
        # o lê do mesmo jeito.
        content_type="multipart/form-data; boundary=x;charset=utf-7",
        secure=True,
    )

    body = page(response)
    assert REFUSED in body
    assert field("?") in body
    assert AuthorizationCode.objects.count() == 0


@pytest.mark.parametrize(
    "insert",
    [
        "INSERT INTO oauth_devicecredential"
        " (token_hash, account_id, device_id, created_at, last_used_at)"
        " VALUES (repeat('a', 64), %s, repeat('b', 32), now(), now())",
        "INSERT INTO oauth_authorizationcode"
        " (code_hash, account_id, code_challenge, redirect_uri, created_at)"
        " VALUES (repeat('a', 64), %s, repeat('c', 43), 'http://127.0.0.1:1/callback', now())",
    ],
)
def test_the_code_from_before_the_column_still_inserts(insert):
    account = Account.objects.create()

    with connection.cursor() as cursor:
        cursor.execute(insert + " RETURNING label", [account.id])
        assert cursor.fetchone() == ("",)


def test_the_name_is_not_in_the_return_address_or_in_the_log(client, provider, signing_key, caplog):  # noqa: F811
    account = signed(client, provider)
    caplog.set_level(logging.DEBUG)

    response = say(client, account, NAME)
    row = redeem(response)

    assert row.label == NAME
    assert "Notebook" not in response["Location"]
    assert "Notebook" not in caplog.text

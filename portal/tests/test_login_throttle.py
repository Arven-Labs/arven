"""Limite de taxa no começo do login (ADR 0011, item 10; P-13): 60 por endereço a cada 10 min.

Conta só a ida ao emissor. A volta e a página inicial ficam fora (decisão do dono).
"""

from datetime import UTC, datetime, timedelta

import idp as fake
import pytest
from django.contrib.sessions.models import Session
from django.db import InterfaceError, InternalError, OperationalError
from django.test import Client
from test_authorize import send, signed, url
from test_login import WELCOME, enter, get, signed_in, start
from test_token_endpoint import answer, post, subscriber

from apps.accounts import fetch
from apps.throttle import limiter
from apps.throttle.models import RateWindow

pytestmark = pytest.mark.django_db

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)  # começo de uma janela
# O `REMOTE_ADDR` do cliente de teste do Django.
IP = "127.0.0.1"
OTHER_IP = "203.0.113.9"
TOO_MANY = (
    "Houve muitas tentativas de entrar a partir desta rede. Espere até 10 minutos e tente de novo."
)


@pytest.fixture
def provider(monkeypatch, settings):
    provider = fake.FakeIdP()
    monkeypatch.setattr(fetch, "connect", provider.connect)
    settings.OIDC_ISSUER = fake.ISSUER
    settings.OIDC_CLIENT_ID = fake.CLIENT_ID
    settings.OIDC_CLIENT_SECRET = fake.CLIENT_SECRET
    settings.PORTAL_ORIGIN = "https://conta.invalid"
    return provider


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """O relógio do limitador parado: `clock[0]` é o agora."""
    moment = [NOW]
    monkeypatch.setattr(limiter, "clock", lambda: moment[0])
    return moment


def assert_limited(response, link="/login"):
    assert response.status_code == 429, (response.status_code, response.get("Location"))
    body = response.content.decode()
    assert TOO_MANY in body
    assert f'<a href="{link.replace("&", "&amp;")}">Entrar</a>' in body


def exhaust_login(already=0):
    """Gasta o resto do balde com logins de outros navegadores do mesmo endereço, e confere que
    ele encheu exatamente no 60º."""
    statuses = [get(Client(), "/login").status_code for _ in range(60 - already)]
    assert statuses == [302] * (60 - already)
    assert_limited(get(Client(), "/login"))


def test_an_address_starts_sixty_logins_per_window(client, provider, clock, caplog):
    clock[0] = NOW + timedelta(seconds=7)
    exhaust_login()
    sessions, asked = Session.objects.count(), len(provider.requests)

    response = get(client, "/login")

    assert_limited(response)
    assert response.headers.get("Retry-After") == "593"
    assert response.headers.get("Cache-Control") == "no-store"
    # A recusa não chama o emissor nem grava sessão.
    assert (Session.objects.count(), len(provider.requests)) == (sessions, asked)
    assert "rate limit reached: login bucket" in caplog.text
    assert IP not in caplog.text


def test_the_next_window_and_another_address_still_log_in(client, provider, clock):
    exhaust_login()

    elsewhere = client.get("/login", secure=True, REMOTE_ADDR=OTHER_IP)
    clock[0] = NOW + timedelta(seconds=600)
    later = get(client, "/login")

    assert (elsewhere.status_code, later.status_code) == (302, 302)


def test_a_full_login_bucket_does_not_touch_the_token(client, provider, signing_key):
    subscriber()
    exhaust_login()

    response = post(client)

    assert response.status_code == 200, answer(response)
    # O 200 sozinho não separa: o `token` só recusa em 300. São três baldes: o endereço e a
    # credencial do `token`, e o login.
    assert sorted(RateWindow.objects.values_list("count", flat=True)) == [1, 1, 60]


def test_a_full_token_bucket_does_not_touch_the_login(client, provider):
    for _ in range(300):
        limiter.retry_after([("ip", IP, 300)])
    assert limiter.retry_after([("ip", IP, 300)]) is not None, "o balde do token não encheu"

    assert get(client, "/login").status_code == 302


def test_a_full_bucket_does_not_stop_the_return_from_the_provider(client, provider):
    query = start(client, provider)
    exhaust_login(already=1)

    response = get(client, "/login/callback", query)

    assert response.status_code == 302, response.content
    assert signed_in(client)


def test_a_complete_login_counts_once_and_the_home_page_stays_open(client, provider):
    enter(client, provider)
    exhaust_login(already=1)

    response = get(client, "/")

    assert response.status_code == 200
    assert WELCOME in response.content.decode()


def test_an_anonymous_authorize_is_limited_and_offers_the_same_request(client, provider):
    exhaust_login()
    asked = len(provider.requests)

    response = get(client, url())

    assert_limited(response, url())
    assert len(provider.requests) == asked


def test_using_another_account_is_limited_and_keeps_the_session(client, provider):
    account = signed(client, provider)
    exhaust_login(already=1)

    response = send(client, {"account": str(account.id), "action": "switch"})

    assert_limited(response, url())
    assert signed_in(client)


@pytest.mark.parametrize("destination", ["image", "iframe", "script", "empty"])
def test_a_request_that_is_not_a_page_starts_no_login(client, provider, destination):
    response = client.get("/login", secure=True, headers={"Sec-Fetch-Dest": destination})

    assert response.status_code == 403
    assert response.content == b""
    assert (Session.objects.count(), provider.requests) == (0, [])
    # Recusado sem contar: é o que impede outro site de encher o balde de quem o visita.
    assert RateWindow.objects.count() == 0


@pytest.mark.parametrize("purpose", ["prefetch", "prefetch;prerender"])
def test_a_navigation_fetched_in_advance_starts_no_login(client, provider, purpose):
    headers = {"Sec-Fetch-Dest": "document", "Sec-Purpose": purpose}

    response = client.get("/login", secure=True, headers=headers)

    assert response.status_code == 403
    assert (Session.objects.count(), provider.requests) == (0, [])
    assert RateWindow.objects.count() == 0


def test_a_navigation_starts_a_login(client, provider):
    response = client.get("/login", secure=True, headers={"Sec-Fetch-Dest": "document"})

    assert response.status_code == 302


def test_without_a_client_address_no_login_starts(client, provider, caplog):
    response = client.get("/login", secure=True, REMOTE_ADDR="lixo")

    assert response.status_code == 503
    assert response.content == b""
    assert (Session.objects.count(), provider.requests) == (0, [])
    # É o único sinal, para quem opera, de um proxy mal configurado.
    assert "X-Forwarded-For" in caplog.text


class DatabaseCause(Exception):
    sqlstate = "25P04"


@pytest.mark.parametrize("failure", [OperationalError, InterfaceError, InternalError])
def test_a_database_failure_while_counting_starts_no_login(
    client, provider, monkeypatch, caplog, failure
):
    def broken(*_args):
        raise failure("detalhe-que-nao-vai-para-o-log") from DatabaseCause()

    monkeypatch.setattr(limiter, "_count", broken)

    response = get(client, "/login")

    assert response.status_code == 503
    assert response.content == b""
    assert provider.requests == []
    assert f"{failure.__name__} 25P04" in caplog.text
    assert "detalhe-que-nao-vai-para-o-log" not in caplog.text

"""Entrar e sair pelo portal (ADR 0012, item 3; ADR 0015)."""

import hashlib
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

import idp as fake
import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.signals import got_request_exception
from django.test import Client
from django.utils import timezone
from django.views.debug import ExceptionReporter
from joserfc import jws

from apps.accounts import fetch
from apps.accounts.models import Account, Identity

pytestmark = pytest.mark.django_db

COOKIE = "__Host-arven_session"
WELCOME = "Você entrou na sua conta Arven."
FAILURE = "Não foi possível entrar. Tente novamente."


@pytest.fixture
def provider(monkeypatch, settings):
    provider = fake.FakeIdP()
    monkeypatch.setattr(fetch, "connect", provider.connect)
    settings.OIDC_ISSUER = fake.ISSUER
    settings.OIDC_CLIENT_ID = fake.CLIENT_ID
    settings.OIDC_CLIENT_SECRET = fake.CLIENT_SECRET
    settings.PORTAL_ORIGIN = "https://conta.invalid"
    return provider


def get(client, url, data=None):
    return client.get(url, data, secure=True)


def start(client, provider):
    """Faz o `GET /login` e a parte do emissor. Devolve a query da volta."""
    response = get(client, "/login")
    assert response.status_code == 302, response.status_code
    code, state = provider.authorize(response["Location"])
    return {"code": code, "state": state}


def enter(client, provider):
    return get(client, "/login/callback", start(client, provider))


def signed_in(client):
    return get(client, "/").status_code == 200


def assert_entered(response):
    assert response.status_code == 302, response.content
    assert response["Location"] == "/"


def assert_refused(response, client, caplog, reason, accounts=0):
    assert response.status_code == 400
    assert FAILURE in response.content.decode()
    assert f"login refused: {reason}" in caplog.text, caplog.text
    assert Account.objects.count() == accounts
    assert Identity.objects.count() == accounts
    assert "account_id" not in client.session


def change_session(client, **changes):
    session = client.session
    for name, value in changes.items():
        session[name] = value
    session.save()


def test_login_sends_the_person_to_the_provider(client, provider):
    response = get(client, "/login")

    assert response.status_code == 302
    location = urlsplit(response["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == fake.AUTHORIZE
    query = dict(parse_qsl(location.query))
    state, nonce, challenge = (query.pop(name) for name in ["state", "nonce", "code_challenge"])
    assert len(state) >= 43 and len(nonce) >= 43 and len(challenge) == 43 and state != nonce
    assert query == {
        "response_type": "code",
        "client_id": fake.CLIENT_ID,
        "redirect_uri": "https://conta.invalid/login/callback",
        "scope": "openid email",
        "code_challenge_method": "S256",
        "prompt": "login",
        "max_age": "0",
    }
    cookie = response.cookies[COOKIE]
    assert cookie["secure"] and cookie["httponly"] and cookie["samesite"] == "Lax"
    assert not cookie["domain"] and cookie["path"] == "/"
    # A sessão de quem ainda não entrou dura pouco.
    [row] = Session.objects.all()
    # 15 min, o que o anchor espera pelo retorno.
    left = row.expire_date - timezone.now()
    assert timedelta(minutes=14) < left <= timedelta(minutes=15)


def test_the_first_login_creates_one_account_and_the_next_one_reuses_it(client, provider):
    assert_entered(enter(client, provider))
    [identity] = Identity.objects.all()
    assert (identity.issuer, identity.subject) == (fake.ISSUER, "pessoa-1")

    assert_entered(enter(Client(), provider))

    assert Account.objects.count() == 1
    assert Identity.objects.count() == 1


def test_the_session_holds_only_the_account_the_time_and_the_hash_of_the_state(client, provider):
    query = start(client, provider)
    assert_entered(get(client, "/login/callback", query))

    [identity] = Identity.objects.all()
    session = dict(client.session)
    assert session.pop("account_id") == str(identity.account_id)
    assert session.pop("signed_in_at") <= timezone.now().timestamp()
    # Quando a senha foi digitada no emissor: é o que um corte compara.
    assert session.pop("authenticated_at") <= timezone.now().timestamp()
    # O hash, e não o `state`: é o que reconhece o "voltar" de quem entrou.
    assert session.pop("signed_in_state") == hashlib.sha256(query["state"].encode()).hexdigest()
    assert set(session) == {"_session_expiry"}


def test_the_same_email_with_another_subject_is_another_account(client, provider):
    assert_entered(enter(client, provider))
    first = client.session["account_id"]
    provider.subject = "pessoa-2"

    assert_entered(enter(client, provider))

    assert Account.objects.count() == 2
    assert client.session["account_id"] != first


def test_two_first_logins_at_once_leave_one_account(client, provider, monkeypatch):
    from apps.accounts import identity

    assert_entered(enter(client, provider))
    real = identity.find
    calls = []

    def miss_once(issuer, subject):
        calls.append(1)
        return None if len(calls) == 1 else real(issuer, subject)

    # O outro login gravou entre a busca e a criação.
    monkeypatch.setattr(identity, "find", miss_once)

    assert_entered(enter(Client(), provider))

    assert len(calls) == 2
    assert Account.objects.count() == 1


def test_a_session_key_planted_before_the_login_stops_working(client, provider):
    planted = SessionStore()
    planted["plantado"] = True
    planted.save()
    client.cookies[COOKIE] = planted.session_key

    assert_entered(enter(client, provider))

    assert client.cookies[COOKIE].value != planted.session_key
    assert not Session.objects.filter(session_key=planted.session_key).exists()
    assert "plantado" not in client.session


def test_the_session_ends_twelve_hours_after_the_login_even_in_use(client, provider):
    before = timezone.now()
    assert_entered(enter(client, provider))
    [row] = Session.objects.all()
    deadline = row.expire_date
    assert timedelta(hours=11, minutes=59) <= deadline - before <= timedelta(hours=12, minutes=1)

    # Gravar na sessão não empurra o prazo.
    change_session(client, visto=1)
    assert Session.objects.get().expire_date == deadline
    assert signed_in(client)

    change_session(client, signed_in_at=client.session["signed_in_at"] - 12 * 3600 - 1)
    assert not signed_in(client)


def test_the_account_can_drop_every_session(client, provider):
    assert_entered(enter(client, provider))
    assert signed_in(client)

    Account.objects.update(sessions_valid_after=timezone.now())
    assert not signed_in(client)

    # Um login depois disso vale.
    assert_entered(enter(client, provider))
    assert signed_in(client)


def test_a_session_of_a_missing_account_is_not_valid(client, provider):
    assert_entered(enter(client, provider))
    assert signed_in(client)

    change_session(client, account_id="0191d5a0-0000-7000-8000-000000000000")

    assert not signed_in(client)


def test_the_home_page_welcomes_and_offers_to_leave(client, provider):
    assert_entered(enter(client, provider))

    response = get(client, "/")

    page = response.content.decode()
    assert WELCOME in page and "Sair" in page and 'action="/logout"' in page
    assert response["Cache-Control"] == "no-store"
    # `no-referrer` faria o navegador mandar `Origin: null` no formulário de saída.
    assert response["Referrer-Policy"] == "same-origin"
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"
    # Sem `form-action`: o Chromium o aplica aos redirecionamentos depois do formulário, e o
    # "Sair" termina na tela do emissor, que é outra origem.
    assert response["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"


def test_the_other_pages_allow_no_form_to_leave(client, provider):
    response = get(client, "/login")

    assert response["Content-Security-Policy"] == (
        "default-src 'none'; form-action 'self'; frame-ancestors 'none'"
    )


def test_a_second_login_replaces_the_csrf_token(client, provider):
    assert_entered(enter(client, provider))
    first = get(client, "/").cookies["__Host-arven_csrf"].value

    assert_entered(enter(client, provider))

    assert client.cookies["__Host-arven_csrf"].value != first


def test_asking_to_log_in_again_does_not_shorten_the_session(client, provider):
    assert_entered(enter(client, provider))
    deadline = Session.objects.get().expire_date

    start(client, provider)

    assert Session.objects.get().expire_date == deadline


def test_a_session_as_old_as_the_drop_is_not_valid(client, provider):
    assert_entered(enter(client, provider))
    signed_at = datetime.fromtimestamp(client.session["signed_in_at"], UTC)

    Account.objects.update(sessions_valid_after=signed_at)

    assert not signed_in(client)


def test_a_session_removed_during_the_return_refuses_the_login(
    client, provider, caplog, monkeypatch
):
    query = start(client, provider)
    real = SessionStore.save
    calls = []

    def removed_first(self, must_create=False):
        # "Sair" em outra aba, entre a leitura e a gravação desta.
        if not calls:
            calls.append(1)
            Session.objects.all().delete()
        real(self, must_create)

    monkeypatch.setattr(SessionStore, "save", removed_first)

    response = get(client, "/login/callback", query)

    assert calls
    assert response.status_code == 400
    # A nossa página, e não o 400 do Django.
    assert FAILURE in response.content.decode()
    assert "login refused: state" in caplog.text
    assert not Account.objects.exists()


def test_a_session_removed_while_talking_to_the_provider_still_shows_our_page(
    client, provider, monkeypatch
):
    query = start(client, provider)

    def removed_then_refused(body, headers):
        Session.objects.all().delete()
        return fake.Response(500)

    monkeypatch.setattr(provider, "token", removed_then_refused)

    response = get(client, "/login/callback", query)

    assert response.status_code == 400
    assert FAILURE in response.content.decode()


def test_the_secret_is_form_encoded_before_the_basic(client, provider, settings, monkeypatch):
    secret = "s%+: /segredo"
    monkeypatch.setattr(fake, "CLIENT_SECRET", secret)
    settings.OIDC_CLIENT_SECRET = secret

    assert_entered(enter(client, provider))


def test_a_nonce_that_cannot_be_encoded_is_refused(client, provider, caplog):
    def surrogate(claims):
        payload = json.dumps(claims | {"nonce": "\ud800"}).encode()
        header = {"alg": "RS256", "kid": "k1"}
        return jws.serialize_compact(header, payload, fake.rsa_key(), algorithms=["RS256"])

    provider.signer = surrogate

    assert_refused(enter(client, provider), client, caplog, "claim nonce")


def test_the_home_page_sends_a_stranger_to_the_login(client, provider):
    response = get(client, "/")

    assert response.status_code == 302
    assert response["Location"] == "/login"


def test_login_and_callback_send_no_referrer(client, provider):
    for response in [get(client, "/login"), get(client, "/login/callback", {"state": "x"})]:
        assert response["Referrer-Policy"] == "no-referrer"
        assert response["Cache-Control"] == "no-store"


@pytest.mark.parametrize("state", ["outro", "", None, "ã"])
def test_a_wrong_state_is_refused_and_the_right_one_still_works(client, provider, caplog, state):
    good = start(client, provider)
    bad = {"code": good["code"]} | ({} if state is None else {"state": state})

    assert_refused(get(client, "/login/callback", bad), client, caplog, "state")

    assert_entered(get(client, "/login/callback", good))


def test_the_state_of_another_browser_is_refused(client, provider, caplog):
    theirs = start(Client(), provider)
    start(client, provider)

    assert_refused(get(client, "/login/callback", theirs), client, caplog, "state")


def test_an_old_state_is_refused(client, provider, caplog):
    good = start(client, provider)
    pending = client.session["oidc_pending"]
    change_session(client, oidc_pending=pending | {"started_at": pending["started_at"] - 901})

    assert_refused(get(client, "/login/callback", good), client, caplog, "state")


def test_a_slow_login_still_enters_before_the_anchor_gives_up(client, provider):
    good = start(client, provider)
    pending = client.session["oidc_pending"]
    change_session(client, oidc_pending=pending | {"started_at": pending["started_at"] - 890})

    assert_entered(get(client, "/login/callback", good))


def test_a_state_works_once(client, provider, caplog):
    good = start(client, provider)
    assert_entered(get(client, "/login/callback", good))
    client.cookies.clear()

    response = get(client, "/login/callback", good)

    assert response.status_code == 400
    assert "login refused: state" in caplog.text


def test_an_old_return_of_who_is_signed_in_goes_home(client, provider):
    good = start(client, provider)
    assert_entered(get(client, "/login/callback", good))
    asked = len(provider.requests)

    response = get(client, "/login/callback", good)

    assert_entered(response)
    # Sem nova conversa com o emissor, e a sessão continua.
    assert len(provider.requests) == asked
    assert signed_in(client)


@pytest.mark.parametrize("why", ["expired", "replaced by another tab"])
def test_a_login_that_did_not_finish_never_lands_on_someone_elses_account(
    client, provider, caplog, why
):
    # A entrou e não saiu; B começa a entrar no mesmo navegador.
    assert_entered(enter(client, provider))
    provider.subject = "pessoa-2"
    theirs = start(client, provider)
    if why == "expired":
        pending = client.session["oidc_pending"]
        change_session(client, oidc_pending=pending | {"started_at": pending["started_at"] - 901})
    else:
        start(client, provider)

    response = get(client, "/login/callback", theirs)

    assert response.status_code == 400
    assert FAILURE in response.content.decode()
    assert "login refused: state" in caplog.text
    # Recarregar a página de falha não muda a resposta.
    reloaded = get(client, "/login/callback", theirs)
    assert reloaded.status_code == 400
    assert FAILURE in reloaded.content.decode()


def test_the_return_of_a_dropped_session_is_a_failure(client, provider):
    query = start(client, provider)
    assert_entered(get(client, "/login/callback", query))
    Account.objects.update(sessions_valid_after=timezone.now())

    response = get(client, "/login/callback", query)

    assert response.status_code == 400
    assert FAILURE in response.content.decode()


def test_the_failure_page_offers_to_try_again(client, provider):
    response = get(client, "/login/callback", {"state": "x", "code": "y"})

    page = response.content.decode()
    assert response.status_code == 400
    assert FAILURE in page
    assert '<a href="/login">Entrar</a>' in page


@pytest.mark.parametrize(
    ("first", "reason"),
    [
        ({"error": "access_denied"}, "provider returned an error"),
        ({}, "no code"),
        ({"code": "x" * 5000}, "no code"),
    ],
)
def test_a_return_without_a_code_consumes_the_state(client, provider, caplog, first, reason):
    good = start(client, provider)
    query = {"state": good["state"]} | first

    assert_refused(get(client, "/login/callback", query), client, caplog, reason)

    assert_refused(get(client, "/login/callback", good), client, caplog, "state")


def test_a_network_failure_consumes_the_state(client, provider, caplog):
    good = start(client, provider)
    provider.token_response = fake.Response(503)

    assert_refused(get(client, "/login/callback", good), client, caplog, "fetch: status")

    provider.token_response = None
    assert_refused(get(client, "/login/callback", good), client, caplog, "state")


def now_plus(seconds):
    return int(timezone.now().timestamp()) + seconds


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"iss": "https://outro.invalid"}, "claim iss"),
        ({"iss": None}, "claim iss"),
        ({"aud": "outro", "azp": fake.CLIENT_ID}, "claim aud"),
        ({"aud": [fake.CLIENT_ID, "outro"], "azp": fake.CLIENT_ID}, "claim aud"),
        ({"aud": []}, "claim aud"),
        ({"aud": None}, "claim aud"),
        ({"azp": "outro"}, "claim azp"),
        ({"exp": lambda: now_plus(-100)}, "claim exp"),
        ({"exp": None}, "claim exp"),
        ({"exp": "amanhã"}, "claim exp"),
        ({"exp": True}, "claim exp"),
        ({"iat": lambda: now_plus(3600)}, "claim iat"),
        ({"iat": None}, "claim iat"),
        ({"nbf": lambda: now_plus(3600)}, "claim nbf"),
        ({"nonce": "outro"}, "claim nonce"),
        ({"nonce": None}, "claim nonce"),
        ({"nonce": "ã"}, "claim nonce"),
        ({"auth_time": lambda: now_plus(-3600)}, "claim auth_time"),
        # Alguém que acabou de sair: a sessão do emissor de 10 s atrás não vale.
        ({"auth_time": lambda: now_plus(-10)}, "claim auth_time"),
        ({"exp": lambda: now_plus(-70)}, "claim exp"),
        ({"iat": lambda: now_plus(70)}, "claim iat"),
        ({"nbf": lambda: now_plus(70)}, "claim nbf"),
        ({"auth_time": lambda: now_plus(70)}, "claim auth_time"),
        ({"auth_time": lambda: now_plus(3600)}, "claim auth_time"),
        ({"auth_time": None}, "claim auth_time"),
        ({"sub": ""}, "claim sub"),
        ({"sub": "a\x00b"}, "claim sub"),
        ({"sub": "a" * 256}, "claim sub"),
        ({"sub": "ã"}, "claim sub"),
        ({"sub": 7}, "claim sub"),
        ({"sub": None}, "claim sub"),
    ],
)
def test_a_wrong_claim_is_refused(client, provider, caplog, changes, reason):
    provider.claim_changes = {
        name: value() if callable(value) else value for name, value in changes.items()
    }
    # `claims` tira os `None` depois de juntar.
    assert_refused(enter(client, provider), client, caplog, reason)


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": [fake.CLIENT_ID]},
        {"azp": fake.CLIENT_ID},
        {"sub": "a" * 255},
        {"exp": lambda: now_plus(-20)},
        {"iat": lambda: now_plus(20)},
        {"auth_time": lambda: now_plus(-3)},
        {"exp": lambda: now_plus(-45)},
        {"iat": lambda: now_plus(45)},
    ],
)
def test_a_claim_within_the_rules_is_accepted(client, provider, changes):
    provider.claim_changes = {
        name: value() if callable(value) else value for name, value in changes.items()
    }

    assert_entered(enter(client, provider))


@pytest.mark.parametrize(
    ("signer", "jwks"),
    [
        (fake.unsigned, None),
        (fake.hmac_signed, {"keys": [fake.HMAC_KEY.as_dict()]}),
        (
            lambda claims: fake.jwt.encode(
                {"alg": "RS256", "kid": "k1"}, claims, fake.rsa_key("outra"), algorithms=["RS256"]
            ),
            None,
        ),
        (lambda claims: "lixo", None),
        (None, {"keys": []}),
        (None, {"chaves": []}),
        (None, {"keys": "x"}),
    ],
)
def test_a_token_without_a_good_signature_is_refused(client, provider, caplog, signer, jwks):
    provider.signer = signer
    provider.jwks = jwks

    assert_refused(enter(client, provider), client, caplog, "id_token signature")


@pytest.mark.parametrize("body", [b'{"access_token": "x"}', b'{"id_token": 7}'])
def test_an_answer_without_an_id_token_is_refused(client, provider, caplog, body):
    provider.token_response = fake.Response(200, body)

    assert_refused(enter(client, provider), client, caplog, "id_token missing")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"issuer": "https://outro.invalid"}, "discovery issuer"),
        ({"issuer": None}, "discovery issuer"),
        ({"issuer": fake.ISSUER + "/"}, "discovery issuer"),
        ({"token_endpoint": "http://idp.invalid/token"}, "discovery endpoint"),
        ({"token_endpoint": "https://localhost/token"}, "discovery endpoint"),
        ({"jwks_uri": None}, "discovery endpoint"),
        ({"authorization_endpoint": 7}, "discovery endpoint"),
    ],
)
def test_a_wrong_discovery_refuses_the_login_and_recovers(
    client, provider, caplog, changes, reason
):
    provider.discovery_changes = changes

    assert_refused(get(client, "/login"), client, caplog, reason)

    provider.discovery_changes = {}
    assert_entered(enter(client, provider))


def test_an_issuer_that_is_down_refuses_the_login(client, provider, caplog):
    provider.discovery_response = fake.Response(500)

    assert_refused(get(client, "/login"), client, caplog, "fetch: status")


def test_the_secret_goes_only_to_the_token_endpoint(client, provider):
    assert_entered(enter(client, provider))

    with_secret = [url for _, url, _, headers in provider.requests if "Authorization" in headers]
    assert with_secret == [fake.TOKEN]


def test_leaving_needs_the_csrf_token_and_ends_the_session(provider):
    client = Client(enforce_csrf_checks=True)
    assert_entered(enter(client, provider))
    key = client.cookies[COOKIE].value
    page = get(client, "/")
    token = page.content.decode().split('name="csrfmiddlewaretoken" value="')[1].split('"')[0]
    cookie = page.cookies["__Host-arven_csrf"]
    assert cookie["secure"] and cookie["httponly"]
    origin = {"HTTP_ORIGIN": "https://testserver"}

    assert client.post("/logout", secure=True, **origin).status_code == 403
    assert signed_in(client)

    response = client.post("/logout", {"csrfmiddlewaretoken": token}, secure=True, **origin)

    assert response.status_code == 302 and response["Location"] == "/"
    assert not Session.objects.filter(session_key=key).exists()
    assert not signed_in(client)


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("post", "/login"),
        ("head", "/login"),
        ("post", "/login/callback"),
        ("get", "/logout"),
        ("post", "/"),
    ],
)
def test_each_page_takes_only_its_method(client, provider, method, url):
    assert getattr(client, method)(url, secure=True).status_code == 405


def test_plain_http_and_a_foreign_host_are_unavailable(client, provider):
    assert client.get("/login").status_code == 503
    assert client.get("/login", secure=True, HTTP_HOST="outro.invalid").status_code == 503
    assert not provider.requests and not Session.objects.exists()


@pytest.mark.parametrize("cookie", [None, "curta", "a" * 32])
def test_the_token_endpoint_sets_no_cookie(client, provider, cookie):
    if cookie:
        client.cookies[COOKIE] = cookie

    response = client.post(
        "/oauth/token",
        "grant_type=refresh_token&refresh_token=x&client_id=anchor-desktop",
        content_type="application/x-www-form-urlencoded",
        secure=True,
    )

    assert (response.status_code, response.json()) == (400, {"error": "invalid_grant"})
    assert COOKIE not in response.cookies or not response.cookies[COOKIE].value
    assert not Session.objects.exists()


def test_nothing_secret_reaches_the_log(client, provider, caplog):
    caplog.set_level(logging.DEBUG)
    query = start(client, provider)
    assert_entered(get(client, "/login/callback", query))
    provider.claim_changes = {"aud": "outro"}
    second = start(client, provider)
    get(client, "/login/callback", second)
    third = start(client, provider)
    refusal = {"state": third["state"], "error": "x", "error_description": "detalhe-do-emissor"}
    get(client, "/login/callback", refusal)

    assert "login refused: claim aud" in caplog.text
    for secret in [query["code"], query["state"], second["code"], provider.id_token]:
        assert secret not in caplog.text
    assert fake.CLIENT_SECRET not in caplog.text
    assert "detalhe-do-emissor" not in caplog.text


def test_an_unexpected_failure_reports_no_secret(client, provider, monkeypatch, caplog):
    reports = []

    def capture(sender, request, **_):
        reporter = ExceptionReporter(request, *sys.exc_info())
        # Só o relatório em HTML imprime as variáveis locais.
        reports.append(reporter.get_traceback_text() + reporter.get_traceback_html())

    def boom(issuer, subject):
        raise RuntimeError("falha inesperada")

    monkeypatch.setattr("apps.accounts.identity.find", boom)
    query = start(client, provider)
    client.raise_request_exception = False
    got_request_exception.connect(capture)
    # A URL também chega pelo `Referer` e por campos do servidor WSGI.
    full = f"/login/callback?{urlencode(query)}"
    try:
        response = client.get(
            "/login/callback",
            query,
            secure=True,
            HTTP_REFERER=full,
            RAW_URI=full,
            REQUEST_URI=full,
        )
    finally:
        got_request_exception.disconnect(capture)

    assert response.status_code == 500
    [report] = reports
    assert "falha inesperada" in report
    for secret in [query["code"], query["state"], provider.id_token, fake.CLIENT_SECRET]:
        assert secret not in report
        assert secret not in caplog.text
    # O `state` foi gasto mesmo com o 500, em que o middleware não grava a sessão.
    assert get(client, "/login/callback", query).status_code == 400
    assert "login refused: state" in caplog.text


def stored_email(client):
    return Account.objects.get(pk=client.session["account_id"]).email


@pytest.mark.parametrize(
    "email",
    [
        "pessoa@example.com",
        "Pessoa+backup@Example.COM",
        "o'neil_x%y-z.{w}~@meu-dominio.com.br",
        "a@b",
        "a" * 250 + "@b.c",
    ],
)
def test_a_verified_email_is_kept_as_it_came(client, provider, email):
    provider.claim_changes = {"email": email}

    assert_entered(enter(client, provider))

    assert stored_email(client) == email


def test_the_next_login_replaces_the_email(client, provider):
    assert_entered(enter(client, provider))
    assert stored_email(client) == "pessoa@example.com"
    provider.claim_changes = {"email": "novo@example.com"}

    assert_entered(enter(client, provider))

    assert stored_email(client) == "novo@example.com"
    assert Account.objects.count() == 1


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"email": None}, "missing"),
        ({"email_verified": None}, "not verified"),
        ({"email_verified": False}, "not verified"),
        ({"email_verified": "true"}, "not verified"),
        ({"email_verified": 1}, "not verified"),
        ({"email": 7}, "not usable"),
        ({"email": ["outro@example.com"]}, "not usable"),
        ({"email": ""}, "not usable"),
        ({"email": "outro.example.com"}, "not usable"),
        ({"email": "a@@example.com"}, "not usable"),
        ({"email": "a@b@example.com"}, "not usable"),
        ({"email": "@example.com"}, "not usable"),
        ({"email": "outro@"}, "not usable"),
        ({"email": "ou tro@example.com"}, "not usable"),
        ({"email": "outro@example.com\n"}, "not usable"),
        ({"email": "outro\x00@example.com"}, "not usable"),
        ({"email": "outro\u202e@example.com"}, "not usable"),
        ({"email": "outro\u3164@example.com"}, "not usable"),
        ({"email": "joão@example.com"}, "not usable"),
        ({"email": "a" * 251 + "@b.c"}, "not usable"),
        # O mesmo depois do `@`.
        ({"email": "outro@exam ple.com"}, "not usable"),
        ({"email": "outro@example\x00.com"}, "not usable"),
        ({"email": "outro@example\x7f.com"}, "not usable"),
        ({"email": "outro@example\u202e.com"}, "not usable"),
        ({"email": "outro@exãmple.com"}, "not usable"),
        ({"email": "outro@example_x.com"}, "not usable"),
        ({"email": "outro\x7f@example.com"}, "not usable"),
        # Num cabeçalho de e-mail, estes trocam o destinatário.
        ({"email": "outro,x@example.com"}, "not usable"),
        ({"email": "outro@example.com,x"}, "not usable"),
        ({"email": "outro;x@example.com"}, "not usable"),
        ({"email": "<outro@example.com>"}, "not usable"),
        ({"email": '"outro"@example.com'}, "not usable"),
        ({"email": "outro:x@example.com"}, "not usable"),
        ({"email": "outro(x)@example.com"}, "not usable"),
        ({"email": "outro\\x@example.com"}, "not usable"),
        ({"email": "outro[x]@example.com"}, "not usable"),
        # Um sinal só de cada vez, dos dois lados do `@`.
        ({"email": "outro<x@example.com"}, "not usable"),
        ({"email": "outro@example.com>"}, "not usable"),
        ({"email": "outro@example.com;x"}, "not usable"),
    ],
)
def test_an_email_that_cannot_be_trusted_erases_the_kept_one(
    client, provider, caplog, changes, reason
):
    assert_entered(enter(client, provider))
    assert stored_email(client) == "pessoa@example.com"
    provider.claim_changes = changes
    again = Client()

    # O login continua valendo: só o e-mail é que não fica.
    assert_entered(enter(again, provider))

    assert stored_email(again) == ""
    assert Account.objects.count() == 1
    assert f"email not stored: {reason}" in caplog.text, caplog.text


def test_each_account_keeps_its_own_email(client, provider):
    assert_entered(enter(client, provider))
    provider.subject = "pessoa-2"
    provider.claim_changes = {"email": "segunda@example.com"}
    second = Client()

    assert_entered(enter(second, provider))

    assert stored_email(client) == "pessoa@example.com"
    assert stored_email(second) == "segunda@example.com"


@pytest.mark.parametrize(
    "changes",
    [{}, {"email_verified": False}, {"email": "segredo@exa mple.com"}],
    ids=["kept", "not-verified", "not-usable"],
)
def test_the_email_never_reaches_the_log(client, provider, caplog, changes):
    caplog.set_level(logging.DEBUG)
    provider.claim_changes = {"email": "segredo@example.com"} | changes

    assert_entered(enter(client, provider))

    assert "segredo" not in caplog.text


def test_the_email_column_has_a_default_in_the_database(db):
    from django.db import connection

    # O código de antes desta coluna insere sem ela: é o que roda numa volta de versão.
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO accounts_account (id, created_at) VALUES (gen_random_uuid(), now())"
        )

    assert Account.objects.get().email == ""


def test_keeping_the_email_does_not_undo_a_revocation(db):
    from apps.accounts import identity

    stale = Account.objects.create()
    revoked_at = timezone.now()
    # Entre a leitura da conta e a gravação do e-mail, todas as sessões foram derrubadas.
    Account.objects.filter(pk=stale.pk).update(sessions_valid_after=revoked_at)

    identity.keep_email(stale, "pessoa@example.com")

    stored = Account.objects.get(pk=stale.pk)
    assert stored.email == "pessoa@example.com"
    assert stored.sessions_valid_after == revoked_at

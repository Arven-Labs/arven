"""`/oauth/authorize` e o consentimento (ADR 0011, itens 3, 4 e 9)."""

import logging
import re
import sys
import threading
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

import idp as fake
import pytest
from django.core.signals import got_request_exception
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone
from django.views.debug import ExceptionReporter
from test_code_exchange import CHALLENGE, VERIFIER, _wait_for_blocked, exchange_form
from test_login import enter, get, start
from test_renewal import QUOTA
from test_token_endpoint import DAY, answer, post

from apps.accounts import fetch, session
from apps.accounts.models import Account
from apps.accounts.views import start_login
from apps.entitlements.models import BackupSubscription
from apps.oauth import devices
from apps.oauth.exchange import MAX_DEVICES, Denied, issue_code
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import hash_token

pytestmark = pytest.mark.django_db

PATH = "/oauth/authorize"
REDIRECT = "http://127.0.0.1:49152/callback"
STATE = "Estado-do-anchor_0123456789abcdefghijklmnop"
DEVICE = "b" * 32
EMAIL = "pessoa@example.com"

QUESTION = f"Conectar o Anchor à conta <bdi>{EMAIL}</bdi>?"
SENDS = "Este computador poderá enviar e baixar os seus backups."
ONLY_READS = "Sua assinatura foi cancelada: este computador poderá apenas baixar os seus backups."
WARNING = (
    "Só continue se você acabou de pedir isso no Anchor. "
    "Nunca envie a ninguém o endereço da página seguinte."
)
NO_SUBSCRIPTION = "Esta conta não tem assinatura do backup."
CLOSED = "Esta conta foi encerrada."
DEVICE_LIMIT = "Esta conta já tem 5 aparelhos. Desconecte um para conectar este."
DEVICES_LINK = '<a href="/devices">Aparelhos conectados</a>'
NO_EMAIL = "Confirme o e-mail da sua conta e entre de novo para conectar o Anchor."
INVALID = "Este pedido de conexão não é válido. Volte ao Anchor e tente de novo."

CONNECT = '<button name="action" value="connect">Conectar</button>'
CANCEL = '<button name="action" value="cancel">Cancelar</button>'
OTHER_ACCOUNT = '<button name="action" value="switch">Usar outra conta</button>'
BACK = '<button name="action" value="cancel">Voltar ao Anchor</button>'
AGAIN = '<button name="action" value="switch">Entrar de novo</button>'


@pytest.fixture
def provider(monkeypatch, settings):
    provider = fake.FakeIdP()
    monkeypatch.setattr(fetch, "connect", provider.connect)
    settings.OIDC_ISSUER = fake.ISSUER
    settings.OIDC_CLIENT_ID = fake.CLIENT_ID
    settings.OIDC_CLIENT_SECRET = fake.CLIENT_SECRET
    settings.PORTAL_ORIGIN = "https://conta.invalid"
    return provider


def params(**changes):
    fields = {
        "response_type": "code",
        "client_id": "anchor-desktop",
        "redirect_uri": REDIRECT,
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": STATE,
        "device_id": DEVICE,
    } | changes
    return {name: value for name, value in fields.items() if value is not None}


def url(**changes):
    return f"{PATH}?{urlencode(params(**changes), doseq=True)}"


def subscribe(account, ends_in=None):
    now = timezone.now()
    BackupSubscription.objects.create(
        account=account,
        started_at=now - 60 * DAY,
        ends_at=None if ends_in is None else now + ends_in,
        quota_bytes=QUOTA,
    )


def signed(client, provider, subscribed=True):
    enter(client, provider)
    account = Account.objects.get(pk=client.session["account_id"])
    if subscribed:
        subscribe(account)
    return account


def use_devices(account, total, device_id=None):
    for number in range(total):
        DeviceCredential.objects.create(
            account=account,
            device_id=device_id if device_id and number == 0 else f"{number:032x}",
            token_hash=hash_token(f"{account.pk}-{number}"),
            last_used_at=timezone.now() - DAY,
        )


def send(client, data, target=None):
    return client.post(target or url(), data, secure=True)


def connect(client, account, target=None):
    return send(client, {"account": str(account.id), "action": "connect"}, target)


def page(response, status=200):
    assert response.status_code == status, (response.status_code, response.get("Location"))
    assert "Location" not in response.headers
    return response.content.decode()


def returned(response):
    """A query que o Anchor recebe no loopback."""
    assert response.status_code == 302, response.status_code
    location = urlsplit(response["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT
    return parse_qsl(location.query)


def assert_same_request(location, **changes):
    parts = urlsplit(location)
    assert (parts.scheme, parts.netloc, parts.path) == ("", "", PATH), location
    assert sorted(parse_qsl(parts.query)) == sorted(params(**changes).items())


def signed_in(client):
    return get(client, "/").status_code == 200


def no_code():
    assert AuthorizationCode.objects.count() == 0


def test_an_anonymous_request_goes_through_the_login_and_comes_back(client, provider):
    response = get(client, url())

    assert response.status_code == 302
    assert response["Location"].startswith(fake.AUTHORIZE + "?")
    code, state = provider.authorize(response["Location"])
    back = get(client, "/login/callback", {"code": code, "state": state})
    assert back.status_code == 302
    assert_same_request(back["Location"])
    subscribe(Account.objects.get())
    assert QUESTION in page(get(client, back["Location"]))
    no_code()


def test_the_consent_page_says_whose_account_it_is_and_issues_nothing(client, provider):
    account = signed(client, provider)

    response = get(client, url())

    body = page(response)
    for text in [QUESTION, SENDS, WARNING, CONNECT, CANCEL, OTHER_ACCOUNT]:
        assert text in body, text
    assert ONLY_READS not in body
    assert f'<input type="hidden" name="account" value="{account.id}">' in body
    assert '<form method="post">' in body
    assert response["Cache-Control"] == "no-store"
    assert response["Referrer-Policy"] == "same-origin"
    assert response["X-Frame-Options"] == "DENY"
    assert response["Content-Security-Policy"] == (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    no_code()


def test_connecting_sends_a_code_that_becomes_a_credential(client, provider, signing_key):
    account = signed(client, provider)
    page(get(client, url()))

    response = connect(client, account)

    query = dict(returned(response))
    assert set(query) == {"code", "state"} and query["state"] == STATE
    code = query["code"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", code)
    assert code not in response.content.decode()
    [row] = AuthorizationCode.objects.all()
    assert (row.code_hash, row.account_id) == (hash_token(code), account.id)
    assert (row.code_challenge, row.redirect_uri) == (CHALLENGE, REDIRECT)
    assert row.used_at is None and row.created_at > timezone.now() - timedelta(seconds=30)
    form = exchange_form(code=code, redirect_uri=REDIRECT, device_id=DEVICE, code_verifier=VERIFIER)
    status, body = answer(post(Client(), form))
    assert status == 200, body
    assert body["account_id"] == str(account.id)


def test_cancelling_returns_access_denied(client, provider):
    account = signed(client, provider)

    response = send(client, {"account": str(account.id), "action": "cancel"})

    assert returned(response) == [("error", "access_denied"), ("state", STATE)]
    no_code()


@pytest.mark.parametrize("port", ["1", "80", "65535"])
def test_any_port_of_the_loopback_is_accepted(client, provider, port):
    account = signed(client, provider)
    redirect = f"http://127.0.0.1:{port}/callback"

    response = connect(client, account, url(redirect_uri=redirect))

    assert response.status_code == 302
    assert response["Location"].startswith(redirect + "?code=")


@pytest.mark.parametrize(
    "changes",
    [
        {"redirect_uri": value}
        for value in [
            "http://127.0.0.1.evil.example/callback",
            "http://127.0.0.1.evil.example:80/callback",
            "http://127.0.0.1:80@evil.example/callback",
            "http://user@127.0.0.1:80/callback",
            "http://localhost:80/callback",
            "https://127.0.0.1:80/callback",
            "HTTP://127.0.0.1:80/callback",
            "http://127.0.0.1/callback",
            "http://127.0.0.1:80/callback/",
            "http://127.0.0.1:80/outro",
            "http://127.0.0.1:80/callback?x=1",
            "http://127.0.0.1:80/callback#f",
            "http://127.0.0.1:80/%63allback",
            "http://127.0.0.1:0/callback",
            "http://127.0.0.1:08080/callback",
            "http://127.0.0.1:65536/callback",
            "http://127.0.0.1:99999/callback",
            "http://127.0.0.1:８０/callback",
            "http://127.1:80/callback",
            "http://0x7f.0.0.1:80/callback",
            "http://[::ffff:127.0.0.1]:80/callback",
            "http://127.0.0.1:80/callback\n",
            "//127.0.0.1:80/callback",
            "",
        ]
    ]
    + [
        {"redirect_uri": None},
        {"redirect_uri": [REDIRECT, REDIRECT]},
        {"redirect_uri": [REDIRECT, "http://evil.example/callback"]},
        {"client_id": "outro"},
        {"client_id": None},
        {"client_id": ["anchor-desktop", "anchor-desktop"]},
    ],
)
def test_a_request_without_a_safe_return_never_redirects(client, provider, changes):
    account = signed(client, provider)

    response = get(client, url(**changes))

    assert INVALID in page(response, 400)
    assert INVALID in page(connect(client, account, url(**changes)), 400)
    no_code()


def test_a_parameter_repeated_under_an_encoded_name_is_repeated(client, provider):
    response = get(client, url() + "&client%5fid=anchor-desktop")

    assert INVALID in page(response, 400)


@pytest.mark.parametrize(
    ("changes", "error", "keeps_state"),
    [
        ({"code_challenge": None}, "invalid_request", True),
        ({"code_challenge": "a" * 42}, "invalid_request", True),
        ({"code_challenge": "a" * 44}, "invalid_request", True),
        ({"code_challenge": "a" * 42 + "+"}, "invalid_request", True),
        ({"code_challenge": "a" * 43 + "\n"}, "invalid_request", True),
        ({"code_challenge": [CHALLENGE, CHALLENGE]}, "invalid_request", True),
        ({"code_challenge_method": None}, "invalid_request", True),
        ({"code_challenge_method": "plain"}, "invalid_request", True),
        ({"code_challenge_method": "s256"}, "invalid_request", True),
        ({"device_id": None}, "invalid_request", True),
        ({"device_id": "b" * 31}, "invalid_request", True),
        ({"device_id": "B" * 32}, "invalid_request", True),
        ({"response_type": None}, "invalid_request", True),
        ({"response_type": ["code", "code"]}, "invalid_request", True),
        ({"response_type": "token"}, "unsupported_response_type", True),
        ({"state": None}, "invalid_request", False),
        ({"state": ""}, "invalid_request", False),
        ({"state": "a" * 513}, "invalid_request", False),
        ({"state": "com espaço"}, "invalid_request", False),
        ({"state": "com espaco"}, "invalid_request", False),
        ({"state": "linha\nnova"}, "invalid_request", False),
        ({"state": [STATE, STATE]}, "invalid_request", False),
    ],
)
def test_a_bad_request_goes_back_to_the_anchor_without_a_code(
    client, provider, changes, error, keeps_state
):
    expected = [("error", error)] + ([("state", STATE)] if keeps_state else [])

    # Sem sessão: nem o login começa.
    assert returned(get(client, url(**changes))) == expected
    signed(client, provider)
    assert returned(get(client, url(**changes))) == expected
    account = Account.objects.get()
    assert returned(connect(client, account, url(**changes))) == expected
    no_code()


def test_an_unknown_parameter_is_ignored_and_not_carried(client, provider):
    response = get(client, url(scope="openid", next="https://evil.example"))

    assert response["Location"].startswith(fake.AUTHORIZE + "?")
    code, state = provider.authorize(response["Location"])
    back = get(client, "/login/callback", {"code": code, "state": state})
    assert_same_request(back["Location"])


def test_the_state_comes_back_encoded(client, provider):
    account = signed(client, provider)
    state = 'a&code=x#"%+' + "a" * 500

    response = connect(client, account, url(state=state))

    query = returned(response)
    assert [name for name, _ in query] == ["code", "state"]
    assert dict(query)["state"] == state


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"action": "Conectar"},
        {"action": "yes"},
        {"action": ["connect", "connect"]},
        {"action": ["cancel", "connect"]},
    ],
)
def test_only_the_exact_answer_connects(client, provider, fields):
    account = signed(client, provider)

    response = send(client, {"account": str(account.id)} | fields)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    no_code()


@pytest.mark.parametrize(
    "posted",
    [None, "", "00000000-0000-7000-8000-000000000000", "both"],
)
def test_connecting_needs_the_account_that_was_shown(client, provider, posted):
    account = signed(client, provider)
    fields = {"action": "connect"}
    if posted == "both":
        fields["account"] = [str(account.id), str(account.id)]
    elif posted is not None:
        fields["account"] = posted

    response = send(client, fields)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    no_code()


def test_an_account_swapped_in_another_tab_is_not_connected(client, provider):
    first = signed(client, provider)
    page(get(client, url()))
    provider.subject = "pessoa-2"
    second = signed(client, provider)
    assert second.id != first.id

    response = connect(client, first)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    no_code()


def test_the_answer_comes_only_from_the_body_and_the_request_only_from_the_url(client, provider):
    account = signed(client, provider)

    from_url = send(client, {}, url(account=str(account.id), action="connect"))
    assert from_url.status_code == 302
    assert_same_request(from_url["Location"])
    no_code()

    forged = {
        "account": str(account.id),
        "action": "connect",
        "redirect_uri": "http://127.0.0.1:1/callback",
        "state": "outro",
        "code_challenge": "c" * 43,
    }
    query = dict(returned(send(client, forged)))
    assert query["state"] == STATE
    assert AuthorizationCode.objects.get().code_challenge == CHALLENGE


def test_connecting_without_a_session_issues_nothing(client, provider):
    account = signed(client, provider)
    client.cookies.clear()

    response = connect(client, account)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    no_code()


@pytest.mark.parametrize("method", ["head", "put", "options", "delete"])
def test_only_get_and_post_exist(client, provider, method):
    signed(client, provider)

    response = getattr(client, method)(url(), secure=True)

    assert response.status_code == 405
    assert response["Allow"] == "GET, POST"
    no_code()


def test_a_form_without_the_csrf_token_shows_the_invalid_page(provider):
    client = Client(enforce_csrf_checks=True)
    account = signed(client, provider)
    body = page(get(client, url()))
    fields = {"account": str(account.id), "action": "connect"}

    def send_with_origin(data):
        return client.post(url(), data, secure=True, headers={"origin": "https://testserver"})

    refused = send_with_origin(fields)
    assert INVALID in page(refused, 403)
    assert refused["Cache-Control"] == "no-store"
    assert refused["X-Frame-Options"] == "DENY"
    no_code()

    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', body)[1]
    assert returned(send_with_origin(fields | {"csrfmiddlewaretoken": token}))


def test_a_refused_form_elsewhere_keeps_the_session(provider):
    client = Client(enforce_csrf_checks=True)
    signed(client, provider)

    response = client.post("/logout", secure=True)

    assert response.status_code == 403
    assert INVALID not in response.content.decode()
    assert signed_in(client)


def arrange(reason, account):
    if reason == NO_SUBSCRIPTION:
        BackupSubscription.objects.all().delete()
    elif reason == CLOSED:
        BackupSubscription.objects.update(ends_at=timezone.now() - 31 * DAY)
    elif reason == DEVICE_LIMIT:
        use_devices(account, 5)
    else:
        Account.objects.filter(pk=account.pk).update(email="")


@pytest.mark.parametrize(
    ("reason", "way_out", "other"),
    [
        (NO_SUBSCRIPTION, OTHER_ACCOUNT, AGAIN),
        (CLOSED, OTHER_ACCOUNT, AGAIN),
        (DEVICE_LIMIT, OTHER_ACCOUNT, AGAIN),
        (NO_EMAIL, AGAIN, OTHER_ACCOUNT),
    ],
)
def test_an_account_that_cannot_connect_is_told_why(client, provider, reason, way_out, other):
    account = signed(client, provider)
    arrange(reason, account)

    body = page(get(client, url()))

    for text in [reason, BACK, way_out, '<form method="post">']:
        assert text in body, text
    for text in [CONNECT, other, SENDS, WARNING]:
        assert text not in body, text
    back = send(client, {"account": str(account.id), "action": "cancel"})
    assert returned(back) == [("error", "access_denied"), ("state", STATE)]
    no_code()


@pytest.mark.parametrize("reason", [NO_SUBSCRIPTION, CLOSED, DEVICE_LIMIT, NO_EMAIL])
def test_what_changes_after_the_consent_page_still_counts(client, provider, reason):
    account = signed(client, provider)
    assert CONNECT in page(get(client, url()))
    arrange(reason, account)

    response = connect(client, account)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    assert reason in page(get(client, response["Location"]))
    no_code()


def test_the_fifth_device_can_connect_again(client, provider):
    account = signed(client, provider)
    use_devices(account, 5, device_id=DEVICE)

    assert CONNECT in page(get(client, url()))
    assert dict(returned(connect(client, account)))["code"]


def test_a_cancelled_subscription_connects_to_download_only(client, provider):
    account = signed(client, provider, subscribed=False)
    subscribe(account, ends_in=-10 * DAY)

    body = page(get(client, url()))

    assert ONLY_READS in body and CONNECT in body
    assert SENDS not in body
    assert dict(returned(connect(client, account)))["code"]


def test_the_email_is_shown_escaped(client, provider):
    account = signed(client, provider)
    Account.objects.filter(pk=account.pk).update(email="<b>@x.com")

    body = page(get(client, url()))

    assert "<bdi>&lt;b&gt;@x.com</bdi>" in body


def test_two_clicks_give_two_codes(client, provider):
    account = signed(client, provider)

    first = dict(returned(connect(client, account)))["code"]
    second = dict(returned(connect(client, account)))["code"]

    assert first != second
    assert AuthorizationCode.objects.filter(used_at__isnull=True).count() == 2


@pytest.mark.parametrize("kind", ["cancel-switch", "no-email"])
def test_using_another_account_logs_in_again_and_comes_back(client, provider, kind):
    account = signed(client, provider)
    if kind == "no-email":
        Account.objects.filter(pk=account.pk).update(email="")

    response = send(client, {"account": str(account.id), "action": "switch"})

    assert response.status_code == 302
    assert response["Location"].startswith(fake.AUTHORIZE + "?")
    assert not signed_in(client)
    provider.subject = "pessoa-2"
    code, state = provider.authorize(response["Location"])
    back = get(client, "/login/callback", {"code": code, "state": state})
    assert_same_request(back["Location"])
    assert client.session["account_id"] != str(account.id)
    no_code()


def test_using_another_account_keeps_the_session_while_the_provider_is_down(client, provider):
    account = signed(client, provider)
    provider.discovery_response = fake.Response(500)

    response = send(client, {"account": str(account.id), "action": "switch"})

    body = page(response, 400)
    assert f'<a href="{url().replace("&", "&amp;")}">Entrar</a>' in body
    assert signed_in(client)


def test_a_login_that_fails_offers_to_try_the_same_request_again(client, provider):
    response = get(client, url())
    code, state = provider.authorize(response["Location"])
    provider.claim_changes = {"aud": "outro"}

    failed = get(client, "/login/callback", {"code": code, "state": state})

    body = page(failed, 400)
    link = re.search(r'<a href="([^"]+)">Entrar</a>', body)[1].replace("&amp;", "&")
    assert_same_request(link)


def test_the_plain_login_failure_still_offers_the_plain_login(client, provider):
    query = start(client, provider)
    provider.claim_changes = {"aud": "outro"}

    body = page(get(client, "/login/callback", query), 400)

    assert '<a href="/login">Entrar</a>' in body


@pytest.mark.parametrize("name", ["return_to", "next"])
def test_the_login_takes_no_destination_from_the_url(client, provider, name):
    response = get(client, "/login", {name: url()})
    code, state = provider.authorize(response["Location"])

    back = get(client, "/login/callback", {"code": code, "state": state})

    assert back["Location"] == "/"


@pytest.mark.parametrize(
    "destination",
    ["//evil.example/x", "https://evil.example/", "/oauth/authorizeX?a=1", PATH, "", "/logout"],
)
def test_the_login_only_goes_back_to_the_portal_pages_it_knows(rf, destination):
    with pytest.raises(ValueError, match="return_to"):
        start_login(rf.get("/"), destination)


def test_a_code_is_not_issued_for_a_session_that_was_dropped(db):
    account = Account.objects.create()
    subscribe(account)
    signed_at = timezone.now().timestamp()

    def issue():
        return issue_code(
            account.id, signed_at, DEVICE, CHALLENGE, REDIRECT, authenticated_at=timezone.now()
        )

    assert isinstance(issue(), str)
    devices.disconnect_all(account.pk, timezone.now().timestamp(), authenticated_at=timezone.now())
    assert issue() is Denied.INVALID
    assert AuthorizationCode.objects.count() == 1


def test_sessions_dropped_after_the_page_was_read_still_issue_nothing(
    client, provider, monkeypatch
):
    account = signed(client, provider)

    read_session = session.current_account

    def read_then_drop(request):
        # A revogação entra logo depois de a view ler a sessão, antes de ela pedir o code.
        found = read_session(request)
        devices.disconnect_all(
            account.pk, timezone.now().timestamp(), authenticated_at=timezone.now()
        )
        return found

    monkeypatch.setattr("apps.accounts.session.current_account", read_then_drop)

    response = connect(client, account)

    assert response.status_code == 302
    assert_same_request(response["Location"])
    no_code()


@pytest.mark.django_db(transaction=True)
def test_issuing_waits_for_whoever_is_dropping_the_sessions():
    account = Account.objects.create()
    subscribe(account)
    signed_at = timezone.now().timestamp()
    outcomes = []

    def run():
        try:
            outcomes.append(
                issue_code(
                    account.id,
                    signed_at,
                    DEVICE,
                    CHALLENGE,
                    REDIRECT,
                    authenticated_at=timezone.now(),
                )
            )
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        # `no_key`: a trava que não barra o `INSERT` do code pela chave estrangeira.
        Account.objects.select_for_update(no_key=True).get(pk=account.pk)
        thread.start()
        blocked = _wait_for_blocked(1, 3)
        devices.disconnect_all(
            account.pk, timezone.now().timestamp(), authenticated_at=timezone.now()
        )
    thread.join(15)

    assert blocked, outcomes
    assert outcomes == [Denied.INVALID]
    no_code()


def test_the_device_limit_text_says_the_real_limit():
    assert f" {MAX_DEVICES} aparelhos" in DEVICE_LIMIT


def test_the_device_limit_page_points_to_the_devices(client, provider):
    account = signed(client, provider)
    use_devices(account, MAX_DEVICES)

    body = page(get(client, url()))

    assert DEVICE_LIMIT in body and DEVICES_LINK in body


def test_an_unexpected_failure_reports_nothing_of_the_request(
    client, provider, monkeypatch, caplog
):
    reports = []

    def capture(sender, request, **_):
        # O log de acesso do servidor WSGI lê o campo depois da resposta: esvaziar, não apagar.
        assert request.META["RAW_URI"] == request.META["REQUEST_URI"] == ""
        reporter = ExceptionReporter(request, *sys.exc_info())
        reports.append(reporter.get_traceback_text() + reporter.get_traceback_html())

    def boom(*args, **kwargs):
        raise RuntimeError("falha inesperada")

    account = signed(client, provider)
    monkeypatch.setattr("apps.oauth.authorize.issue_code", boom)
    caplog.set_level(logging.DEBUG)
    client.raise_request_exception = False
    got_request_exception.connect(capture)
    # A URL também chega pelo `Referer` do próprio formulário e por campos do servidor WSGI.
    name = "Notebook da pessoa"
    fields = {"account": str(account.id), "action": "connect", "label": name}
    full = f"https://testserver{url()}"
    try:
        response = client.post(
            url(), fields, secure=True, HTTP_REFERER=full, RAW_URI=url(), REQUEST_URI=url()
        )
    finally:
        got_request_exception.disconnect(capture)

    assert response.status_code == 500
    [report] = reports
    assert "falha inesperada" in report
    for secret in [STATE, CHALLENGE, str(account.id), name]:
        assert secret not in report
        assert secret not in caplog.text

"""Senha trocada ou conta caída no emissor desconecta os computadores (ADR 0011, item 8).

Os eventos imitam os medidos no Keycloak 26.8.3 (workspace,
`docs/pesquisa/arven/2026-12-28-eventos-keycloak.md`)."""

import base64
import json
import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta
from io import StringIO
from urllib.parse import parse_qs, quote_plus, urlsplit

import idp as fake
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import InterfaceError, OperationalError, connection, transaction
from django.test import Client
from django.utils import timezone
from test_authorize import DEVICE, connect, returned, subscribe
from test_code_exchange import (
    CHALLENGE,
    CODE,
    _wait_for_blocked,
    exchange,
    issued_code,
)
from test_devices import send
from test_login import enter, get
from test_settings import complete_env, load_settings
from test_token_endpoint import DAY, answer

from apps.accounts import fetch, keycloak_events, session
from apps.accounts.models import Account, Identity
from apps.oauth import devices
from apps.oauth.exchange import Denied, issue_code, redeem
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import hash_token

pytestmark = pytest.mark.django_db

ADMIN = "https://idp.invalid/admin/realms/arven"
READER = "leitor-de-eventos"
READER_SECRET = "segredo-do-leitor-marcado"
READER_TOKEN = "token-do-leitor-marcado"
REDIRECT = "http://127.0.0.1:1/callback"
TYPES = ["UPDATE_CREDENTIAL", "UPDATE_PASSWORD", "DELETE_ACCOUNT"]
GOOD_CONFIG = {
    "eventsEnabled": True,
    "adminEventsEnabled": True,
    "eventsExpiration": 7 * 24 * 3600,
    "enabledEventTypes": [*TYPES, "LOGIN"],
}


def ms(moment):
    return int(moment.timestamp() * 1000)


def second(moment):
    return moment.replace(microsecond=0)


def user_event(kind, subject, at, **details):
    return {
        "id": str(uuid.uuid4()),
        "type": kind,
        "userId": subject,
        "time": ms(at),
        "ipAddress": "203.0.113.77",
        "details": {"username": "marcado@example.com", **details},
    }


def admin_event(operation, path, at, details=None, resource="USER"):
    event = {
        "id": str(uuid.uuid4()),
        "operationType": operation,
        "resourceType": resource,
        "resourcePath": path,
        "time": ms(at),
    }
    if details is not None:
        event["details"] = details
    return event


def password_change(subject, at):
    return user_event("UPDATE_CREDENTIAL", subject, at, credential_type="password")


class FakeKeycloak(fake.FakeIdP):
    def __init__(self):
        super().__init__()
        self.events = []
        self.admin_events = []
        self.config = dict(GOOD_CONFIG)
        # Nome do recurso -> resposta que o substitui.
        self.broken = {}
        self.ignores_filters = False
        # Chamado com o nome de cada lista pedida: é por onde o teste faz o relógio andar.
        self.on_list = None

    def respond(self, method, url, body, headers):
        fields = {name: values[0] for name, values in parse_qs(body or "").items()}
        if url == fake.TOKEN and fields.get("grant_type") == "client_credentials":
            pair = f"{quote_plus(READER)}:{quote_plus(READER_SECRET)}"
            basic = base64.b64encode(pair.encode()).decode()
            if "token" in self.broken:
                return self.broken["token"]
            if headers.get("Authorization") != f"Basic {basic}":
                return fake.Response(401)
            return fake.Response(200, json.dumps({"access_token": READER_TOKEN}).encode())
        if not url.startswith(f"{ADMIN}/"):
            return super().respond(method, url, body, headers)
        parts = urlsplit(url)
        name = parts.path.removeprefix(f"{urlsplit(ADMIN).path}/")
        if name in self.broken:
            return self.broken[name]
        if method != "GET" or headers.get("Authorization") != f"Bearer {READER_TOKEN}":
            return fake.Response(401)
        query = parse_qs(parts.query)
        if self.on_list and name != "events/config":
            self.on_list(name)
        if name == "events/config":
            return fake.Response(200, json.dumps(self.config).encode())
        if name == "events":
            rows = self._filtered(self.events, query, {"type": "type"})
        elif name == "admin-events":
            wanted = {"resourceTypes": "resourceType", "operationTypes": "operationType"}
            rows = self._filtered(self.admin_events, query, wanted)
        else:
            return fake.Response(404)
        rows = sorted(rows, key=_time, reverse=True)
        first, size = int(query.get("first", ["0"])[0]), int(query.get("max", ["100"])[0])
        return fake.Response(200, json.dumps(rows[first : first + size]).encode())

    def _filtered(self, rows, query, names):
        if self.ignores_filters:
            return rows
        for parameter, field in names.items():
            if parameter in query:
                rows = [r for r in rows if r.get(field) in query[parameter]]
        return rows

    def asked(self, name):
        path = f"{urlsplit(ADMIN).path}/{name}"
        return [
            parse_qs(urlsplit(url).query)
            for _, url, _, _ in self.requests
            if urlsplit(url).path == path
        ]


def _time(row):
    value = row.get("time")
    return value if isinstance(value, int) else 2**62


@pytest.fixture
def keycloak(monkeypatch, settings):
    server = FakeKeycloak()
    monkeypatch.setattr(fetch, "connect", server.connect)
    settings.OIDC_ISSUER = fake.ISSUER
    settings.OIDC_CLIENT_ID = fake.CLIENT_ID
    settings.OIDC_CLIENT_SECRET = fake.CLIENT_SECRET
    settings.PORTAL_ORIGIN = "https://conta.invalid"
    settings.KEYCLOAK_ADMIN_URL = ADMIN
    settings.EVENTS_CLIENT_ID = READER
    settings.EVENTS_CLIENT_SECRET = READER_SECRET
    return server


@pytest.fixture
def event_time():
    return timezone.now() - timedelta(hours=1)


def person(subject=None):
    subject = subject or str(uuid.uuid4())
    account = Account.objects.create()
    Identity.objects.create(account=account, issuer=fake.ISSUER, subject=subject)
    return account, subject


def device(account, authenticated_at, **fields):
    number = DeviceCredential.objects.count()
    values = {"created_at": timezone.now() - 2 * DAY, "last_used_at": timezone.now() - DAY}
    return DeviceCredential.objects.create(
        account=account,
        device_id=f"{number:032x}",
        token_hash=hash_token(f"{number:043d}"),
        authenticated_at=authenticated_at,
        **(values | fields),
    )


def pending_code(account, authenticated_at):
    number = AuthorizationCode.objects.count()
    return AuthorizationCode.objects.create(
        code_hash=hash_token(f"code{number:039d}"),
        account=account,
        code_challenge=CHALLENGE,
        redirect_uri=REDIRECT,
        authenticated_at=authenticated_at,
    )


def run():
    out = StringIO()
    call_command("revoke_on_account_events", stdout=out)
    return out.getvalue()


def failed_run():
    with pytest.raises(CommandError) as error:
        run()
    return str(error.value)


def revoked(*rows):
    for row in rows:
        row.refresh_from_db()
    return [row.revoked_at is not None for row in rows]


def cut(account):
    account.refresh_from_db()
    return account.logins_valid_after


ADMIN_ID = "9b1de1a2-0000-4000-8000-000000000001"


def triggers(subject, at):
    user = f"users/{subject}"
    disabled = {"previous_enabled": "true", "updated_enabled": "false"}
    return {
        "a pessoa troca ou recupera a senha": ("events", password_change(subject, at)),
        "o nome antigo do evento de senha": (
            "events",
            user_event("UPDATE_PASSWORD", subject, at, credential_type="password"),
        ),
        "a pessoa apaga a própria conta": ("events", user_event("DELETE_ACCOUNT", subject, at)),
        "o admin redefine a senha": (
            "admin_events",
            admin_event("ACTION", f"{user}/reset-password", at),
        ),
        "o admin apaga a senha": (
            "admin_events",
            admin_event(
                "ACTION", f"{user}/credentials/{ADMIN_ID}", at, {"credential_type": "password"}
            ),
        ),
        "o admin desativa a conta": ("admin_events", admin_event("UPDATE", user, at, disabled)),
        "o admin apaga a conta": ("admin_events", admin_event("DELETE", user, at)),
    }


@pytest.mark.parametrize("name", list(triggers(str(uuid.uuid4()), timezone.now())))
def test_a_trigger_drops_what_came_from_an_older_login(keycloak, event_time, name):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    new = device(account, event_time + timedelta(minutes=1))
    old_code = pending_code(account, event_time - timedelta(hours=1))
    new_code = pending_code(account, event_time + timedelta(minutes=1))
    where, event = triggers(subject, event_time)[name]
    getattr(keycloak, where).append(event)

    output = run()

    assert revoked(old, new) == [True, False]
    old_code.refresh_from_db()
    new_code.refresh_from_db()
    assert old_code.used_at is not None and new_code.used_at is None
    assert cut(account) == second(event_time)
    assert account.sessions_valid_after is None
    assert "1 computadores desconectados" in output


def test_a_row_without_the_login_time_counts_by_when_it_was_created(keycloak, event_time):
    account, subject = person()
    older = device(account, None, created_at=event_time - timedelta(minutes=1))
    newer = device(account, None, created_at=event_time + timedelta(minutes=1))
    keycloak.events.append(password_change(subject, event_time))

    run()

    assert revoked(older, newer) == [True, False]


def test_a_login_in_the_same_second_as_the_event_stays(keycloak, event_time):
    account, subject = person()
    at = event_time.replace(microsecond=900_000)
    same = device(account, second(at))
    before = device(account, second(at) - timedelta(seconds=1))
    keycloak.events.append(password_change(subject, at))

    run()

    assert revoked(same, before) == [False, True]


def test_nothing_else_drops_anything(keycloak, event_time):
    # O filtro do servidor não pode ser a única defesa.
    keycloak.ignores_filters = True
    at = event_time

    def otp(kind):
        return lambda s: ("events", user_event(kind, s, at, credential_type="otp"))

    def plain(kind):
        return lambda s: ("events", user_event(kind, s, at, credential_type="password"))

    def admin(operation, tail, details=None, resource="USER"):
        return lambda s: (
            "admin_events",
            admin_event(operation, f"users/{s}{tail}", at, details, resource),
        )

    password = {"credential_type": "password"}
    others = {
        "login": plain("LOGIN"),
        "cadastrar o segundo fator": otp("UPDATE_CREDENTIAL"),
        "remover o segundo fator": otp("REMOVE_CREDENTIAL"),
        "bloqueio permanente": plain("USER_DISABLED_BY_PERMANENT_LOCKOUT"),
        "pedir o e-mail de redefinição": plain("SEND_RESET_PASSWORD"),
        "tentativa de troca recusada": plain("UPDATE_CREDENTIAL_ERROR"),
        "reativar": admin("UPDATE", "", {"updated_enabled": "true"}),
        "editar sem mudar o estado": admin("UPDATE", ""),
        "admin remove o segundo fator": admin(
            "ACTION", f"/credentials/{ADMIN_ID}", {"credential_type": "otp"}
        ),
        "admin manda o e-mail": admin("ACTION", "/execute-actions-email"),
        "mexer na ordem das credenciais": admin(
            "ACTION", f"/credentials/{ADMIN_ID}/moveToFirst", password
        ),
        "tirar um papel": admin("DELETE", "/role-mappings/realm"),
        "outro tipo de recurso": admin("ACTION", "/reset-password", resource="CLIENT"),
        "caminho com sobra": admin("ACTION", "/reset-password/x"),
        "ação errada no caminho certo": admin("CREATE", "/reset-password"),
    }
    rows = {}
    for name, build in others.items():
        account, subject = person()
        rows[name] = (account, device(account, at - timedelta(hours=1)))
        where, event = build(subject)
        getattr(keycloak, where).append(event)
    control, subject = person()
    dropped = device(control, at - timedelta(hours=1))
    keycloak.events.append(password_change(subject, at))
    keycloak.events.append(password_change(str(uuid.uuid4()), at))

    run()

    assert revoked(dropped) == [True]
    wrong = [
        name for name, (account, row) in rows.items() if revoked(row)[0] or cut(account) is not None
    ]
    assert not wrong, wrong


def test_the_server_is_asked_to_filter(keycloak):
    run()

    [events] = keycloak.asked("events")
    [admin] = keycloak.asked("admin-events")
    assert events == {"type": TYPES, "first": ["0"], "max": ["50"]}
    assert admin == {"resourceTypes": ["USER"], "first": ["0"], "max": ["50"]}


def test_the_newest_event_wins_and_a_second_run_changes_nothing(keycloak, event_time):
    account, subject = person()
    older = event_time - timedelta(hours=2)
    between = device(account, event_time - timedelta(hours=1))
    keycloak.events += [password_change(subject, older), password_change(subject, event_time)]

    run()
    assert revoked(between) == [True]
    between.refresh_from_db()
    first = between.revoked_at
    keycloak.events = [password_change(subject, older)]

    assert "0 computadores desconectados" in run()

    between.refresh_from_db()
    assert between.revoked_at == first
    assert cut(account) == second(event_time)


def test_a_session_from_before_the_event_no_longer_connects(client, keycloak):
    keycloak.claim_changes = {"auth_time": int(timezone.now().timestamp()) - 3}
    enter(client, keycloak)
    account = Account.objects.get(pk=client.session["account_id"])
    subscribe(account)
    subject = keycloak.subject
    assert get(client, "/").status_code == 200
    assert returned(connect(client, account))[0][0] == "code"

    keycloak.events.append(password_change(subject, timezone.now() - timedelta(seconds=1)))
    run()

    response = get(client, "/")
    assert (response.status_code, response.get("Location")) == (302, "/login")
    before = AuthorizationCode.objects.count()
    connect(client, account)
    assert AuthorizationCode.objects.count() == before


def test_disconnect_all_after_the_event_does_not_rejuvenate_the_session(client, keycloak):
    keycloak.claim_changes = {"auth_time": int(timezone.now().timestamp()) - 3}
    enter(client, keycloak)
    keycloak.events.append(password_change(keycloak.subject, timezone.now() - timedelta(seconds=1)))
    # Antes da leitura, quem tem a sessão antiga a renova com "Desconectar todos".
    assert send(client, "/devices/disconnect-all").status_code == 302
    assert get(client, "/").status_code == 200

    run()

    assert get(client, "/").status_code == 302


def test_a_login_held_back_and_delivered_after_the_event_is_old(keycloak):
    enter(Client(), keycloak)
    now = int(timezone.now().timestamp())
    keycloak.events.append(password_change(keycloak.subject, timezone.now() - timedelta(seconds=1)))
    run()

    # A senha antiga foi aceita antes do evento, e a volta só chega agora.
    keycloak.claim_changes = {"auth_time": now - 3}
    late = Client()
    assert enter(late, keycloak).status_code == 302
    assert get(late, "/").status_code == 302

    keycloak.claim_changes = {}
    fresh = Client()
    enter(fresh, keycloak)
    assert get(fresh, "/").status_code == 200


def test_the_login_time_goes_from_the_session_to_the_credential(client, keycloak, signing_key):
    typed = int(timezone.now().timestamp()) - 3
    keycloak.claim_changes = {"auth_time": typed}
    enter(client, keycloak)
    account = Account.objects.get(pk=client.session["account_id"])
    subscribe(account)
    code = returned(connect(client, account))[0][1]

    stored = AuthorizationCode.objects.get(code_hash=hash_token(code)).authenticated_at
    assert stored == datetime.fromtimestamp(typed, UTC)
    response = exchange(Client(), code=code)
    assert answer(response)[0] == 200
    [credential] = DeviceCredential.objects.all()
    assert credential.authenticated_at == datetime.fromtimestamp(typed, UTC)


def test_a_code_is_not_issued_to_a_login_older_than_the_cut(db):
    account = Account.objects.create(logins_valid_after=second(timezone.now()))
    subscribe(account)
    limit = account.logins_valid_after

    def issue(authenticated_at):
        return issue_code(
            account.id,
            timezone.now().timestamp(),
            DEVICE,
            CHALLENGE,
            "http://127.0.0.1:49152/callback",
            authenticated_at=authenticated_at,
        )

    assert isinstance(issue(limit), str)
    assert issue(limit - timedelta(seconds=1)) is Denied.INVALID
    assert AuthorizationCode.objects.count() == 1


@pytest.mark.parametrize("recorded", [True, False])
def test_a_code_from_a_login_older_than_the_cut_is_not_exchanged(client, signing_key, recorded):
    # Com e-mail: sem ele a troca seria recusada por outro motivo.
    account = Account.objects.create(email="pessoa@example.com")
    subscribe(account)
    created = timezone.now() - timedelta(seconds=5)
    row = issued_code(account, created_at=created)
    AuthorizationCode.objects.filter(pk=row.pk).update(
        authenticated_at=created - DAY if recorded else None
    )
    Account.objects.filter(pk=account.pk).update(logins_valid_after=created + timedelta(seconds=1))

    response = exchange(client, code=CODE)

    assert answer(response) == (400, {"error": "invalid_grant"})
    assert not DeviceCredential.objects.exists()


def test_every_page_is_read(keycloak, event_time):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))
    later = event_time + timedelta(minutes=1)
    keycloak.events += [password_change(str(uuid.uuid4()), later) for _ in range(120)]

    run()

    assert revoked(old) == [True]
    # Cada página repete as 5 últimas da anterior: há eventos no mesmo milissegundo.
    assert [query["first"] for query in keycloak.asked("events")] == [["0"], ["45"], ["90"]]


def test_at_the_page_limit_the_newest_events_are_already_applied(keycloak, event_time, monkeypatch):
    monkeypatch.setattr(keycloak_events, "MAX_PAGES", 2)
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))
    earlier = event_time - timedelta(minutes=1)
    keycloak.events += [password_change(str(uuid.uuid4()), earlier) for _ in range(200)]

    message = failed_run()

    assert "limite de páginas" in message
    assert revoked(old) == [True]
    assert len(keycloak.asked("events")) == 2


@pytest.mark.parametrize("down", ["events", "admin-events", "events/config"])
def test_one_list_that_fails_does_not_stop_the_others(keycloak, event_time, down):
    first, one = person()
    second_account, two = person()
    by_user = device(first, event_time - timedelta(hours=1))
    by_admin = device(second_account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(one, event_time))
    keycloak.admin_events.append(admin_event("DELETE", f"users/{two}", event_time))
    keycloak.broken[down] = fake.Response(500)

    message = failed_run()

    assert down in message
    assert revoked(by_user, by_admin) == [down != "events", down != "admin-events"]


@pytest.mark.parametrize("failure", [OperationalError, InterfaceError, Account.DoesNotExist])
def test_one_account_that_fails_does_not_stop_the_others(
    keycloak, event_time, monkeypatch, failure
):
    broken, one = person()
    fine, two = person()
    stays = device(broken, event_time - timedelta(hours=1))
    goes = device(fine, event_time - timedelta(hours=1))
    keycloak.events += [password_change(one, event_time), password_change(two, event_time)]
    real = devices.revoke_older_logins

    def fail_one(account_id, *args):
        if account_id == broken.id:
            raise failure("marcado@example.com")
        return real(account_id, *args)

    monkeypatch.setattr(devices, "revoke_older_logins", fail_one)

    message = failed_run()

    assert "banco" in message and "marcado" not in message
    assert revoked(stays, goes) == [False, True]


@pytest.mark.parametrize(
    "change",
    [
        {"eventsEnabled": False},
        {"adminEventsEnabled": False},
        {"enabledEventTypes": ["LOGIN", "UPDATE_PASSWORD", "DELETE_ACCOUNT"]},
        {"enabledEventTypes": ["UPDATE_CREDENTIAL", "DELETE_ACCOUNT"]},
        {"enabledEventTypes": ["UPDATE_CREDENTIAL", "UPDATE_PASSWORD"]},
        {"eventsExpiration": 7 * 24 * 3600 - 1},
    ],
)
def test_a_realm_that_would_lose_events_is_an_error(keycloak, event_time, change):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))
    keycloak.config.update(change)

    message = failed_run()

    assert "configuração de eventos" in message
    # O que ainda se lê é aplicado.
    assert revoked(old) == [True]


@pytest.mark.parametrize("expiration", [0, None, 30 * 24 * 3600])
def test_keeping_events_longer_is_fine(keycloak, expiration):
    keycloak.config["eventsExpiration"] = expiration
    if expiration is None:
        del keycloak.config["eventsExpiration"]

    assert "0 computadores desconectados" in run()


@pytest.mark.parametrize(
    "where, answer_instead",
    [
        ("token", fake.Response(401)),
        ("token", fake.Response(200, b"{}")),
        ("events", fake.Response(401)),
        ("events", fake.Response(200, b"nao e json")),
        ("events", fake.Response(200, b'{"error": "x"}')),
        ("events", fake.Response(200, b'[1, "x"]')),
        ("events", fake.Response(200, b"[" + b" " * (1024 * 1024) + b"]")),
    ],
)
def test_an_unreadable_answer_is_an_error(keycloak, event_time, where, answer_instead):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))
    keycloak.broken[where] = answer_instead

    failed_run()

    assert revoked(old) == [False]
    assert cut(account) is None


def test_a_page_larger_than_the_login_limit_is_read(keycloak, event_time):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    event = password_change(subject, event_time)
    event["details"]["padding"] = "x" * (200 * 1024)
    keycloak.events.append(event)

    run()

    assert revoked(old) == [True]


def test_a_list_is_only_accepted_when_the_caller_asks(keycloak):
    keycloak.discovery_response = fake.Response(200, b"[]")
    url = fake.DISCOVERY

    with pytest.raises(fetch.FetchError):
        fetch.fetch_json(url)
    keycloak.discovery_response = fake.Response(200, b"[]")
    assert fetch.fetch_json(url, expect=list) == []


def test_a_trigger_without_its_fields_is_an_error_and_the_rest_applies(keycloak, event_time):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    no_type = user_event("UPDATE_CREDENTIAL", str(uuid.uuid4()), event_time)
    no_user = user_event("DELETE_ACCOUNT", None, event_time)
    no_time = password_change(str(uuid.uuid4()), event_time)
    no_time["time"] = "ontem"
    no_details = admin_event("ACTION", f"users/{uuid.uuid4()}/credentials/{ADMIN_ID}", event_time)
    keycloak.events += [no_type, no_user, no_time, password_change(subject, event_time)]
    keycloak.admin_events.append(no_details)

    message = failed_run()

    assert "4 eventos sem os campos" in message
    assert revoked(old) == [True]


def test_an_event_from_the_future_is_not_applied(keycloak):
    account, subject = person()
    old = device(account, timezone.now() - DAY)
    keycloak.events.append(password_change(subject, timezone.now() + timedelta(minutes=5)))

    message = failed_run()

    assert "no futuro" in message
    assert revoked(old) == [False]
    assert cut(account) is None


def test_an_event_a_little_ahead_of_the_clock_applies(keycloak):
    account, subject = person()
    old = device(account, timezone.now() - DAY)
    keycloak.events.append(password_change(subject, timezone.now() + timedelta(seconds=30)))

    run()

    assert revoked(old) == [True]


def test_no_secret_address_or_ip_reaches_the_output(keycloak, event_time, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    marks = [READER_SECRET, READER_TOKEN, "marcado@example.com", "203.0.113.77"]
    keycloak.events.append(user_event("UPDATE_CREDENTIAL", "quem", event_time))
    real = keycloak.connect

    def failing(host, port):
        connection = real(host, port)
        send_request = connection.request

        def request(method, path, body=None, headers=None):
            if "admin-events" in path:
                raise ValueError(f"Invalid header value {headers['Authorization']!r} {marks[2]}")
            send_request(method, path, body, headers)

        connection.request = request
        return connection

    monkeypatch.setattr(fetch, "connect", failing)

    with pytest.raises(CommandError) as error:
        run()

    text = str(error.value) + caplog.text
    assert "admin-events" in text
    leaked = [mark for mark in marks if mark in text]
    assert not leaked, leaked
    assert error.value.__cause__ is None and error.value.__suppress_context__


def slow(keycloak, monkeypatch, slow_list):
    """Cada página de `slow_list` leva 30 s no relógio do leitor."""
    elapsed = [0.0]
    monkeypatch.setattr(keycloak_events, "monotonic", lambda: elapsed[0])

    def advance(name):
        if name == slow_list:
            elapsed[0] += 30

    keycloak.on_list = advance


def lists_asked(keycloak):
    paths = [urlsplit(url).path for _, url, _, _ in keycloak.requests]
    return [p.rsplit("/", 1)[1] for p in paths if p.endswith(("/events", "/admin-events"))]


def test_a_flood_of_user_events_does_not_hide_what_the_admin_did(keycloak, event_time, monkeypatch):
    slow(keycloak, monkeypatch, "events")
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.admin_events.append(
        admin_event("ACTION", f"users/{subject}/reset-password", event_time)
    )
    noisy = str(uuid.uuid4())
    keycloak.events += [password_change(noisy, event_time) for _ in range(200)]

    message = failed_run()

    assert revoked(old) == [True]
    assert "events: o prazo total acabou" in message and "admin-events:" not in message
    # O prazo corta a lista, e a de admin foi pedida primeiro.
    assert lists_asked(keycloak) == ["admin-events", "events", "events"]


def test_a_slow_admin_list_leaves_time_for_the_user_events(keycloak, event_time, monkeypatch):
    slow(keycloak, monkeypatch, "admin-events")
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))
    tail = f"users/{uuid.uuid4()}/role-mappings/realm"
    keycloak.admin_events += [admin_event("DELETE", tail, event_time) for _ in range(200)]

    message = failed_run()

    assert revoked(old) == [True]
    assert "admin-events: o prazo total acabou" in message
    assert lists_asked(keycloak) == ["admin-events", "events"]


def test_a_slow_token_does_not_take_the_admin_list_out(keycloak, event_time, monkeypatch):
    elapsed = [0.0]
    monkeypatch.setattr(keycloak_events, "monotonic", lambda: elapsed[0])
    real = keycloak_events._token

    def slow_token(*args):
        elapsed[0] += 30
        return real(*args)

    monkeypatch.setattr(keycloak_events, "_token", slow_token)
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    keycloak.admin_events.append(
        admin_event("ACTION", f"users/{subject}/reset-password", event_time)
    )

    run()

    assert revoked(old) == [True]


def count_cuts(monkeypatch):
    cuts = []
    real = devices.revoke_older_logins

    def counting(account_id, cutoff, now):
        cuts.append(cutoff)
        return real(account_id, cutoff, now)

    monkeypatch.setattr(devices, "revoke_older_logins", counting)
    return cuts


def test_repeated_events_of_one_person_cut_once(keycloak, event_time, monkeypatch):
    cuts = count_cuts(monkeypatch)
    _, subject = person()
    keycloak.events += [
        password_change(subject, event_time - timedelta(minutes=minutes)) for minutes in range(3)
    ]

    run()

    assert cuts == [second(event_time)]


def test_repeated_events_of_someone_not_in_the_portal_are_looked_up_once(
    keycloak, event_time, django_assert_num_queries
):
    stranger = str(uuid.uuid4())
    keycloak.events += [
        password_change(stranger, event_time - timedelta(minutes=minutes)) for minutes in range(3)
    ]

    with django_assert_num_queries(1):
        assert "1 pessoas sem conta" in run()


def test_an_account_that_failed_is_not_tried_again_in_the_same_run(
    keycloak, event_time, monkeypatch
):
    _, subject = person()
    keycloak.events += [
        password_change(subject, event_time - timedelta(minutes=minutes)) for minutes in range(3)
    ]
    tries = []

    def fail(account_id, *args):
        tries.append(account_id)
        raise OperationalError

    monkeypatch.setattr(devices, "revoke_older_logins", fail)

    assert "banco" in failed_run()
    assert len(tries) == 1


def test_a_newer_event_still_cuts_after_an_older_one(keycloak, event_time, monkeypatch):
    cuts = count_cuts(monkeypatch)
    account, subject = person()
    older = event_time - timedelta(hours=2)
    between = device(account, event_time - timedelta(hours=1))
    keycloak.admin_events.append(admin_event("ACTION", f"users/{subject}/reset-password", older))
    keycloak.events.append(password_change(subject, event_time))

    run()

    assert cuts == [second(older), second(event_time)]
    assert revoked(between) == [True]


def test_an_item_that_is_not_an_event_does_not_lose_the_page(keycloak, event_time):
    account, subject = person()
    old = device(account, event_time - timedelta(hours=1))
    page = [1, password_change(subject, event_time)]
    keycloak.broken["events"] = fake.Response(200, json.dumps(page).encode())

    message = failed_run()

    assert "1 eventos sem os campos" in message
    assert revoked(old) == [True]


def test_an_admin_action_on_an_id_that_is_not_a_uuid_is_reported(keycloak, event_time):
    keycloak.admin_events.append(
        admin_event("ACTION", "users/f:ldap:joao/reset-password", event_time)
    )

    assert "1 eventos sem os campos" in failed_run()


def test_disconnect_all_refuses_a_login_cut_while_the_request_waited(client, keycloak, monkeypatch):
    enter(client, keycloak)
    account = Account.objects.get(pk=client.session["account_id"])
    cut_at = second(timezone.now()) + timedelta(seconds=1)
    fresh = device(account, cut_at + timedelta(minutes=1))
    read_session = session.current_account

    def read_then_cut(request):
        found = read_session(request)
        Account.objects.filter(pk=account.pk).update(logins_valid_after=cut_at)
        return found

    monkeypatch.setattr("apps.accounts.session.current_account", read_then_cut)

    assert send(client, "/devices/disconnect-all").status_code == 302

    account.refresh_from_db()
    assert account.sessions_valid_after is None
    assert revoked(fresh) == [False]


def test_a_session_without_the_login_time_has_to_enter_again(client, keycloak):
    enter(client, keycloak)
    assert get(client, "/").status_code == 200
    current = client.session
    del current["authenticated_at"]
    current.save()

    response = get(client, "/")

    assert (response.status_code, response.get("Location")) == (302, "/login")


def test_a_credential_already_revoked_keeps_its_date(keycloak, event_time):
    account, subject = person()
    earlier = timezone.now() - 2 * DAY
    row = device(account, event_time - timedelta(hours=1), revoked_at=earlier)
    keycloak.events.append(password_change(subject, event_time))

    assert "0 computadores desconectados" in run()

    row.refresh_from_db()
    assert row.revoked_at == earlier


def test_the_same_subject_at_another_issuer_is_another_person(keycloak, event_time):
    subject = str(uuid.uuid4())
    # A do outro emissor nasce primeiro: sem o filtro pelo emissor, é ela que a consulta acharia.
    other = Account.objects.create()
    Identity.objects.create(account=other, issuer="https://outro.invalid", subject=subject)
    account, _ = person(subject)
    mine = device(account, event_time - timedelta(hours=1))
    theirs = device(other, event_time - timedelta(hours=1))
    keycloak.events.append(password_change(subject, event_time))

    run()

    assert revoked(mine, theirs) == [True, False]


def test_an_old_code_gives_the_credential_its_own_time_as_the_login(client, signing_key):
    account = Account.objects.create(email="pessoa@example.com")
    subscribe(account)
    created = timezone.now() - timedelta(seconds=5)
    issued_code(account, created_at=created)

    assert answer(exchange(client, code=CODE))[0] == 200

    [credential] = DeviceCredential.objects.all()
    assert credential.authenticated_at == created


@pytest.mark.django_db(transaction=True)
def test_the_cut_waits_for_an_exchange_in_flight_and_catches_it():
    account = Account.objects.create()
    cut_at = second(timezone.now())
    outcomes = []

    def run_cut():
        try:
            outcomes.append(devices.revoke_older_logins(account.pk, cut_at, timezone.now()))
        finally:
            connection.close()

    thread = threading.Thread(target=run_cut)
    with transaction.atomic():
        # O que uma troca e um consentimento em voo gravam, ainda sem `commit`.
        Account.objects.select_for_update(no_key=True).get(pk=account.pk)
        row = device(account, cut_at - timedelta(hours=1))
        code = pending_code(account, cut_at - timedelta(hours=1))
        thread.start()
        blocked = _wait_for_blocked(1, 3)
    thread.join(15)

    assert blocked and outcomes == [1], outcomes
    assert revoked(row) == [True]
    code.refresh_from_db()
    assert code.used_at is not None


@pytest.mark.django_db(transaction=True)
def test_a_late_older_cut_does_not_move_a_newer_one_back():
    account = Account.objects.create()
    newer = second(timezone.now())
    older = newer - timedelta(hours=1)
    outcomes = []

    def run_older_cut():
        try:
            outcomes.append(devices.revoke_older_logins(account.pk, older, timezone.now()))
        finally:
            connection.close()

    thread = threading.Thread(target=run_older_cut)
    # Outra execução, que passou de um minuto, grava o corte mais novo e ainda não fez o `commit`.
    with transaction.atomic():
        Account.objects.select_for_update(no_key=True).get(pk=account.pk)
        Account.objects.filter(pk=account.pk).update(logins_valid_after=newer)
        thread.start()
        blocked = _wait_for_blocked(1, 3)
    thread.join(15)

    account.refresh_from_db()
    assert blocked and outcomes == [0], outcomes
    assert account.logins_valid_after == newer


@pytest.mark.django_db(transaction=True)
def test_an_exchange_that_waited_for_the_cut_is_refused():
    account = Account.objects.create(email="pessoa@example.com")
    subscribe(account)
    issued_code(account)
    outcomes = []

    def run_exchange():
        try:
            outcomes.append(redeem(hash_token(CODE), DEVICE))
        finally:
            connection.close()

    thread = threading.Thread(target=run_exchange)
    with transaction.atomic():
        Account.objects.select_for_update(no_key=True).get(pk=account.pk)
        thread.start()
        blocked = _wait_for_blocked(1, 3)
        Account.objects.filter(pk=account.pk).update(
            logins_valid_after=timezone.now() + timedelta(seconds=1)
        )
    thread.join(15)

    assert blocked and outcomes == [Denied.INVALID], outcomes
    assert not DeviceCredential.objects.exists()


def test_the_command_refuses_to_run_without_its_settings(settings):
    for name in ("KEYCLOAK_ADMIN_URL", "EVENTS_CLIENT_ID", "EVENTS_CLIENT_SECRET"):
        assert not hasattr(settings, name)

    assert "config.settings_events" in failed_run()


EVENTS_ENV = {
    "ARVEN_PORTAL_KEYCLOAK_ADMIN_URL": ADMIN,
    "ARVEN_PORTAL_EVENTS_CLIENT_ID": READER,
    "ARVEN_PORTAL_EVENTS_CLIENT_SECRET": READER_SECRET,
}
EVENTS_CODE = "import config.settings_events"
NOTICES_ENV = {
    "ARVEN_PORTAL_SMTP_HOST": "smtp.invalid",
    "ARVEN_PORTAL_SMTP_PORT": "587",
    "ARVEN_PORTAL_SMTP_USER": "portal",
    "ARVEN_PORTAL_SMTP_PASSWORD": "x",
    "ARVEN_PORTAL_MAIL_FROM": "avisos@example.com",
}


def events_env():
    env = complete_env() | EVENTS_ENV
    env.pop("ARVEN_PORTAL_SIGNING_KEY_FILE", None)
    return env


def test_the_events_settings_need_each_variable_and_a_safe_address():
    assert load_settings(events_env(), EVENTS_CODE).returncode == 0

    wrong = []
    for name in EVENTS_ENV:
        env = events_env()
        del env[name]
        result = load_settings(env, EVENTS_CODE)
        if result.returncode == 0 or f"missing environment variable {name}" not in result.stderr:
            wrong.append(name)
    for address in ["http://idp.invalid/admin", "https://localhost/admin", f"{ADMIN}?a=1"]:
        env = events_env() | {"ARVEN_PORTAL_KEYCLOAK_ADMIN_URL": address}
        result = load_settings(env, EVENTS_CODE)
        if result.returncode == 0 or "ARVEN_PORTAL_KEYCLOAK_ADMIN_URL" not in result.stderr:
            wrong.append(address)

    assert not wrong, wrong


@pytest.mark.parametrize(
    "module, variable, value",
    [
        ("config.settings_events", "ARVEN_PORTAL_SIGNING_KEY_FILE", "/x"),
        ("config.settings_login", "ARVEN_PORTAL_EVENTS_CLIENT_SECRET", "x"),
        ("config.settings_token", "ARVEN_PORTAL_EVENTS_CLIENT_SECRET", "x"),
        ("config.settings_notices", "ARVEN_PORTAL_EVENTS_CLIENT_SECRET", "x"),
    ],
)
def test_each_process_refuses_the_secret_of_another(module, variable, value):
    env = events_env() | NOTICES_ENV
    if module != "config.settings_events":
        del env["ARVEN_PORTAL_EVENTS_CLIENT_SECRET"]
    assert load_settings(env, f"import {module}").returncode == 0

    result = load_settings(env | {variable: value}, f"import {module}")

    assert result.returncode != 0 and variable in result.stderr

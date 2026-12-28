"""As respostas fora de `page` (400, 403, 404, 500 e as do token e da revogação) também levam os
cabeçalhos (ADR 0016, bloqueios)."""

import pytest
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import SuspiciousOperation
from django.test import Client

from apps.accounts import session

pytestmark = pytest.mark.django_db

HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'",
}
REFUSED = "O pedido não foi aceito. Abra a página de novo e repita a ação."
MARK = "valormarca-erro"


def ours(response):
    return {name: response.get(name) for name in HEADERS}


def failing(error):
    def fail(*args, **kwargs):
        raise error

    return fail


def test_a_path_that_does_not_exist_has_the_headers(client):
    response = client.get("/nada", secure=True)

    assert response.status_code == 404
    assert ours(response) == HEADERS


def test_an_unexpected_error_has_the_headers_and_does_not_show_it(monkeypatch):
    monkeypatch.setattr(session, "current_account", failing(RuntimeError(MARK)))

    response = Client(raise_request_exception=False).get("/", secure=True)

    assert response.status_code == 500
    assert ours(response) == HEADERS
    assert MARK not in response.content.decode()


def test_an_error_raised_by_another_middleware_has_the_headers(monkeypatch):
    # Só o primeiro middleware vê a resposta que nasce da falha dos outros.
    monkeypatch.setattr(SessionMiddleware, "process_response", failing(RuntimeError(MARK)))

    response = Client(raise_request_exception=False).get("/nada", secure=True)

    assert response.status_code == 500
    assert ours(response) == HEADERS


def test_a_request_refused_as_suspicious_has_the_headers(monkeypatch):
    monkeypatch.setattr(session, "current_account", failing(SuspiciousOperation(MARK)))

    response = Client(raise_request_exception=False).get("/", secure=True)

    assert response.status_code == 400
    assert ours(response) == HEADERS


@pytest.mark.parametrize("path", ["/logout", "/devices/disconnect-all"])
def test_a_form_refused_for_csrf_says_so_in_portuguese(path):
    response = Client(enforce_csrf_checks=True).post(path, secure=True)

    assert response.status_code == 403
    assert REFUSED in response.content.decode()
    # Recarregar reenviaria o mesmo formulário.
    assert '<a href="/">Voltar ao início</a>' in response.content.decode()
    assert ours(response) == HEADERS


def test_the_authorize_form_keeps_its_own_refusal():
    response = Client(enforce_csrf_checks=True).post("/oauth/authorize", secure=True)

    assert response.status_code == 403
    assert "Este pedido de conexão não é válido" in response.content.decode()
    assert REFUSED not in response.content.decode()
    assert response["Referrer-Policy"] == "same-origin"
    assert response["Content-Security-Policy"] == (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )


def test_a_refusal_of_the_token_endpoint_gets_the_headers(client):
    response = client.post("/oauth/token", secure=True)

    assert response.status_code == 400
    assert response["Pragma"] == "no-cache"
    assert ours(response) == HEADERS


def test_a_successful_answer_gets_the_headers_too(client):
    response = client.post(
        "/oauth/revoke",
        data="token=desconhecido&client_id=anchor-desktop",
        content_type="application/x-www-form-urlencoded",
        secure=True,
    )

    assert response.status_code == 200
    assert ours(response) == HEADERS


def test_a_page_that_chose_its_policy_keeps_it(client):
    response = client.get("/", secure=True)

    assert response.status_code == 302
    assert response["Referrer-Policy"] == "same-origin"
    assert response["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"

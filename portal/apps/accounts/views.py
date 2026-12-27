"""Entrar, sair e a página mínima do portal.

Falha de login tem uma só resposta: o motivo vai para o log, nunca para a tela.
"""

import functools
import logging

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http import HttpResponse, HttpResponseRedirect, QueryDict
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.accounts import identity, oidc, session

MAX_CODE_LENGTH = 2048

logger = logging.getLogger(__name__)


def _page(method, referrer="no-referrer", form_action="form-action 'self'; "):
    """O que vale para toda página: método, Host, HTTPS e cabeçalhos."""

    def decorate(view):
        @functools.wraps(view)
        def wrapped(request):
            if request.method != method:
                response = HttpResponse(status=405, headers={"Allow": method})
            elif not _is_served_here(request):
                response = HttpResponse(status=503)
            else:
                response = view(request)
            response["Cache-Control"] = "no-store"
            response["Referrer-Policy"] = referrer
            response["X-Content-Type-Options"] = "nosniff"
            response["X-Frame-Options"] = "DENY"
            response["Content-Security-Policy"] = (
                f"default-src 'none'; {form_action}frame-ancestors 'none'"
            )
            return response

        return wrapped

    return decorate


def _is_served_here(request):
    try:
        request.get_host()
    except DisallowedHost:
        logger.error("page refused: invalid Host (check ARVEN_PORTAL_ALLOWED_HOSTS)")
        return False
    if not request.is_secure():
        logger.error("page refused: no https (check ARVEN_PORTAL_BEHIND_TLS_PROXY)")
        return False
    return True


# `same-origin` e não `no-referrer`: com este o navegador manda `Origin: null` no formulário de
# saída, e a conferência de CSRF o recusaria. Sem `form-action`: o Chromium o aplica também aos
# redirecionamentos depois do formulário, e "Sair" termina na tela do emissor, outra origem.
@_page("GET", referrer="same-origin", form_action="")
def home(request):
    if session.current_account(request) is None:
        return HttpResponseRedirect("/login")
    return render(request, "accounts/home.html")


def start_login(request, return_to="/", leave=False):
    """Começa o login no emissor, que termina em `return_to`."""


@_page("GET")
@sensitive_variables()
def login(request):
    try:
        provider = oidc.discover(settings.OIDC_ISSUER)
    except oidc.LoginRefused as refusal:
        return _failure(request, refusal)
    pending = oidc.new_pending(timezone.now().timestamp())
    session.keep_pending(request, pending)
    return HttpResponseRedirect(
        oidc.authorization_url(provider, settings.OIDC_CLIENT_ID, _redirect_uri(), pending)
    )


@_page("GET")
@sensitive_variables()
def callback(request):
    query = request.GET
    # O relatório de erro do Django mostraria o `code` e o `state` da URL.
    request.GET = QueryDict()
    request.META["QUERY_STRING"] = ""
    state = query.get("state", "")
    pending = session.take_pending(request, state)
    if pending is None:
        # O "voltar" do navegador de quem já entrou não é uma falha. Só o retorno que criou a
        # sessão: qualquer outro pode ser de outra pessoa, que cairia na conta já aberta.
        if (
            session.is_the_return_that_signed_in(request, state)
            and session.current_account(request) is not None
        ):
            return HttpResponseRedirect("/")
        return _failure(request, oidc.LoginRefused("state is unknown, used or too old"))
    try:
        account = _account_from_return(query, pending)
    except oidc.LoginRefused as refusal:
        return _failure(request, refusal)
    session.sign_in(request, account, state)
    # Para uma URL limpa: o `code` não fica na barra nem no histórico da página.
    return HttpResponseRedirect("/")


@_page("POST")
def logout(request):
    request.session.flush()
    return HttpResponseRedirect("/")


@sensitive_variables()
def _account_from_return(query, pending):
    if "error" in query:
        raise oidc.LoginRefused("provider returned an error")
    code = query.get("code", "")
    if not 0 < len(code) <= MAX_CODE_LENGTH:
        raise oidc.LoginRefused("no code in the return")
    issuer, client_id = settings.OIDC_ISSUER, settings.OIDC_CLIENT_ID
    provider = oidc.discover(issuer)
    id_token = oidc.exchange(
        provider,
        client_id,
        settings.OIDC_CLIENT_SECRET,
        code,
        _redirect_uri(),
        pending["verifier"],
    )
    person = oidc.person_of(
        provider,
        id_token,
        issuer=issuer,
        client_id=client_id,
        nonce=pending["nonce"],
        started_at=pending["started_at"],
        now=timezone.now().timestamp(),
    )
    account = identity.account_for(issuer, person.subject)
    if person.email_refused:
        logger.warning("email not stored: %s", person.email_refused)
    identity.keep_email(account, person.email)
    return account


def _redirect_uri():
    return f"{settings.PORTAL_ORIGIN}/login/callback"


def _failure(request, refusal):
    logger.warning("login refused: %s", refusal)
    return render(request, "accounts/failure.html", status=400)

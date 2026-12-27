"""Entrar, sair e a página mínima do portal.

Falha de login com o emissor tem uma só resposta: o motivo vai para o log, nunca para a tela. A
recusa pelo limite de taxa tem página própria.
"""

import logging

from django.conf import settings
from django.db import InterfaceError, InternalError, OperationalError
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.accounts import identity, oidc, session
from apps.accounts.pages import forget_url, page
from apps.throttle import limiter

MAX_CODE_LENGTH = 2048
# Logins que um endereço começa por janela do `limiter` (ADR 0011, item 10). Hipótese, sem uso
# medido. A volta do emissor não conta.
LOGIN_LIMIT = 60
# Além da página inicial, o único lugar para onde um login volta.
AUTHORIZE_RETURN = "/oauth/authorize?"

logger = logging.getLogger(__name__)


# `same-origin` e não `no-referrer`: com este o navegador manda `Origin: null` no formulário de
# saída, e a conferência de CSRF o recusaria. Sem `form-action`: o Chromium o aplica também aos
# redirecionamentos depois do formulário, e "Sair" termina na tela do emissor, outra origem.
@page("GET", referrer="same-origin", directives="")
def home(request):
    if session.current_account(request) is None:
        return HttpResponseRedirect("/login")
    return render(request, "accounts/home.html")


@sensitive_variables()
def start_login(request, return_to="/", leave=False):
    """Começa o login no emissor, que termina em `return_to`. `leave` encerra antes a sessão
    atual, e só depois de o emissor responder.

    `return_to` é um caminho do portal montado pelo servidor, nunca um valor do pedido. Só chamar
    de dentro de uma view com `page`, que põe os cabeçalhos na resposta.
    """
    if return_to != "/" and not return_to.startswith(AUTHORIZE_RETURN):
        raise ValueError("return_to is not a page the login goes back to")
    # Antes de tudo o que custa (o emissor e a sessão), e de encerrar a sessão atual. É o ponto
    # comum de `/login` e do `authorize`, inclusive o "Usar outra conta".
    if (refused := _over_the_limit(request, return_to)) is not None:
        return refused
    try:
        provider = oidc.discover(settings.OIDC_ISSUER)
    except oidc.LoginRefused as refusal:
        return _failure(request, refusal, return_to)
    if leave:
        request.session.flush()
    pending = oidc.new_pending(timezone.now().timestamp()) | {"return_to": return_to}
    session.keep_pending(request, pending)
    return HttpResponseRedirect(
        oidc.authorization_url(provider, settings.OIDC_CLIENT_ID, _redirect_uri(), pending)
    )


@page("GET")
@sensitive_variables()
def login(request):
    return start_login(request)


@page("GET")
@sensitive_variables()
def callback(request):
    query = request.GET
    # O relatório de erro do Django mostraria o `code` e o `state` da URL.
    forget_url(request)
    if (refused := _over_the_limit(request, "/")) is not None:
        return refused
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
        return _failure(
            request,
            oidc.LoginRefused("state is unknown, used or too old"),
            session.pending_return(request),
        )
    return_to = pending.get("return_to", "/")
    try:
        account = _account_from_return(query, pending)
    except oidc.LoginRefused as refusal:
        return _failure(request, refusal, return_to)
    session.sign_in(request, account, state)
    # Para uma URL limpa: o `code` não fica na barra nem no histórico da página.
    return HttpResponseRedirect(return_to)


@page("POST")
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


@sensitive_variables()
def _over_the_limit(request, return_to):
    """A recusa de um login que não pode começar (o pedido não é uma página, o limite encheu ou
    não há como contar), ou `None`."""
    # O navegador diz para que quer a resposta. Uma imagem, um `iframe`, um `fetch` ou uma pré-carga
    # de outro site gastaria o balde de quem o visita: recusa sem contar. Sem os cabeçalhos, segue.
    not_a_page = request.headers.get("Sec-Fetch-Dest", "document") != "document"
    if not_a_page or "prefetch" in request.headers.get("Sec-Purpose", ""):
        logger.warning("login refused: not a page navigation")
        return HttpResponse(status=403)
    ip = limiter.client_ip(request)
    if ip is None:
        logger.error("login refused: no client address (check X-Forwarded-For at the proxy)")
        return HttpResponse(status=503)
    try:
        wait = limiter.retry_after([("login", ip, LOGIN_LIMIT)])
    # O `transaction_timeout` chega como `InternalError`. Só a classe e o SQLSTATE vão para o log:
    # a mensagem pode citar valores.
    except (InterfaceError, InternalError, OperationalError) as error:
        sqlstate = getattr(error.__cause__, "sqlstate", None)
        logger.error("database failure on login: %s %s", type(error).__name__, sqlstate)
        return HttpResponse(status=503)
    if wait is None:
        return None
    context = {"retry": _retry_link(return_to)}
    response = render(request, "accounts/limited.html", context, status=429)
    response["Retry-After"] = str(wait)
    return response


def _retry_link(return_to):
    return "/login" if return_to == "/" else return_to


@sensitive_variables()
def _failure(request, refusal, return_to="/"):
    """`return_to` faz o "Entrar" da página tentar de novo o mesmo pedido."""
    logger.warning("login refused: %s", refusal)
    return render(request, "accounts/failure.html", {"retry": _retry_link(return_to)}, status=400)

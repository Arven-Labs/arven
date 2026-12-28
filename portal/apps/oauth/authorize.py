"""`/oauth/authorize`: o consentimento que entrega o code ao Anchor (ADR 0011, itens 3 e 4).

O consentimento não guarda o pedido: o formulário volta para a mesma URL, e o `POST` a valida de
novo. Só quem vai ao login tem o pedido guardado, junto do login pendente, para voltar a ele.
Os parâmetros saem só da URL; a resposta da pessoa e a conta mostrada, só do corpo.
"""

import logging
import re
from dataclasses import dataclass
from urllib.parse import urlencode

from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from apps.accounts import session
from apps.accounts.pages import forget_url, page, secured
from apps.accounts.views import AUTHORIZE_RETURN, start_login
from apps.entitlements.issuer import Scope
from apps.oauth import devices
from apps.oauth.exchange import Denied, issue_code, may_connect
from apps.oauth.renewal import DEVICE_ID_FORMAT, TOKEN_FORMAT
from apps.oauth.server import CLIENT_ID

logger = logging.getLogger(__name__)

PATH = AUTHORIZE_RETURN.removesuffix("?")
# Só o endereço literal do loopback, com porta e sem zero à esquerda (RFC 8252 §7.3).
_REDIRECT = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/callback")
# ASCII visível.
_STATE = re.compile(r"[\x21-\x7e]{1,512}")
# Sem `form-action`: o formulário termina no loopback ou no emissor, outras origens.
_DIRECTIVES = "base-uri 'none'; "


@dataclass(frozen=True)
class _Request:
    redirect_uri: str
    state: str
    code_challenge: str
    device_id: str

    def path(self) -> str:
        """Este pedido outra vez, só com o que foi validado."""
        return AUTHORIZE_RETURN + urlencode(
            {
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": self.redirect_uri,
                "code_challenge": self.code_challenge,
                "code_challenge_method": "S256",
                "state": self.state,
                "device_id": self.device_id,
            }
        )


@page("GET", "POST", referrer="same-origin", directives=_DIRECTIVES)
@sensitive_post_parameters()
@sensitive_variables()
def authorize(request):
    query = request.GET
    # O relatório de erro do Django mostraria o `state` e o `code_challenge` da URL.
    forget_url(request)

    # Sem cliente e retorno certos não há para onde voltar: a falha fica no portal.
    redirect_uri = _one(query, "redirect_uri")
    match = _REDIRECT.fullmatch(redirect_uri or "")
    if _one(query, "client_id") != CLIENT_ID or not match or int(match[1]) > 65535:
        return _invalid(request, 400)
    asked, error = _validate(query, redirect_uri)
    if error:
        return _back(redirect_uri, error=error, state=asked.state)

    account = session.current_account(request)
    if request.method == "POST":
        return _answer(request, asked, account)
    if account is None:
        return start_login(request, asked.path())
    return _screen(request, asked, account)


def csrf_failure(request, reason=""):
    """No `authorize`, o formulário vencido vira a página de pedido inválido; no resto do
    portal, a de pedido não aceito."""
    # Sem o `reason`: ele pode citar o `Referer`, com a query.
    logger.warning("csrf refused")
    if request.path != PATH:
        return render(request, "accounts/refused.html", status=403)
    return secured(_invalid(request, 403), "same-origin", _DIRECTIVES)


@sensitive_variables()
def _validate(query, redirect_uri):
    """O pedido, ou o código de erro que volta ao loopback (RFC 6749 §4.1.2.1)."""
    state = _one(query, "state") or ""
    if not _STATE.fullmatch(state):
        # Um `state` que não se aceita não é devolvido.
        state = ""
    asked = _Request(
        redirect_uri,
        state,
        _one(query, "code_challenge") or "",
        _one(query, "device_id") or "",
    )
    response_type = _one(query, "response_type")
    if response_type not in (None, "code"):
        return asked, "unsupported_response_type"
    well_formed = (
        response_type == "code"
        and asked.state
        and TOKEN_FORMAT.fullmatch(asked.code_challenge)
        and _one(query, "code_challenge_method") == "S256"
        and DEVICE_ID_FORMAT.fullmatch(asked.device_id)
    )
    return asked, None if well_formed else "invalid_request"


@sensitive_variables()
def _answer(request, asked, account):
    action = _one(request.POST, "action")
    if action == "cancel":
        return _back(asked.redirect_uri, error="access_denied", state=asked.state)
    if action == "switch":
        return start_login(request, asked.path(), leave=True)
    # Só conecta quem respondeu exatamente isto, com a conta que viu na tela ainda na sessão.
    if (
        action != "connect"
        or account is None
        or not account.email
        or _one(request.POST, "account") != str(account.id)
    ):
        return HttpResponseRedirect(asked.path())
    typed = request.POST.getlist("label") or [""]
    label = devices.clean_label(typed[0]) if len(typed) == 1 else None
    if label is None:
        # Um pedido montado à mão traz meio par substituto, que não vira UTF-8 na resposta.
        shown = typed[0].encode("utf-8", "replace").decode()
        return _screen(request, asked, account, refused=shown)
    code = issue_code(
        account.id,
        session.signed_in_at(request),
        asked.device_id,
        asked.code_challenge,
        asked.redirect_uri,
        label,
        authenticated_at=session.authenticated_at(request),
    )
    if isinstance(code, Denied):
        # O `GET` diz por quê.
        return HttpResponseRedirect(asked.path())
    return _back(asked.redirect_uri, code=code, state=asked.state)


@sensitive_variables()
def _screen(request, asked, account, refused=None):
    """A pergunta, ou por que esta conta não pode conectar. `refused` é o rótulo não aceito, que
    volta ao campo com o aviso."""
    context = {"account": account.id, "email": account.email}
    outcome = may_connect(account.id, asked.device_id, timezone.now()) if account.email else None
    if outcome is None or isinstance(outcome, Denied):
        reason = "no_email" if outcome is None else outcome.name.lower()
        return render(request, "oauth/blocked.html", context | {"reason": reason})
    context["downloads_only"] = outcome.scope is Scope.BACKUP_RO
    context["refused"] = refused is not None
    context["label"] = (
        devices.current_label(account.id, asked.device_id) if refused is None else refused
    )
    return render(request, "oauth/consent.html", context)


def _invalid(request, status):
    return render(request, "oauth/invalid.html", status=status)


@sensitive_variables()
def _back(redirect_uri, **params):
    """A resposta ao Anchor. O que estiver vazio não vai."""
    query = urlencode({name: value for name, value in params.items() if value})
    return HttpResponseRedirect(f"{redirect_uri}?{query}")


def _one(values, name):
    """O valor de um parâmetro que veio exatamente uma vez."""
    found = values.getlist(name)
    return found[0] if len(found) == 1 else None

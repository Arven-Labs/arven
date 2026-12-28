"""`/devices`: os aparelhos conectados, e desconectar um ou todos (ADR 0011, itens 6 e 8)."""

import logging
import re
from zoneinfo import ZoneInfo

from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.accounts import session
from apps.accounts.pages import forget_url, page
from apps.oauth import devices

# No carregamento: sem a base de fusos o filtro do template mostraria as datas vazias, sem erro.
_ZONE = ZoneInfo("America/Sao_Paulo")
# `isdigit` aceitaria "²", que o `int` recusa. 18 dígitos cabem na coluna.
_ID = re.compile(r"[0-9]{1,18}")
# Sem `form-action`: o formulário de uma sessão vencida termina no emissor, outra origem.
_DIRECTIVES = "base-uri 'none'; "

logger = logging.getLogger(__name__)


@page("GET", "POST", referrer="same-origin", directives=_DIRECTIVES)
@sensitive_variables()
def device_list(request):
    forget_url(request)
    account = session.current_account(request)
    if account is None:
        return HttpResponseRedirect("/login")
    if request.method == "POST":
        chosen = request.POST.getlist("credential")
        if len(chosen) == 1 and _ID.fullmatch(chosen[0]):
            if devices.disconnect(account.id, int(chosen[0]), timezone.now()):
                logger.info("one device disconnected")
        return HttpResponseRedirect("/devices")
    context = {"devices": devices.active(account.id, timezone.now()), "zone": _ZONE}
    return render(request, "oauth/devices.html", context)


@page("GET", "POST", referrer="same-origin", directives=_DIRECTIVES)
@sensitive_variables()
def disconnect_all(request):
    forget_url(request)
    account = session.current_account(request)
    if account is None:
        return HttpResponseRedirect("/login")
    if request.method == "GET":
        return render(request, "oauth/disconnect_all.html")
    dropped = devices.disconnect_all(
        account.id,
        session.signed_in_at(request),
        authenticated_at=session.authenticated_at(request),
    )
    # `None`: a sessão caiu no meio do pedido. Ela não é tocada, e a lista pede o login.
    if dropped is not None:
        session.keep_this_one(request, dropped)
        logger.info("all devices disconnected")
    return HttpResponseRedirect("/devices")

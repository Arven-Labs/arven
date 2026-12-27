"""O que vale para toda página HTML do portal: método, Host, HTTPS e cabeçalhos."""

import functools
import logging

from django.core.exceptions import DisallowedHost
from django.http import HttpResponse, QueryDict

logger = logging.getLogger(__name__)

# Só formulários do próprio portal. O Chromium aplica `form-action` também aos redirecionamentos
# depois do envio: a página cujo formulário termina em outra origem troca esta diretiva.
OWN_FORMS = "form-action 'self'; "


def page(*methods, referrer="no-referrer", directives=OWN_FORMS):
    def decorate(view):
        @functools.wraps(view)
        def wrapped(request):
            if request.method not in methods:
                response = HttpResponse(status=405, headers={"Allow": ", ".join(methods)})
            elif not _is_served_here(request):
                response = HttpResponse(status=503)
            else:
                response = view(request)
            return secured(response, referrer, directives)

        return wrapped

    return decorate


def forget_url(request):
    """Para a URL com segredo não aparecer no relatório de erro. Ela chega pela query, pelo
    `Referer` do formulário e, em alguns servidores WSGI, inteira em outros campos."""
    request.GET = QueryDict()
    request.META["QUERY_STRING"] = ""
    # Esvaziar e não apagar: `META` é o `environ` do servidor, que o log de acesso do gunicorn
    # lê depois da resposta.
    for name in ("HTTP_REFERER", "RAW_URI", "REQUEST_URI"):
        if name in request.META:
            request.META[name] = ""


def secured(response, referrer="no-referrer", directives=OWN_FORMS):
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = referrer
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Frame-Options"] = "DENY"
    response["Content-Security-Policy"] = f"default-src 'none'; {directives}frame-ancestors 'none'"
    return response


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

"""O que vale para as páginas HTML do portal (método, Host e HTTPS) e os cabeçalhos do que o
Django responde. O que o `gunicorn` ou o proxy respondem sozinhos não passa por aqui."""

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
    for name, value in _headers(referrer, directives).items():
        response[name] = value
    return response


def security_headers(get_response):
    """Para o que não passa por `page`: o 404, o 500 e as outras respostas que o Django monta
    sozinho. Não troca o que a resposta já escolheu."""

    def middleware(request):
        response = get_response(request)
        if response.status_code >= 400:
            for name, value in _headers().items():
                response.setdefault(name, value)
        return response

    return middleware


def _headers(referrer="no-referrer", directives=OWN_FORMS):
    return {
        "Cache-Control": "no-store",
        "Referrer-Policy": referrer,
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": f"default-src 'none'; {directives}frame-ancestors 'none'",
    }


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

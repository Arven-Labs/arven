"""A fronteira HTTP do `token` e do `revoke` (ADR 0011, itens 5, 8, 9 e 10).

O Authlib não valida o formulário: tudo o que é forma do pedido é recusado aqui, antes dele.
Os parâmetros e o corpo nunca vão para log.
"""

import json
import logging
from urllib.parse import parse_qsl

from django.core.exceptions import DisallowedHost
from django.db import InterfaceError, InternalError, OperationalError
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from apps.oauth.renewal import TOKEN_FORMAT
from apps.oauth.server import server
from apps.throttle import limiter

MAX_BODY_BYTES = 8192
MAX_FIELDS = 20
RETRY_AFTER_SECONDS = 30
# Por janela do `limiter` (ADR 0011, item 10).
IP_LIMIT = 300
CREDENTIAL_LIMIT = 30

logger = logging.getLogger(__name__)


# Sem argumentos, esconde as variáveis locais desta função e de tudo o que ela chama,
# inclusive o Authlib, no relatório de erro do Django.
@csrf_exempt
@sensitive_post_parameters()
@sensitive_variables()
def token(request):
    return _serve(request, "token", "grant_type", server.create_token_response, limited=True)


@csrf_exempt
@sensitive_post_parameters()
@sensitive_variables()
def revoke(request):
    return _serve(request, "revoke", "token", _revocation_response)


def _revocation_response(request):
    return server.create_endpoint_response("revocation", request)


@sensitive_variables()
def token_buckets(ip, credential):
    """Os baldes do `token`. O endereço vem primeiro: com ele cheio, uma credencial inventada não
    ganha linha."""
    buckets = [("ip", ip, IP_LIMIT)]
    if TOKEN_FORMAT.fullmatch(credential):
        buckets.append(("credential", credential, CREDENTIAL_LIMIT))
    return buckets


def _serve(request, endpoint, required_field, respond, limited=False):
    """As conferências anteriores ao Authlib. Só chamar de dentro de uma view com os decoradores
    acima: o `sensitive_variables` dela cobre as variáveis daqui."""
    if request.method != "POST":
        return _error(405, "invalid_request", {"Allow": "POST"})
    # Host ou HTTPS errados são defeito de configuração do portal, não do pedido: o anchor só
    # fala `https`. Um `invalid_request` faria o app dizer ao assinante que a conta foi recusada.
    try:
        request.get_host()
    except DisallowedHost:
        # O Django lança o mesmo erro para um Host malformado, e uma varredura também cai aqui.
        logger.error("%s refused: invalid Host (check ARVEN_PORTAL_ALLOWED_HOSTS)", endpoint)
        return _unavailable()
    # Antes do Authlib, que aceitaria `http` em localhost.
    if not request.is_secure():
        logger.error("%s refused: no https (check ARVEN_PORTAL_BEHIND_TLS_PROXY)", endpoint)
        return _unavailable()
    # O cliente é público: um `Authorization` é ignorado pelo Authlib (RFC 6749 §5.2 pede 401).
    if "Authorization" in request.headers:
        return _error(401, "invalid_client", {"WWW-Authenticate": 'Basic realm="oauth"'})
    if not _is_well_formed(request, required_field):
        return _error(400, "invalid_request")
    try:
        if limited:
            ip = limiter.client_ip(request)
            if ip is None:
                logger.error(
                    "%s refused: no client address (check X-Forwarded-For at the proxy)", endpoint
                )
                return _unavailable()
            credential = request.POST.get("refresh_token", "")
            wait = limiter.retry_after(token_buckets(ip, credential))
            if wait is not None:
                return _error(429, "rate_limited", {"Retry-After": str(wait)})
        return respond(request)
    # Falha do banco não é recusa da credencial. O `transaction_timeout` chega como
    # `InternalError`. Só a classe e o SQLSTATE vão para o log: a mensagem pode citar valores.
    except (InterfaceError, InternalError, OperationalError) as error:
        sqlstate = getattr(error.__cause__, "sqlstate", None)
        name = type(error).__name__
        logger.error("database failure on %s: %s %s", endpoint, name, sqlstate)
        return _unavailable()


def _is_well_formed(request, required_field):
    if request.META.get("QUERY_STRING"):
        return False
    if request.content_type != "application/x-www-form-urlencoded":
        return False
    if request.content_params.get("charset", "utf-8").lower() != "utf-8":
        return False
    # O tamanho declarado vem primeiro: ler um corpo enorme daria um 400 em HTML do Django.
    declared = request.META.get("CONTENT_LENGTH") or "0"
    try:
        # `int` também lança `ValueError` para um número com milhares de dígitos.
        if int(declared) > MAX_BODY_BYTES:
            return False
        pairs = parse_qsl(
            request.body.decode("utf-8"),
            keep_blank_values=True,
            errors="strict",
            max_num_fields=MAX_FIELDS,
        )
    except ValueError:
        return False
    fields = dict(pairs)
    return len(fields) == len(pairs) and bool(fields.get(required_field))


def _unavailable():
    return _error(503, "temporarily_unavailable", {"Retry-After": str(RETRY_AFTER_SECONDS)})


def _error(status, error, headers=None):
    response = HttpResponse(
        json.dumps({"error": error}), status=status, content_type="application/json"
    )
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    for name, value in (headers or {}).items():
        response[name] = value
    return response

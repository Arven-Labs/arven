"""Os pedidos HTTP ao emissor: TLS verificado, sem redirecionamento nem proxy, prazo e teto.

O `http.client` não segue redirecionamento nem lê proxy do ambiente.
"""

import http.client
import json
import ssl
from time import monotonic
from urllib.parse import urlsplit

MAX_BODY_BYTES = 64 * 1024
# Prazo de cada operação no socket, e do corpo da resposta. Cabeçalhos gotejados só têm o
# primeiro, e a resolução de nome não tem prazo nenhum daqui.
OPERATION_SECONDS = 5
DEADLINE_SECONDS = 10


class FetchError(Exception):
    """O emissor não deu uma resposta utilizável. A mensagem é um motivo fixo, sem dado dele."""


def connect(host: str, port: int | None) -> http.client.HTTPConnection:
    """O único ponto que abre conexão: o teste troca por um emissor falso."""
    # A porta sempre explícita: sem ela o `http.client` lê uma dentro de um host IPv6.
    return http.client.HTTPSConnection(
        host, port or 443, timeout=OPERATION_SECONDS, context=ssl.create_default_context()
    )


def fetch_json(
    url: str,
    *,
    body: str | None = None,
    headers: dict | None = None,
    expect: type = dict,
    max_bytes: int = MAX_BODY_BYTES,
) -> dict | list:
    """GET, ou POST se houver `body`. Só devolve um objeto JSON (ou a lista, se `expect=list`) de
    uma resposta 200."""
    parts = urlsplit(url)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    headers = {"Accept": "application/json", "Connection": "close"} | (headers or {})
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    started = monotonic()
    connection = None
    try:
        connection = connect(parts.hostname, parts.port)
        connection.request("GET" if body is None else "POST", path, body=body, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise FetchError("fetch: status is not 200")
        content = bytearray()
        while chunk := response.read1(65536):
            content += chunk
            if len(content) > MAX_BODY_BYTES:
                raise FetchError("fetch: body too large")
            if monotonic() - started > DEADLINE_SECONDS:
                raise FetchError("fetch: answer too slow")
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise FetchError("fetch: connection failed") from error
    finally:
        if connection is not None:
            connection.close()

    try:
        document = json.loads(bytes(content))
    except (ValueError, RecursionError) as error:
        raise FetchError("fetch: not a JSON object") from error
    if not isinstance(document, expect):
        raise FetchError("fetch: not a JSON object")
    return document

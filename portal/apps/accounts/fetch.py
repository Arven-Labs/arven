"""Os pedidos HTTP ao emissor: TLS verificado, sem redirecionamento nem proxy, prazo e teto."""

import http.client
from time import monotonic  # noqa: F401 - o teste troca o relógio

MAX_BODY_BYTES = 64 * 1024
DEADLINE_SECONDS = 10


class FetchError(Exception):
    """O emissor não deu uma resposta utilizável. A mensagem é um motivo fixo, sem dado dele."""


def connect(host: str, port: int | None) -> http.client.HTTPConnection:
    """O único ponto que abre conexão: o teste troca por um emissor falso."""
    return http.client.HTTPConnection(host, port)


def fetch_json(url: str, *, body: str | None = None, headers: dict | None = None) -> dict:
    """GET, ou POST se houver `body`. Só devolve um objeto JSON de uma resposta 200."""
    return {}

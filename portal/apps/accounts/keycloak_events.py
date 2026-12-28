"""Lê no Keycloak os eventos que derrubam logins antigos (ADR 0011, item 8).

Específico do Keycloak, ao contrário do login: os formatos são os medidos no 26.8.3 (workspace,
`docs/pesquisa/arven/2026-12-28-eventos-keycloak.md`). A API é só lida.
"""

import base64
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import monotonic
from urllib.parse import quote_plus, urlencode

from django.views.decorators.debug import sensitive_variables

from apps.accounts import oidc
from apps.accounts.fetch import FetchError, fetch_json

PAGE_SIZE = 50
# Cada página repete o fim da anterior: o Keycloak não desempata os eventos do mesmo milissegundo.
OVERLAP = 5
MAX_PAGES = 200
MAX_PAGE_BYTES = 1024 * 1024
# Depois disto nenhuma página nova é pedida; a primeira lista tem a metade. Um pedido em curso e a
# aplicação ainda podem passar do prazo.
DEADLINE_SECONDS = 45
# Um evento à frente disto é relógio errado, e o corte dele recusaria logins que ainda vão nascer.
FUTURE_LIMIT = timedelta(seconds=60)
MINIMUM_RETENTION = timedelta(days=7)
PASSWORD_TYPES = ("UPDATE_CREDENTIAL", "UPDATE_PASSWORD")
TRIGGER_TYPES = (*PASSWORD_TYPES, "DELETE_ACCOUNT")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Unreadable(Exception):
    """A mensagem é um motivo fixo: vai para a saída do comando."""


class Malformed(Exception):
    """Um evento de gatilho sem os campos que o decidem."""


@sensitive_variables()
def user_trigger(event: dict) -> tuple[str, datetime] | None:
    """De quem e de quando, se o evento de usuário derruba logins; `None` se não derruba."""
    kind = event.get("type")
    if kind not in TRIGGER_TYPES:
        return None
    if kind in PASSWORD_TYPES and _credential_type(event) != "password":
        return None
    return _subject(event.get("userId")), _moment(event)


@sensitive_variables()
def admin_trigger(event: dict) -> tuple[str, datetime] | None:
    """O mesmo, para o evento de admin. O caminho é comparado inteiro."""
    if event.get("resourceType") != "USER":
        return None
    operation, path = event.get("operationType"), event.get("resourcePath")
    if not isinstance(path, str):
        raise Malformed
    parts = path.split("/")
    if len(parts) < 2 or parts[0] != "users" or not _drops_logins(operation, parts[2:], event):
        return None
    # Usuário de um provedor externo tem outro formato de id: o portal não sabe quem é, e avisa.
    if not UUID.fullmatch(parts[1]):
        raise Malformed
    return parts[1], _moment(event)


def _drops_logins(operation, tail: list[str], event: dict) -> bool:
    if operation == "ACTION" and tail == ["reset-password"]:
        return True
    if operation == "ACTION" and len(tail) == 2 and tail[0] == "credentials":
        return bool(UUID.fullmatch(tail[1])) and _credential_type(event) == "password"
    if tail and operation != "DELETE":
        return False
    if operation == "UPDATE":
        details = event.get("details")
        return isinstance(details, dict) and details.get("updated_enabled") == "false"
    return operation == "DELETE"


def _credential_type(event: dict) -> str:
    details = event.get("details")
    kind = details.get("credential_type") if isinstance(details, dict) else None
    if not isinstance(kind, str):
        raise Malformed
    return kind


def _subject(value) -> str:
    if not isinstance(value, str) or not oidc.SUBJECT.fullmatch(value):
        raise Malformed
    return value


def _moment(event: dict) -> datetime:
    """O segundo do evento: o `auth_time` com que ele é comparado não tem fração."""
    millis = event.get("time")
    if type(millis) is not int or millis <= 0:
        raise Malformed
    try:
        return datetime.fromtimestamp(millis // 1000, UTC)
    except OverflowError, ValueError, OSError:
        raise Malformed from None


@sensitive_variables()
def follow(
    admin_url: str,
    issuer: str,
    client_id: str,
    secret: str,
    apply: Callable[[str, datetime], None],
    clock: Callable[[], datetime],
) -> list[str]:
    """Chama `apply(sub, corte)` para cada evento de gatilho, do mais novo para o mais velho, à
    medida que as páginas chegam. Devolve o que deu errado, em motivos fixos."""
    try:
        token = _token(issuer, client_id, secret)
    except (Unreadable, FetchError, oidc.LoginRefused) as error:
        return [f"token: {error}"]
    # Depois do token: um token lento não pode gastar a vez da lista de admin.
    started = monotonic()
    headers = {"Authorization": f"Bearer {token}"}
    problems = []

    def get(resource, query, expect, seconds):
        if monotonic() - started > seconds:
            raise Unreadable("o prazo total acabou")
        url = f"{admin_url}/{resource}{query}"
        return fetch_json(url, headers=headers, expect=expect, max_bytes=MAX_PAGE_BYTES)

    try:
        if not _keeps_events(get("events/config", "", dict, DEADLINE_SECONDS / 2)):
            problems.append("events/config: a configuração de eventos do realm perde eventos")
    except (Unreadable, FetchError) as error:
        problems.append(f"events/config: {error}")

    malformed = future = 0
    # A de admin primeiro e com prazo próprio: qualquer pessoa com conta enche a outra trocando a
    # própria senha, e o que o admin fez não pode ficar sem ser lido.
    lists = [
        ("admin-events", [("resourceTypes", "USER")], admin_trigger, DEADLINE_SECONDS / 2),
        ("events", [("type", kind) for kind in TRIGGER_TYPES], user_trigger, DEADLINE_SECONDS),
    ]
    for resource, filters, trigger, seconds in lists:
        try:
            for number in range(MAX_PAGES):
                first = number * (PAGE_SIZE - OVERLAP)
                query = urlencode([*filters, ("first", first), ("max", PAGE_SIZE)])
                page = get(resource, f"?{query}", list, seconds)
                for event in page:
                    try:
                        if not isinstance(event, dict):
                            raise Malformed
                        found = trigger(event)
                    except Malformed:
                        malformed += 1
                        continue
                    if found is None:
                        continue
                    subject, moment = found
                    if moment > clock() + FUTURE_LIMIT:
                        future += 1
                        continue
                    apply(subject, moment)
                if len(page) < PAGE_SIZE:
                    break
            else:
                problems.append(f"{resource}: chegou ao limite de páginas, sobraram eventos")
        except (Unreadable, FetchError) as error:
            problems.append(f"{resource}: {error}")

    if malformed:
        problems.append(f"{malformed} eventos sem os campos que os decidem")
    if future:
        problems.append(f"{future} eventos com data no futuro, não aplicados")
    return problems


def _keeps_events(config: dict) -> bool:
    """Se os eventos de usuário são gravados e guardados tempo bastante. O prazo dos eventos de
    admin é o atributo `adminEventsExpiration` do realm, que esta resposta não traz: não é
    conferido aqui."""
    types = config.get("enabledEventTypes")
    # Ausente ou zero: o Keycloak não expurga.
    expiration = config.get("eventsExpiration", 0)
    return (
        config.get("eventsEnabled") is True
        and config.get("adminEventsEnabled") is True
        and isinstance(types, list)
        and all(kind in types for kind in TRIGGER_TYPES)
        and type(expiration) is int
        and (expiration == 0 or expiration >= MINIMUM_RETENTION.total_seconds())
    )


@sensitive_variables()
def _token(issuer: str, client_id: str, secret: str) -> str:
    """O token da conta de serviço que lê os eventos (`client_credentials`)."""
    provider = oidc.discover(issuer)
    basic = base64.b64encode(f"{quote_plus(client_id)}:{quote_plus(secret)}".encode()).decode()
    answer = fetch_json(
        provider.token_endpoint,
        body=urlencode({"grant_type": "client_credentials"}),
        headers={"Authorization": f"Basic {basic}"},
    )
    token = answer.get("access_token")
    # Vai para um cabeçalho: só o que um token usa.
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
        raise Unreadable("a resposta não trouxe um access_token")
    return token

"""O portal como cliente OIDC: authorization code com PKCE `S256` (ADR 0012, item 3; ADR 0015).

A assinatura é conferida pelo `joserfc`; as claims, aqui. Nada do emissor fica em cache: cada
login busca o discovery e as chaves de novo.
"""

import base64
import hashlib
import math
import re
import secrets
from dataclasses import dataclass
from urllib.parse import quote_plus, urlencode

from django.views.decorators.debug import sensitive_variables
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from apps.accounts.fetch import FetchError, fetch_json
from apps.accounts.issuer_url import invalid_url_reason

ALGORITHM = "RS256"
LEEWAY_SECONDS = 60
# Menor de propósito: esta folga é o quanto uma autenticação ANTERIOR ao login ainda vale, e o
# `auth_time` vem em segundos inteiros.
AUTH_TIME_LEEWAY_SECONDS = 5
SUBJECT = re.compile(r"[\x20-\x7e]{1,255}")
# O texto vai para a tela e para um cabeçalho de e-mail: um caractere invisível engana quem lê, e
# `,` `;` `<` `"` trocam o destinatário. Fica o endereço comum (`atext` da RFC 5322), um `@` e um
# domínio ASCII (ADR 0015).
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+")
MAX_EMAIL_LENGTH = 254


class LoginRefused(Exception):
    """A mensagem é um motivo fixo: vai para o log, então nunca leva dado do pedido."""


@dataclass(frozen=True)
class Provider:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


@dataclass(frozen=True)
class Person:
    """Quem o `id_token` diz que entrou."""

    subject: str
    email: str
    # Motivo fixo de `email` estar vazio, para o log.
    email_refused: str
    # Quando o emissor concluiu o login (`auth_time`), e não quando a volta chegou. Não é a hora em
    # que a senha foi digitada: um login parado numa tela do emissor ganha a hora em que termina.
    authenticated_at: float


def discover(issuer: str) -> Provider:
    """Do discovery só saem os endereços, e só se ele se disser o emissor configurado."""
    document = _fetch(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
    if document.get("issuer") != issuer:
        raise LoginRefused("discovery issuer is not the configured one")
    return Provider(
        _endpoint(document, "authorization_endpoint", allow_query=True),
        _endpoint(document, "token_endpoint"),
        _endpoint(document, "jwks_uri"),
    )


def new_pending(now: float) -> dict:
    """O que o portal guarda entre a ida e a volta."""
    return {
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32),
        "verifier": secrets.token_urlsafe(48),
        "started_at": now,
    }


@sensitive_variables()
def authorization_url(provider: Provider, client_id: str, redirect_uri: str, pending: dict) -> str:
    digest = hashlib.sha256(pending["verifier"].encode()).digest()
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email",
            "state": pending["state"],
            "nonce": pending["nonce"],
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            # Todo login pede a credencial. A volta confere o `auth_time` que o emissor declara.
            "prompt": "login",
            "max_age": "0",
        }
    )
    separator = "&" if "?" in provider.authorization_endpoint else "?"
    return f"{provider.authorization_endpoint}{separator}{query}"


@sensitive_variables()
def exchange(
    provider: Provider, client_id: str, secret: str, code: str, redirect_uri: str, verifier: str
) -> str:
    """Troca o `code` pelo `id_token`. O `access_token` do emissor não é usado."""
    # RFC 6749 §2.3.1: cada parte é codificada como formulário antes do Basic.
    basic = base64.b64encode(f"{quote_plus(client_id)}:{quote_plus(secret)}".encode()).decode()
    body = urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
    )
    answer = _fetch(provider.token_endpoint, body=body, headers={"Authorization": f"Basic {basic}"})
    id_token = answer.get("id_token")
    if not isinstance(id_token, str):
        raise LoginRefused("id_token missing")
    return id_token


@sensitive_variables()
def person_of(
    provider: Provider,
    id_token: str,
    *,
    issuer: str,
    client_id: str,
    nonce: str,
    started_at: float,
    now: float,
) -> Person:
    """O `sub` e o e-mail de um `id_token` que passou em todas as conferências."""
    keys = _fetch(provider.jwks_uri)
    try:
        claims = jwt.decode(id_token, KeySet.import_key_set(keys), algorithms=[ALGORITHM]).claims
    except (JoseError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise LoginRefused("id_token signature is not valid") from error

    def require(name, ok):
        if not ok:
            raise LoginRefused(f"claim {name} is not valid")

    require("iss", claims.get("iss") == issuer)
    # Só o nosso cliente: outra audiência junto é um token que serve a mais alguém.
    require("aud", claims.get("aud") in (client_id, [client_id]))
    require("azp", claims.get("azp", client_id) == client_id)
    require("exp", _is_time(claims.get("exp")) and claims["exp"] > now - LEEWAY_SECONDS)
    require("iat", _is_time(claims.get("iat")) and claims["iat"] <= now + LEEWAY_SECONDS)
    not_before = claims.get("nbf", 0)
    require("nbf", _is_time(not_before) and not_before <= now + LEEWAY_SECONDS)
    received = claims.get("nonce")
    require(
        "nonce",
        isinstance(received, str)
        and received.isascii()
        and secrets.compare_digest(received, nonce),
    )
    auth_time = claims.get("auth_time")
    require(
        "auth_time",
        _is_time(auth_time)
        and started_at - AUTH_TIME_LEEWAY_SECONDS <= auth_time <= now + LEEWAY_SECONDS,
    )
    subject = claims.get("sub")
    require("sub", isinstance(subject, str) and SUBJECT.fullmatch(subject))
    email, email_refused = _email(claims)
    return Person(subject, email, email_refused, claims["iat"])


def _email(claims: dict) -> tuple[str, str]:
    """O e-mail que se pode guardar, ou vazio e o motivo. Não recusa o login."""
    email = claims.get("email")
    if email is None:
        return "", "missing"
    # `is True`: o texto "true" ou o número 1 não são a confirmação do emissor.
    if claims.get("email_verified") is not True:
        return "", "not verified"
    if not (isinstance(email, str) and len(email) <= MAX_EMAIL_LENGTH and EMAIL.fullmatch(email)):
        return "", "not usable"
    return email, ""


def _is_time(value) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value))


def _endpoint(document: dict, name: str, allow_query: bool = False) -> str:
    url = document.get(name)
    if not isinstance(url, str) or invalid_url_reason(url, allow_query):
        raise LoginRefused("discovery endpoint is not usable")
    return url


@sensitive_variables()
def _fetch(url: str, **options) -> dict:
    try:
        return fetch_json(url, **options)
    except FetchError as error:
        raise LoginRefused(str(error)) from error

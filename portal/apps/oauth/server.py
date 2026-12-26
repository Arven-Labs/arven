"""O servidor OAuth do portal. É o único módulo que importa o Authlib.

A credencial é fixa (ADR 0011, itens 6 e 7): nada é gravado nem revogado na renovação além do
último uso, e a resposta não traz `refresh_token`. Ela nasce na troca do code (`exchange`).
"""

import re

from authlib.integrations.django_oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import (
    AuthorizationCodeMixin,
    ClientMixin,
    OAuth2Error,
    TokenMixin,
    grants,
)
from authlib.oauth2.rfc7009 import RevocationEndpoint
from authlib.oauth2.rfc7636 import CodeChallenge
from django.utils import timezone

from apps.entitlements.issuer import LIFETIME_SECONDS
from apps.entitlements.keys import get_issuer
from apps.entitlements.models import BackupSubscription
from apps.oauth.exchange import Denied, find_code, redeem
from apps.oauth.renewal import TOKEN_FORMAT, Refusal, Renewed, hash_token, renew, revoke

# O único cliente: público, sem segredo (ADR 0011, item 1).
CLIENT_ID = "anchor-desktop"
# RFC 7636 §4.1. Conferido com `fullmatch`: o padrão do Authlib aceita uma quebra de linha no fim.
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_DEVICE_ID = re.compile(r"[0-9a-f]{32}")
_EXCHANGE_ERRORS = {
    Denied.INVALID: "invalid_grant",
    Denied.DEVICE_LIMIT: "device_limit",
    Denied.NO_ENTITLEMENT: "no_entitlement",
    Denied.CLOSED: "account_closed",
}


class _PublicClient(ClientMixin):
    def get_client_id(self):
        return CLIENT_ID

    def check_endpoint_auth_method(self, method, endpoint):
        return method == "none"

    def check_grant_type(self, grant_type):
        return grant_type in ("authorization_code", "refresh_token")


_CLIENT = _PublicClient()


class _Credential(TokenMixin):
    def __init__(self, renewed):
        self.renewed = renewed

    def check_client(self, client):
        return client is _CLIENT

    def get_scope(self):
        # O Authlib recusa (`invalid_scope`) um pedido de escopo que não caiba neste.
        return self.renewed.entitlement.scope.value


class _RefreshTokenGrant(grants.RefreshTokenGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def authenticate_refresh_token(self, refresh_token):
        outcome = renew(refresh_token, timezone.now())
        if outcome is Refusal.CLOSED:
            raise OAuth2Error(error="account_closed")
        return _Credential(outcome) if isinstance(outcome, Renewed) else None

    def authenticate_user(self, credential):
        return credential.renewed

    def revoke_old_credential(self, credential):
        """A credencial não gira."""


class _Code(AuthorizationCodeMixin):
    def __init__(self, row):
        self.code_hash = row.code_hash
        self.code_challenge = row.code_challenge
        self.redirect_uri = row.redirect_uri

    def get_redirect_uri(self):
        return self.redirect_uri

    def get_scope(self):
        """O escopo vem da política da conta, nunca do code nem do pedido."""


class _CodeGrant(grants.AuthorizationCodeGrant):
    """A ordem é do Authlib: `query_authorization_code`, `redirect_uri`, PKCE e só então
    `authenticate_user`, que é onde o code é consumido."""

    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def query_authorization_code(self, code, client):
        # A forma vem antes da consulta: a resposta não pode mudar se o code existe.
        fields = self.request.form
        if not (
            fields.get("redirect_uri")
            and _DEVICE_ID.fullmatch(fields.get("device_id", ""))
            and _VERIFIER.fullmatch(fields.get("code_verifier", ""))
        ):
            raise OAuth2Error(error="invalid_request")
        if not TOKEN_FORMAT.fullmatch(code):
            return None
        row = find_code(hash_token(code), timezone.now())
        if row and not BackupSubscription.objects.filter(account_id=row.account_id):
            raise OAuth2Error(error="no_entitlement")
        return _Code(row) if row else None

    def authenticate_user(self, authorization_code):
        outcome = redeem(authorization_code.code_hash, self.request.form["device_id"])
        if isinstance(outcome, Denied):
            raise OAuth2Error(error=_EXCHANGE_ERRORS[outcome])
        return outcome

    def delete_authorization_code(self, authorization_code):
        """Já consumido por `redeem`: apagá-lo perderia a detecção de reuso."""


class _S256Only(CodeChallenge):
    """O Authlib trata método ausente como `plain`."""

    CODE_CHALLENGE_METHODS = {"S256": CodeChallenge.CODE_CHALLENGE_METHODS["S256"]}

    def get_authorization_code_challenge_method(self, authorization_code):
        return "S256"


class _RevocationEndpoint(RevocationEndpoint):
    """RFC 7009. Há uma instância só para todos os pedidos: nada do pedido vai para `self`."""

    CLIENT_AUTH_METHODS = ["none"]

    def authenticate_token(self, request, client):
        """Sem consulta ao banco: quem decide é o `UPDATE` de `revoke`. A dica de tipo é ignorada
        (RFC 7009 §2.2); o padrão do Authlib recusaria uma desconhecida e deixaria a credencial
        viva."""
        token = request.form["token"]  # a view já exigiu o campo
        # Um JWT (três partes) é o token de acesso: não há como cortá-lo, e um 200 diria que sim.
        if token.count(".") == 2:
            raise OAuth2Error(error="unsupported_token_type")
        return token

    def revoke_token(self, token, request):
        revoke(token, timezone.now())


class _Server(AuthorizationServer):
    def __init__(self):
        super().__init__(client_model=None, token_model=None)

    def load_config(self, config):
        """Sem o gerador padrão do Authlib: só existem os registrados abaixo."""

    def handle_error_response(self, request, error):
        """Só o código (ADR 0011, item 9): a descrição do Authlib diz qual conferência falhou.

        Serve ao `token` e ao `revoke`. Um erro com `redirect_uri` (o do `authorize`) traz corpo
        vazio e `Location`, e tem de passar direto quando essa rota existir.
        """
        status, body, headers = error()
        return self.handle_response(status, {"error": body["error"]}, headers)

    def query_client(self, client_id):
        return _CLIENT if client_id == CLIENT_ID else None

    def save_token(self, token, request):
        """O token de acesso não é guardado: quem o confere é o gateway, pela assinatura."""


def _generate_token(user, **_):
    """`user` é o `Renewed`: escopo e cota vêm da política, nunca do que o cliente pediu."""
    entitlement = user.entitlement
    access_token = get_issuer().issue(
        user.account_id,
        entitlement.scope,
        entitlement.quota_bytes,
        int(timezone.now().timestamp()),
    )
    return {"token_type": "Bearer", "access_token": access_token, "expires_in": LIFETIME_SECONDS}


def _generate_exchange_token(user, **_):
    """`user` é o `Issued`: a troca entrega também a credencial e o `account_id` (item 5)."""
    return _generate_token(user) | {
        "refresh_token": user.credential,
        "account_id": str(user.account_id),
    }


server = _Server()
server.register_grant(_RefreshTokenGrant)
server.register_grant(_CodeGrant, [_S256Only(required=True)])
server.register_token_generator("refresh_token", _generate_token)
server.register_token_generator("authorization_code", _generate_exchange_token)
server.register_endpoint(_RevocationEndpoint)

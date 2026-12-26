"""O servidor OAuth do portal. É o único módulo que importa o Authlib.

A credencial é fixa (ADR 0011, itens 6 e 7): nada é gravado nem revogado na renovação além do
último uso, e a resposta não traz `refresh_token`.
"""

from authlib.integrations.django_oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import ClientMixin, OAuth2Error, TokenMixin, grants
from authlib.oauth2.rfc7009 import RevocationEndpoint
from django.utils import timezone

from apps.entitlements.issuer import LIFETIME_SECONDS
from apps.entitlements.keys import get_issuer
from apps.oauth.renewal import Refusal, Renewed, renew, revoke

# O único cliente: público, sem segredo (ADR 0011, item 1).
CLIENT_ID = "anchor-desktop"


class _PublicClient(ClientMixin):
    def get_client_id(self):
        return CLIENT_ID

    def check_endpoint_auth_method(self, method, endpoint):
        return method == "none"

    def check_grant_type(self, grant_type):
        return grant_type == "refresh_token"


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


class _Presented(TokenMixin):
    """A credencial apresentada ao `revoke`, sem consulta ao banco."""

    def __init__(self, value):
        self.value = value

    def check_client(self, client):
        return client is _CLIENT


class _RevocationEndpoint(RevocationEndpoint):
    """RFC 7009. Há uma instância só para todos os pedidos: nada do pedido vai para `self`."""

    CLIENT_AUTH_METHODS = ["none"]

    def check_params(self, request, client):
        """A dica de tipo é ignorada (RFC 7009 §2.2): o padrão do Authlib recusaria uma dica
        desconhecida e deixaria a credencial viva."""
        token = request.form.get("token")
        if not token:
            raise OAuth2Error(error="invalid_request")
        # Um JWT (três partes) é o token de acesso: não há como cortá-lo, e um 200 diria que sim.
        if token.count(".") == 2:
            raise OAuth2Error(error="unsupported_token_type")

    def query_token(self, token_string, token_type_hint):
        return _Presented(token_string)

    def revoke_token(self, token, request):
        revoke(token.value, timezone.now())


class _Server(AuthorizationServer):
    def __init__(self):
        super().__init__(client_model=None, token_model=None)

    def load_config(self, config):
        """Sem o gerador padrão do Authlib: só existe o registrado para a renovação."""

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


server = _Server()
server.register_grant(_RefreshTokenGrant)
server.register_token_generator("refresh_token", _generate_token)
server.register_endpoint(_RevocationEndpoint)

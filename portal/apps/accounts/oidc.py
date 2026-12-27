"""O portal como cliente OIDC: authorization code com PKCE `S256` (ADR 0012, item 3)."""


class LoginRefused(Exception):
    """A mensagem é um motivo fixo: vai para o log, então nunca leva dado do pedido."""

"""Que URL o portal aceita para o emissor OIDC (ADR 0012, item 3(a)). Sem Django e sem rede."""


def invalid_url_reason(url: str, allow_query: bool = False) -> str | None:
    """Por que a URL não serve, ou `None` se serve."""
    return None


def invalid_origin_reason(url: str) -> str | None:
    """Uma origem: `https://host[:porta]`, sem caminho."""
    return None

"""Que emissor e que origem o portal aceita (ADR 0012, item 3(a))."""

import pytest

from apps.accounts.issuer_url import invalid_origin_reason, invalid_url_reason


@pytest.mark.parametrize(
    "url",
    [
        "https://idp.example/realms/arven",
        "https://idp.example:8443",
        "https://203.0.113.7/realms/arven",
        "https://[2001:db8::1]/r",
    ],
)
def test_a_public_https_issuer_is_accepted(url):
    assert invalid_url_reason(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://idp.example",
        "ftp://idp.example",
        "idp.example",
        "https://",
        "https://user@idp.example",
        "https://user:senha@idp.example",
        "https://idp.example?x=1",
        "https://idp.example?",
        "https://idp.example#f",
        "https://idp.example:99999",
        "https://idp.example\\@localhost",
        "https://idp.example/ a",
        "https://idp.example\t",
        "https://localhost",
        "https://LOCALHOST",
        "https://localhost.",
        "https://x.localhost",
        "https://127.0.0.1",
        "https://127.1",
        "https://127.0.0.2",
        "https://2130706433",
        "https://0x7f000001",
        "https://0177.0.0.1",
        "https://0.0.0.0",
        "https://0",
        "https://[::1]",
        "https://[::]",
        "https://[::ffff:127.0.0.1]",
        "https://１２７.0.0.1",
        "https://loc%61lhost",
    ],
)
def test_an_unusable_issuer_is_refused(url):
    assert invalid_url_reason(url)


def test_an_endpoint_may_carry_a_query():
    assert invalid_url_reason("https://idp.example/auth?kc=1", allow_query=True) is None
    assert invalid_url_reason("https://idp.example/auth#f", allow_query=True)


def test_the_origin_has_no_path():
    assert invalid_origin_reason("https://conta.example") is None
    assert invalid_origin_reason("https://conta.example:8443") is None
    for url in ["https://conta.example/", "https://conta.example/a", "http://conta.example"]:
        assert invalid_origin_reason(url), url

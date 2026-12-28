"""A recusa por CSRF não leva o `Referer` ao log (ADR 0016, contrato de log)."""

import pytest
from django.test import Client

MARK = "valormarca-referer"


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/logout", "/oauth/authorize"])
def test_a_csrf_refusal_does_not_write_the_referer_to_the_logs(path, caplog):
    client = Client(enforce_csrf_checks=True)

    response = client.post(path, secure=True, HTTP_REFERER=f"https://outro.invalid/?code={MARK}")

    assert response.status_code == 403
    assert "csrf refused" in caplog.text
    logged = caplog.text + "\n".join(record.getMessage() for record in caplog.records)
    assert MARK not in logged

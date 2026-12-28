"""Os avisos do `gunicorn` não citam IP nem a linha do pedido (`gunicorn.conf.py`).

Cada erro passa pelo `handle_error` real, para uma mudança de redação numa atualização aparecer.
"""

import io
import logging
import runpy
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from gunicorn.config import Config
from gunicorn.glogging import Logger
from gunicorn.http.errors import InvalidRequestLine, LimitRequestLine
from gunicorn.workers.base import Worker

QuietLogger = runpy.run_path(str(Path(__file__).parents[1] / "gunicorn.conf.py"))["QuietLogger"]
MARK = "valormarca-servidor"
IP = "203.0.113.7"


def written_by(logger_class, action, loglevel="info"):
    config = Config()
    config.set("loglevel", loglevel)
    log = logger_class(config)
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    log.error_log.addHandler(handler)
    try:
        action(MagicMock(log=log, cfg=config))
    finally:
        log.error_log.removeHandler(handler)
    return output.getvalue()


def refused(error):
    def action(worker):
        Worker.handle_error(worker, None, MagicMock(), (IP, 5555), error)

    return action


def failed(worker):
    request = MagicMock(method="GET", uri=f"/?code={MARK}", headers=[], version=(1, 1))
    request.path, request.query, request.scheme = "/", f"code={MARK}", "http"
    try:
        raise RuntimeError("falha inesperada")
    except RuntimeError as error:
        Worker.handle_error(worker, request, MagicMock(), (IP, 5555), error)


CASES = {
    "linha inválida": (refused(InvalidRequestLine(f"GET /?code={MARK}")), [IP, MARK]),
    "linha longa": (refused(LimitRequestLine(9999, 4094)), [IP]),
    "erro da aplicação": (failed, [MARK]),
}


@pytest.mark.parametrize(("action", "leaks"), CASES.values(), ids=CASES)
def test_the_server_warnings_carry_no_address_and_no_request_line(action, leaks):
    # Premissa: com o `Logger` do `gunicorn`, o dado sai.
    plain = written_by(Logger, action)
    assert [value for value in leaks if value not in plain] == []

    quiet = written_by(QuietLogger, action)
    assert quiet, "o aviso sumiu"
    assert [value for value in leaks if value in quiet] == []


def test_the_debug_level_writes_nothing_from_the_request():
    # Em `debug` o `gunicorn` cita os bytes recebidos.
    def action(worker):
        worker.log.debug("Ignored premature client disconnection. %s", MARK)

    assert MARK in written_by(Logger, action, "debug")
    assert MARK not in written_by(QuietLogger, action, "debug")

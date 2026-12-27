"""O pedido ao emissor: sem redirecionamento, com prazo e teto."""

import http.client
import ssl
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest
from idp import Connection, Response

from apps.accounts import fetch

URL = "https://idp.invalid/doc"


def serve(monkeypatch, response):
    """Devolve a lista de pedidos feitos ao emissor falso."""
    requests = []

    class Server:
        def __init__(self):
            self.requests = requests

        def respond(self, *request):
            if isinstance(response, Exception):
                raise response
            return response

    server = Server()
    monkeypatch.setattr(fetch, "connect", lambda host, port: Connection(server, host))
    return requests


def refused(reason):
    with pytest.raises(fetch.FetchError, match=reason):
        fetch.fetch_json(URL)


def test_the_connection_verifies_the_certificate():
    connection = fetch.connect("idp.invalid", None)

    assert isinstance(connection, http.client.HTTPSConnection)
    assert connection._context.verify_mode == ssl.CERT_REQUIRED
    assert connection._context.check_hostname
    assert connection.timeout


@pytest.mark.parametrize(
    ("url", "host", "port"),
    [
        ("https://[2001:db8::1]/r", "2001:db8::1", 443),
        ("https://[2001:db8::1]:8443/r", "2001:db8::1", 8443),
        ("https://idp.invalid/r", "idp.invalid", 443),
    ],
)
def test_the_connection_goes_to_the_host_of_the_url(url, host, port):
    parts = urlsplit(url)

    connection = fetch.connect(parts.hostname, parts.port)

    assert (connection.host, connection.port) == (host, port)


def test_a_real_chunked_answer_is_read(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            for part in [b'{"a":', b" 1}"]:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\n\r\n")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    # Sem TLS só aqui: o que se prova é a leitura da resposta pelo `http.client` de verdade.
    monkeypatch.setattr(
        fetch,
        "connect",
        lambda host, port: http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5),
    )
    try:
        assert fetch.fetch_json(URL) == {"a": 1}
    finally:
        thread.join(timeout=5)
        server.server_close()


def test_a_json_object_is_returned(monkeypatch):
    requests = serve(monkeypatch, Response(200, b'{"a": 1}', chunk=3))

    assert fetch.fetch_json(URL) == {"a": 1}
    [(method, url, body, headers)] = requests
    assert (method, url, body) == ("GET", URL, None)


def test_a_body_makes_a_form_post(monkeypatch):
    requests = serve(monkeypatch, Response(200, b"{}"))

    fetch.fetch_json(URL, body="a=1", headers={"Authorization": "Basic x"})

    [(method, _, body, headers)] = requests
    assert (method, body) == ("POST", "a=1")
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert headers["Authorization"] == "Basic x"


@pytest.mark.parametrize("status", [201, 301, 302, 303, 307, 308, 400, 500])
def test_any_status_but_200_is_refused_without_following(monkeypatch, status):
    moved = Response(status, b'{"a": 1}', headers={"Location": "https://elsewhere.invalid/"})
    requests = serve(monkeypatch, moved)

    refused("status")
    assert len(requests) == 1


@pytest.mark.parametrize("body", [b"[1]", b'"x"', b"null", b"not json", b"\xff", b"[" * 60000])
def test_a_body_that_is_not_a_json_object_is_refused(monkeypatch, body):
    serve(monkeypatch, Response(200, body))

    refused("JSON")


def test_a_body_over_the_limit_is_refused(monkeypatch):
    big = b'{"a": "' + b"x" * fetch.MAX_BODY_BYTES + b'"}'
    serve(monkeypatch, Response(200, big))

    refused("too large")


def test_a_body_that_trickles_is_cut_at_the_deadline(monkeypatch):
    now = [100.0]
    reads = []

    def one_second():
        reads.append(1)
        now[0] += 1

    monkeypatch.setattr(fetch, "monotonic", lambda: now[0])
    serve(monkeypatch, Response(200, b"x" * 1000, chunk=1, on_read=one_second))

    refused("too slow")
    assert len(reads) <= fetch.DEADLINE_SECONDS + 1


@pytest.mark.parametrize(
    "error", [ConnectionRefusedError(), TimeoutError(), http.client.BadStatusLine("x")]
)
def test_a_failed_connection_is_refused(monkeypatch, error):
    serve(monkeypatch, error)

    refused("connection")

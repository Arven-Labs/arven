"""Um emissor OIDC falso no lugar da conexão HTTP do portal. As chaves nascem no teste."""

import base64
import hashlib
import json
import secrets
import time
from functools import cache
from urllib.parse import parse_qs, parse_qsl, quote_plus, urlsplit

from joserfc import jwt
from joserfc.jwk import OctKey, RSAKey

ISSUER = "https://idp.invalid/realms/arven"
CLIENT_ID = "portal"
CLIENT_SECRET = "segredo-do-cliente-de-teste"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
AUTHORIZE = f"{ISSUER}/auth"
TOKEN = f"{ISSUER}/token"
JWKS = f"{ISSUER}/certs"


@cache
def rsa_key(kid="k1"):
    return RSAKey.generate_key(2048, {"kid": kid, "use": "sig", "alg": "RS256"}, private=True)


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Response:
    def __init__(self, status=200, body=b"", headers=None, chunk=65536, on_read=None):
        self.status = status
        self.headers = headers or {}
        self._body = body
        self._chunk = chunk
        self._on_read = on_read

    def read1(self, size=65536):
        if self._on_read:
            self._on_read()
        size = min(size, self._chunk)
        data, self._body = self._body[:size], self._body[size:]
        return data

    read = read1

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class Connection:
    def __init__(self, idp, host):
        self.idp = idp
        self.host = host
        self.sock = None

    def request(self, method, path, body=None, headers=None):
        url = f"https://{self.host}{path}"
        self.sent = (method, url, body, dict(headers or {}))
        self.idp.requests.append(self.sent)

    def getresponse(self):
        return self.idp.respond(*self.sent)

    def close(self):
        pass


class FakeIdP:
    """Os campos `*_changes` e `*_response` são o que cada teste estraga."""

    def __init__(self):
        self.requests = []
        self.subject = "pessoa-1"
        self.claim_changes = {}
        self.discovery_changes = {}
        self.discovery_response = None
        self.token_response = None
        self.jwks = None
        self.signer = None
        self.codes = {}

    def connect(self, host, port):
        return Connection(self, host if port is None else f"{host}:{port}")

    def authorize(self, location):
        """O que o emissor faria no navegador: guarda o pedido e devolve `code` e `state`."""
        query = dict(parse_qsl(urlsplit(location).query))
        code = secrets.token_urlsafe(24)
        self.codes[code] = query
        return code, query["state"]

    def respond(self, method, url, body, headers):
        if url == DISCOVERY and method == "GET":
            return self.discovery_response or _json(self.discovery())
        if url == JWKS and method == "GET":
            return _json(self.jwks or {"keys": [rsa_key().as_dict(private=False)]})
        if url == TOKEN and method == "POST":
            return self.token_response or self.token(body, headers)
        return Response(404)

    def discovery(self):
        document = {
            "issuer": ISSUER,
            "authorization_endpoint": AUTHORIZE,
            "token_endpoint": TOKEN,
            "jwks_uri": JWKS,
        } | self.discovery_changes
        return {name: value for name, value in document.items() if value is not None}

    def token(self, body, headers):
        fields = {name: values[0] for name, values in parse_qs(body).items()}
        pair = f"{quote_plus(CLIENT_ID)}:{quote_plus(CLIENT_SECRET)}"
        basic = base64.b64encode(pair.encode()).decode()
        asked = self.codes.pop(fields.get("code", ""), None)
        challenge = _b64(hashlib.sha256(fields.get("code_verifier", "").encode()).digest())
        if (
            headers.get("Authorization") != f"Basic {basic}"
            or fields.get("grant_type") != "authorization_code"
            or asked is None
            or asked["code_challenge"] != challenge
            or asked["redirect_uri"] != fields.get("redirect_uri")
        ):
            return Response(400, b'{"error": "invalid_grant"}')
        self.id_token = self.sign(self.claims(asked["nonce"]))
        return _json({"access_token": "x", "token_type": "Bearer", "id_token": self.id_token})

    def claims(self, nonce):
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "sub": self.subject,
            "aud": CLIENT_ID,
            "exp": now + 300,
            "iat": now,
            "auth_time": now,
            "nonce": nonce,
            "email": "pessoa@example.com",
            "email_verified": True,
        } | self.claim_changes
        return {name: value for name, value in claims.items() if value is not None}

    def sign(self, claims):
        if self.signer:
            return self.signer(claims)
        return jwt.encode({"alg": "RS256", "kid": "k1"}, claims, rsa_key(), algorithms=["RS256"])


def _json(document):
    return Response(200, json.dumps(document).encode())


def unsigned(claims):
    head = _b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    return f"{head}.{_b64(json.dumps(claims).encode())}."


HMAC_KEY = OctKey.generate_key(256, {"kid": "h1"})


def hmac_signed(claims):
    return jwt.encode({"alg": "HS256", "kid": "h1"}, claims, HMAC_KEY, algorithms=["HS256"])

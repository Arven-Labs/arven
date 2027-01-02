"""Ensaio dos realms e do login (ADR 0016, fatia 2c-2a), rodado pelo `testar.sh`.

Roda num contêiner nas redes `web` e `auth`, como um navegador (pelo proxy), um administrador
(pela API do Keycloak) e o leitor da caixa de e-mail (Mailpit). Cada falha vira uma linha
`FALHOU ...`. O log do CI é público: nunca imprime senha, segredo, token nem link de e-mail.

Uso: ensaio.py <admin | deriva | restaurar | metade | politica | senha | entrar | conectar | ip |
     master | quebrar | consertado>
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import time
import traceback
from http.client import HTTPConnection, HTTPSConnection
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

AUTH = "https://auth.arvenhub.com"
ISSUER = f"{AUTH}/realms/arven"
PORTAL = "https://conta.arvenhub.com"
KEYCLOAK = "http://keycloak:8080"
CONSOLE = "http://localhost:8081"
MAILPIT = "http://mailpit:8025"
REALM_SCRIPT = "/realm/realm.py"
STATE = "/tmp/estado.json"
LOOPBACK = "http://127.0.0.1:53682/callback"


def falhou(text):
    print("FALHOU " + text, flush=True)


def check(condition, text):
    if not condition:
        falhou(text)
    return condition


def load():
    try:
        with open(STATE) as file:
            return json.load(file)
    except FileNotFoundError:
        return {}


def save(**values):
    state = load() | values
    with open(STATE, "w") as file:
        json.dump(state, file)


# --- navegador ------------------------------------------------------------------------------------


class _Proxy(HTTPSConnection):
    def connect(self):
        context = ssl.create_default_context(cafile="/teste/ca.pem")
        raw = socket.create_connection(("proxy", 443), 10)
        self.sock = context.wrap_socket(raw, server_hostname=self.host)


class Browser:
    """Os cookies são por host; os redirecionamentos só são seguidos dentro dos hosts do ensaio."""

    def __init__(self):
        self.jar = {}

    def request(self, method, url, body=None, headers=None):
        parts = urlsplit(url)
        host = parts.netloc
        if parts.scheme == "https":
            connection = _Proxy(parts.hostname, timeout=60)
        elif host == "localhost:8081":
            # O endereço do console, que o dono alcança por túnel SSH.
            connection = HTTPConnection("keycloak", 8080, timeout=60)
        else:
            connection = HTTPConnection(parts.hostname, parts.port, timeout=60)
        headers = dict(headers or {})
        headers.setdefault("Host", host)
        cookies = self.jar.setdefault(host, {})
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8", "replace")
        for value in response.headers.get_all("Set-Cookie") or []:
            name, _, rest = value.partition("=")
            cookie = rest.split(";")[0].strip('"')
            if cookie and "max-age=0" not in value.lower():
                cookies[name] = rest.split(";")[0]
            else:
                cookies.pop(name, None)
        connection.close()
        return response.status, response.headers, text

    def open_one(self, url):
        """Um pedido só, sem seguir o redirecionamento."""
        status, headers, page = self.request("GET", url)
        return status, page, headers.get("Location", "")

    def open(self, url, method="GET", fields=None):
        """Segue os redirecionamentos. Para no loopback do anchor. Devolve (status, página, url)."""
        for _ in range(15):
            body, headers = None, {}
            if fields is not None:
                body = urlencode(fields)
                origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
                headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": origin,
                           "Referer": url}
            status, response_headers, page = self.request(method, url, body, headers)
            if status == 429:
                time.sleep(2)
                continue
            if status not in (302, 303):
                return status, page, url
            url = urljoin(url, response_headers["Location"])
            method, fields = "GET", None
            if url.startswith(LOOPBACK) or url.startswith(f"{CONSOLE}/admin/master/console"):
                return status, "", url
        raise RuntimeError("redirecionamentos demais")

    def submit(self, page, url, values):
        action, fields = parse_form(page)
        # Sem `action`, como o consentimento do portal, o formulário volta para a mesma URL.
        if action is None:
            raise RuntimeError("página sem formulário: " + visible(page))
        return self.open(urljoin(url, action), "POST", fields | values)


def parse_form(page):
    for match in re.finditer(r"(?s)<form([^>]*)>(.*?)</form>", page):
        action = re.search(r'action="([^"]*)"', match[1])
        fields = {}
        for tag in re.findall(r"<(?:input|button)[^>]*>", match[2]):
            name = re.search(r'name="([^"]*)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            # Botões de "cancelar" ou "trocar" só vão quando o ensaio os escolhe.
            if name and not tag.startswith("<button"):
                fields[name[1]] = html.unescape(value[1]) if value else ""
        return (html.unescape(action[1]) if action else ""), fields
    return None, {}


def fields_of(page):
    return sorted(parse_form(page)[1])


def visible(page, limit=160):
    page = re.sub(r"(?s)<(script|style|svg)[^>]*>.*?</\1>", " ", page)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())[:limit]


def pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def auth_url(realm="arven", client="portal", redirect=f"{PORTAL}/login/callback", **extra):
    query = {"client_id": client, "redirect_uri": redirect, "response_type": "code",
             "scope": "openid email", "state": "s", "nonce": "n", "code_challenge": pkce()[1],
             "code_challenge_method": "S256"} | extra
    query = {k: v for k, v in query.items() if v is not None}
    base = AUTH if realm == "arven" else CONSOLE
    return f"{base}/realms/{realm}/protocol/openid-connect/auth?{urlencode(query)}"


def registration_page():
    """A página que o link "Registrar" abriria numa tela de login viva."""
    browser = Browser()
    _, page, _ = browser.open(auth_url())
    live = parse_qs(urlsplit(parse_form(page)[0]).query)
    # Como o link do Keycloak: sem o `execution` e o `session_code` do formulário de senha.
    query = urlencode({name: live[name][0] for name in ("client_id", "tab_id", "client_data")
                       if name in live})
    return browser.open(f"{ISSUER}/login-actions/registration?{query}")[1]


def got_code(url):
    return "code" in parse_qs(urlsplit(url).query)


def kc_login(email, password, browser=None):
    """Senha no formulário do emissor, como um navegador."""
    browser = browser or Browser()
    url = auth_url(prompt="login")
    _, page, url = browser.open(url)
    if "password" not in fields_of(page):
        return False, page
    values = {"password": password}
    if "username" in fields_of(page):
        values["username"] = email
    _, page, url = browser.submit(page, url, values)
    # Com `code`: um `error=` também volta ao portal e não é uma entrada.
    return url.startswith(f"{PORTAL}/") and got_code(url), page


# --- API de administração -------------------------------------------------------------------------


class Admin:
    def __init__(self):
        self.login()

    def login(self):
        status, _, text = Browser().request(
            "POST", f"{KEYCLOAK}/realms/master/protocol/openid-connect/token",
            urlencode({"grant_type": "client_credentials",
                       "client_id": os.environ["ARVEN_ADMIN_CLIENT_ID"],
                       "client_secret": os.environ["ARVEN_ADMIN_CLIENT_SECRET"]}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        if status != 200:
            raise RuntimeError(f"a conta de administração do ensaio não entrou ({status})")
        self.token = json.loads(text)["access_token"]

    def call(self, method, path, data=None, expect=(200, 201, 204), retry=True):
        headers = {"Authorization": "Bearer " + self.token}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data)
        url = f"{KEYCLOAK}/admin/realms{path}"
        status, response_headers, text = Browser().request(method, url, body, headers)
        if status == 401 and retry:
            self.login()
            return self.call(method, path, data, expect, retry=False)
        if expect and status not in expect:
            reason = response_headers.get("WWW-Authenticate", "")
            raise RuntimeError(f"{method} {path}: {status} {text[:200]} {reason[:200]}")
        parsed = json.loads(text) if text[:1] in ("[", "{") else text
        return status, response_headers, parsed

    def get(self, path):
        return self.call("GET", path)[2]

    def put(self, path, data):
        return self.call("PUT", path, data, expect=(200, 202, 204))

    def realm(self, name, **changes):
        self.put(f"/{name}", changes)

    def client(self, realm, client_id):
        return self.get(f"/{realm}/clients?clientId={client_id}")[0]

    def change_client(self, realm, client_id, attributes=None, **changes):
        client = self.client(realm, client_id)
        client.update(changes)
        if attributes:
            client["attributes"] = client.get("attributes", {}) | attributes
        self.put(f"/{realm}/clients/{client['id']}", client)

    def required_action(self, realm, alias, enabled):
        path = f"/{realm}/authentication/required-actions/{alias}"
        self.put(path, self.get(path) | {"enabled": enabled})

    def executions(self, realm, flow="browser"):
        return self.get(f"/{realm}/authentication/flows/{flow}/executions")

    def requirement(self, realm, predicate, value):
        execution = next(e for e in self.executions(realm) if predicate(e))
        self.put(f"/{realm}/authentication/flows/browser/executions",
                 execution | {"requirement": value})

    def new_user(self, realm, email, **extra):
        data = {"username": email, "email": email, "enabled": True, "firstName": "Pessoa",
                "lastName": "Teste"} | extra
        _, headers, _ = self.call("POST", f"/{realm}/users", data)
        return headers["Location"].rsplit("/", 1)[1]

    def user_id(self, realm, username):
        found = self.get(f"/{realm}/users?{urlencode({'username': username, 'exact': 'true'})}")
        return found[0]["id"] if found else None

    def set_password(self, realm, user, password, expect=(204,)):
        return self.call("PUT", f"/{realm}/users/{user}/reset-password",
                         {"type": "password", "value": password, "temporary": False},
                         expect=expect)


def new_password():
    return "Bx7-" + secrets.token_hex(12)


def run_realm(command):
    done = subprocess.run([sys.executable, "-I", REALM_SCRIPT, command], capture_output=True,
                          text=True, timeout=240)
    return done.returncode, done.stdout + done.stderr


# --- admin permanente do ensaio -------------------------------------------------------------------


def cmd_admin():
    """A partir da conta temporária do ambiente, cria a permanente que o ensaio usa."""
    admin = Admin()
    secret = os.environ["ENSAIO_SECRET"]
    admin.call("POST", "/master/clients", {
        "clientId": "ensaio-admin", "publicClient": False, "secret": secret,
        "serviceAccountsEnabled": True, "standardFlowEnabled": False,
        "directAccessGrantsEnabled": False})
    client = admin.client("master", "ensaio-admin")
    account = admin.get(f"/master/clients/{client['id']}/service-account-user")
    role = admin.get("/master/roles/admin")
    admin.call("POST", f"/master/users/{account['id']}/role-mappings/realm", [role])
    # Desde o Keycloak 26 a API de admin só aceita o token com este escopo, que um cliente
    # criado por ela não ganha sozinho.
    scope = next(s for s in admin.get("/master/client-scopes") if s["name"] == "kc-admin-api")
    admin.put(f"/master/clients/{client['id']}/default-client-scopes/{scope['id']}", {})
    temporary = admin.client("master", os.environ["ARVEN_ADMIN_CLIENT_ID"])
    admin.call("DELETE", f"/master/clients/{temporary['id']}")


# --- deriva ---------------------------------------------------------------------------------------


def drift_cases(admin):
    """(nome, muda, desfaz). Lista própria do ensaio: o `realm.py names` tem de bater com ela.

    `desfaz` só existe para o que o `apply` não apaga sozinho.
    """
    cases = []

    def add(name, change, undo=None):
        cases.append((name, change, undo))

    def field(realm, name, value, **also):
        add(f"{realm}.{name}", lambda: admin.realm(realm, **{name: value}, **also))

    field("arven", "enabled", False)
    field("arven", "registrationAllowed", True)
    field("arven", "registrationEmailAsUsername", False)
    field("arven", "loginWithEmailAllowed", False)
    field("arven", "editUsernameAllowed", True)
    field("arven", "duplicateEmailsAllowed", True, loginWithEmailAllowed=False,
          registrationEmailAsUsername=False)
    field("arven", "verifyEmail", False)
    field("arven", "resetPasswordAllowed", False)
    field("arven", "rememberMe", True)
    field("arven", "passwordPolicy", "length(8)")
    field("arven", "bruteForceProtected", False)
    field("arven", "permanentLockout", True)
    field("arven", "failureFactor", 30)
    field("arven", "waitIncrementSeconds", 1)
    field("arven", "maxFailureWaitSeconds", 60)
    field("arven", "maxDeltaTimeSeconds", 60)
    field("arven", "quickLoginCheckMilliSeconds", 1)
    field("arven", "minimumQuickLoginWaitSeconds", 1)
    field("arven", "internationalizationEnabled", False)
    field("arven", "defaultLocale", "en", supportedLocales=["pt-BR", "en"])
    field("arven", "supportedLocales", ["pt-BR", "en"])
    field("arven", "ssoSessionIdleTimeout", 86400)
    field("arven", "ssoSessionMaxLifespan", 864000)
    field("arven", "accessTokenLifespan", 36000)
    field("arven", "accessCodeLifespanLogin", 1800)
    field("arven", "actionTokenGeneratedByUserLifespan", 86400)
    field("arven", "sslRequired", "none")
    field("arven", "defaultSignatureAlgorithm", "RS512")
    field("arven", "browserFlow", "direct grant")
    # O mesmo nome por outro caminho: o fluxo ligado é o certo, mas um passo dele mudou.
    add("arven.browserFlow", lambda: admin.requirement(
        "arven", lambda e: e.get("providerId") == "auth-cookie", "DISABLED"))
    field("arven", "registrationFlow", "browser")
    field("arven", "resetCredentialsFlow", "browser")
    field("arven", "directGrantFlow", "browser")
    field("arven", "clientAuthenticationFlow", "browser")
    field("arven", "actionTokenGeneratedByAdminLifespan", 864000)

    def smtp(**changes):
        def change():
            server = admin.get("/arven")["smtpServer"]
            admin.realm("arven", smtpServer=server | changes)

        return change

    add("arven.smtpServer", smtp(starttls="false"))
    add("arven.smtpServer", smtp(host="smtp.outro.invalid"))

    def frontend_url():
        attributes = admin.get("/arven")["attributes"]
        admin.realm("arven", attributes=attributes | {"frontendUrl": "https://outro.invalid"})

    add("arven.frontendUrl", frontend_url)

    def offline_scope():
        scope = next(s for s in admin.get("/arven/client-scopes") if s["name"] == "offline_access")
        admin.put(f"/arven/default-optional-client-scopes/{scope['id']}", {})

    add("arven.optionalScopes", offline_scope)

    def offline_role():
        role = admin.get("/arven/roles/offline_access")
        admin.call("POST", "/arven/roles/default-roles-arven/composites", [role])

    add("arven.offlineAccessRole", offline_role)

    def extra_client():
        admin.call("POST", "/arven/clients", {"clientId": "intruso", "publicClient": True,
                                              "attributes": {"pkce.code.challenge.method": "S256"}})

    def remove_extra_client():
        admin.call("DELETE", f"/arven/clients/{admin.client('arven', 'intruso')['id']}")

    add("arven.clients", extra_client, remove_extra_client)

    def portal(name, attributes=None, **changes):
        add(f"arven.client.portal.{name}",
            lambda: admin.change_client("arven", "portal", attributes, **changes))

    portal("enabled", enabled=False)
    portal("standardFlowEnabled", standardFlowEnabled=False)
    for client_id in ("account-console", "security-admin-console"):
        add(f"arven.client.{client_id}.pkce",
            lambda c=client_id: admin.change_client("arven", c, {"pkce.code.challenge.method": ""}))
    portal("redirectUris", redirectUris=[f"{PORTAL}/login/callback", "https://outro.invalid/*"])
    portal("webOrigins", webOrigins=["https://outro.invalid"])
    portal("publicClient", publicClient=True)
    portal("directAccessGrantsEnabled", directAccessGrantsEnabled=True)
    portal("implicitFlowEnabled", implicitFlowEnabled=True)
    portal("serviceAccountsEnabled", serviceAccountsEnabled=True)
    portal("fullScopeAllowed", fullScopeAllowed=True)
    portal("idTokenAlg", {"id.token.signed.response.alg": "RS512"})
    portal("pkce", {"pkce.code.challenge.method": ""})
    portal("secret", secret="outro-segredo-qualquer-do-ensaio")
    add("arven.client.account.pkce",
        lambda: admin.change_client("arven", "account", {"pkce.code.challenge.method": ""}))

    def scope(kind, name):
        def change():
            found = next(s for s in admin.get("/arven/client-scopes") if s["name"] == name)
            client = admin.client("arven", "portal")
            admin.put(f"/arven/clients/{client['id']}/{kind}-client-scopes/{found['id']}", {})

        return change

    add("arven.client.portal.defaultScopes", scope("default", "profile"))
    add("arven.client.portal.optionalScopes", scope("optional", "address"))
    for client_id in ("admin-cli", "security-admin-console"):
        add(f"arven.client.{client_id}.enabled",
            lambda c=client_id: admin.change_client("arven", c, enabled=True))

    def identity_provider():
        admin.call("POST", "/arven/identity-provider/instances", {
            "alias": "intruso", "providerId": "oidc", "enabled": True,
            "config": {"authorizationUrl": "https://outro.invalid/a", "clientId": "x",
                       "tokenUrl": "https://outro.invalid/t", "clientSecret": "x"}})

    add("arven.identityProviders", identity_provider,
        lambda: admin.call("DELETE", "/arven/identity-provider/instances/intruso"))

    for alias in ("CONFIGURE_TOTP", "delete_credential", "idp_link", "delete_account",
                  "TERMS_AND_CONDITIONS"):
        add(f"arven.requiredAction.{alias}",
            lambda a=alias: admin.required_action("arven", a, True))

    field("master", "bruteForceProtected", False)
    field("master", "permanentLockout", True)
    field("master", "failureFactor", 30)
    field("master", "waitIncrementSeconds", 1)
    field("master", "maxFailureWaitSeconds", 60)
    field("master", "maxDeltaTimeSeconds", 60)
    field("master", "quickLoginCheckMilliSeconds", 1)
    field("master", "minimumQuickLoginWaitSeconds", 1)
    field("master", "passwordPolicy", "length(8)")
    field("master", "registrationAllowed", True)
    field("master", "browserFlow", "direct grant")

    # Um cliente que ignora o fluxo do realm. O `apply` só acusa.
    def flow_override(realm):
        def change():
            flows = admin.get(f"/{realm}/authentication/flows")
            flow = next(f["id"] for f in flows if f["alias"] == "direct grant")
            client = admin.client(realm, "account")
            admin.put(f"/{realm}/clients/{client['id']}",
                      client | {"authenticationFlowBindingOverrides": {"browser": flow}})

        def undo():
            client = admin.client(realm, "account")
            admin.put(f"/{realm}/clients/{client['id']}",
                      client | {"authenticationFlowBindingOverrides": {"browser": ""}})

        add(f"{realm}.flowOverrides", change, undo)

    flow_override("arven")
    flow_override("master")
    add("arven.directAccessGrants", lambda: admin.change_client(
        "arven", "account-console", directAccessGrantsEnabled=True))
    add("arven.implicitFlow", lambda: admin.change_client(
        "arven", "account", implicitFlowEnabled=True))

    def master_frontend():
        attributes = admin.get("/master")["attributes"]
        admin.realm("master", attributes=attributes | {"frontendUrl": "http://localhost:8082"})

    add("master.frontendUrl", master_frontend)
    add("master.client.admin-cli.directAccessGrantsEnabled",
        lambda: admin.change_client("master", "admin-cli", directAccessGrantsEnabled=True))
    add("master.secondFactor", lambda: admin.requirement(
        "master", lambda e: "2FA" in e["displayName"], "CONDITIONAL"))
    add("master.secondFactor", lambda: admin.requirement(
        "master", lambda e: e.get("providerId") == "auth-otp-form", "ALTERNATIVE"))
    add("master.requiredAction.CONFIGURE_TOTP",
        lambda: admin.required_action("master", "CONFIGURE_TOTP", False))
    return cases


def drifted(output, prefix="DERIVA "):
    return {line.split()[1] for line in output.splitlines() if line.startswith(prefix)}


def cmd_deriva():
    admin = Admin()
    cases = drift_cases(admin)
    status, output = run_realm("names")
    names = set(output.split())
    # O admin humano temporário é provado pelo `testar.sh`.
    wanted = {name for name, _, _ in cases} | {"master.temporaryAdmin"}
    check(status == 0 and names == wanted,
          f"deriva: nomes só no script {sorted(names - wanted)}, só no ensaio "
          f"{sorted(wanted - names)}")
    status, output = run_realm("check")
    if not check(status == 0, f"deriva: o check de um realm recém-aplicado saiu {status}: "
                              f"{sorted(drifted(output))}"):
        return
    for name, change, undo in cases:
        try:
            change()
            status, output = run_realm("check")
            check(status == 1 and name in drifted(output),
                  f"deriva: {name} mudado, check saiu {status} citando {sorted(drifted(output))}")
            if undo:
                undo()
            status, output = run_realm("apply")
            if name == "arven.enabled":
                # Desligado por alguém: o script avisa e não religa.
                check(status == 1 and name in drifted(output) and "está desligado" in output
                      and not admin.get("/arven")["enabled"],
                      f"deriva: o apply religou o realm desligado, ou não avisou ({status})")
                admin.realm("arven", enabled=True)
                continue
            fixed = drifted(output, "CORRIGIDO ")
            check(status == 0 and (undo is not None or name in fixed),
                  f"deriva: {name}: o apply não corrigiu e disse ({status}, "
                  f"{sorted(drifted(output))}, corrigidos {sorted(fixed)})")
            summary = (f"{len(fixed)} ajuste(s) estavam fora e foram corrigidos; se você não "
                       "trocou o SMTP, o segredo nem o script, confira quem mexeu")
            check(not fixed or summary in output, f"deriva: {name}: o resumo não é o combinado")
        except Exception as error:
            falhou(f"deriva: {name}: {type(error).__name__}: {str(error)[:200]}")

    # Um apply que falha no meio não pode deixar a conta temporária para trás: sem o escopo
    # `basic`, que o cliente `portal` exige, ele não tem como terminar.
    # O cadastro aberto junto: o que a falha deixar de contar, ninguém mais vê.
    admin.realm("arven", registrationAllowed=True)
    rename_scope(admin, "basic", "basic-fora")


def rename_scope(admin, old, new):
    scope = next(s for s in admin.get("/arven/client-scopes") if s["name"] == old)
    admin.put(f"/arven/client-scopes/{scope['id']}", scope | {"name": new})


def cmd_restaurar():
    rename_scope(Admin(), "basic-fora", "basic")


def cmd_metade():
    """O realm que uma primeira execução interrompida deixou: desligado e sem a marca."""
    admin = Admin()

    def leave():
        attributes = admin.get("/arven")["attributes"] | {"arvenConfigured": ""}
        admin.realm("arven", enabled=False, attributes=attributes)

    def enabled():
        return admin.get("/arven")["enabled"]

    # Com algo que o `apply` não conserta, não liga.
    leave()
    admin.call("POST", "/arven/clients", {"clientId": "intruso", "publicClient": True,
                                          "attributes": {"pkce.code.challenge.method": "S256"}})
    status, output = run_realm("apply")
    check(status == 1 and not enabled() and "arven.clients" in drifted(output),
          f"metade: com um cliente a mais, o apply ligou o realm ou saiu {status}")
    admin.call("DELETE", f"/arven/clients/{admin.client('arven', 'intruso')['id']}")
    status, output = run_realm("apply")
    check(status == 0 and enabled() and not drifted(output, "CORRIGIDO "),
          f"metade: o apply não terminou o realm ({status}, {sorted(drifted(output))})")

    # Ligado pelo console antes de o script terminar: sem a marca, mas já em uso.
    attributes = admin.get("/arven")["attributes"] | {"arvenConfigured": ""}
    admin.realm("arven", enabled=True, registrationAllowed=True, attributes=attributes)
    admin.call("POST", "/arven/clients", {"clientId": "intruso", "publicClient": True,
                                          "attributes": {"pkce.code.challenge.method": "S256"}})
    status, output = run_realm("apply")
    check(status == 1 and enabled()
          and "arven.registrationAllowed" in drifted(output, "CORRIGIDO "),
          f"metade: realm ligado sem a marca: o apply não contou o que corrigiu ({status}, "
          f"corrigidos {sorted(drifted(output, 'CORRIGIDO '))})")
    # Desligado depois, num incidente: o script não pode religar.
    admin.realm("arven", enabled=False)
    admin.call("DELETE", f"/arven/clients/{admin.client('arven', 'intruso')['id']}")
    status, output = run_realm("apply")
    check(status == 1 and not enabled() and "está desligado" in output,
          f"metade: o apply religou o realm que foi ligado à mão e desligado ({status})")
    admin.realm("arven", enabled=True)


# --- o IP que o emissor registra ------------------------------------------------------------------


def cmd_ip():
    """Uma senha errada direto no Keycloak, dizendo ter outro IP."""
    browser = Browser()
    url = auth_url()
    _, _, page = browser.request("GET", KEYCLOAK + url.removeprefix(AUTH))
    action, fields = parse_form(page)
    status, _, answer = browser.request(
        "POST", KEYCLOAK + action.removeprefix(AUTH),
        urlencode(fields | {"username": os.environ["PESSOA"], "password": "errada"}),
        {"Content-Type": "application/x-www-form-urlencoded", "X-Forwarded-For": "198.51.100.99"})
    check(status == 200 and "password" in fields_of(answer),
          f"IP: o login errado direto no emissor deu {status}")


# --- política de senha, força bruta e recusas -----------------------------------------------------


def cmd_politica():
    admin = Admin()
    user = admin.new_user("arven", "politica@arvenhub.com", emailVerified=True)
    listed = os.environ["SENHA_DA_LISTA"]
    for label, value, error in (("de 11 caracteres", new_password()[:11],
                                 "invalidPasswordMinLengthMessage"),
                                ("da lista", listed, "invalidPasswordBlacklistedMessage")):
        status, _, body = admin.set_password("arven", user, value, expect=(204, 400))
        check(status == 400 and error in json.dumps(body),
              f"senha {label}: esperava {error}, veio {status}")
    password = new_password()
    status, _, _ = admin.set_password("arven", user, password, expect=(204, 400))
    check(status == 204, f"senha boa: recusada ({status})")

    # Direct grant: a senha certa não serve, por causa do cliente; no navegador ela vale.
    entered, _ = kc_login("politica@arvenhub.com", password)
    check(entered, "admin-cli: controle, a senha certa não entra no navegador")
    for realm in ("arven", "master"):
        status, _, text = Browser().request(
            "POST", f"{KEYCLOAK}/realms/{realm}/protocol/openid-connect/token",
            urlencode({"client_id": "admin-cli", "grant_type": "password",
                       "username": "politica@arvenhub.com", "password": password}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        error = json.loads(text).get("error")
        check(status in (400, 401) and error in ("unauthorized_client", "invalid_client"),
              f"admin-cli de {realm}: esperava a recusa do cliente, veio {status} {error}")

    for label, extra in (("sem code_challenge", {"code_challenge": None,
                                                 "code_challenge_method": None}),
                         ("com plain", {"code_challenge_method": "plain"})):
        _, _, url = Browser().open_one(auth_url(**extra))
        query = parse_qs(urlsplit(url).query)
        check(query.get("error") == ["invalid_request"],
              f"pkce {label}: esperava error=invalid_request, veio {query.get('error')}")
    status, page, url = Browser().open(auth_url(redirect=f"{PORTAL}/login/callbackx"))
    check(status == 400 and "password" not in fields_of(page),
          f"redirect_uri alterada: esperava 400 sem formulário, veio {status}")

    # Cadastro: com uma tela de login aberta, a ação de registro não oferece formulário.
    # Pelo nome, e não pela senha: com `verifyEmail` o Keycloak a pede só depois do e-mail.
    check("firstName" not in fields_of(registration_page()),
          "cadastro: fechado, mas há formulário")
    admin.realm("arven", registrationAllowed=True)
    try:
        page = registration_page()
        check("firstName" in fields_of(page),
              "cadastro: controle, com o cadastro ligado não há formulário: " + visible(page))
    finally:
        admin.realm("arven", registrationAllowed=False)

    # Força bruta: depois das falhas, a senha certa é recusada. As tentativas espaçadas em mais
    # de 1 s, para não ser o bloqueio de logins rápidos.
    victim = admin.new_user("arven", "forca@arvenhub.com", emailVerified=True)
    right = new_password()
    admin.set_password("arven", victim, right)
    check(kc_login("forca@arvenhub.com", right)[0], "força bruta: controle, a senha não entra")
    for _ in range(11):
        kc_login("forca@arvenhub.com", "errada-errada-errada")
        time.sleep(1.2)
    time.sleep(3)
    check(not kc_login("forca@arvenhub.com", right)[0],
          "força bruta em arven: a senha certa entrou depois de 11 falhas")


# --- primeiro acesso, "esqueci a senha" e certificado do SMTP -------------------------------------


def mails(address):
    _, _, text = Browser().request("GET", f"{MAILPIT}/api/v1/messages?limit=200")
    return [m for m in json.loads(text)["messages"]
            if any(to["Address"] == address for to in m["To"])]


def new_mail(address, seen):
    for _ in range(30):
        found = [m for m in mails(address) if m["ID"] not in seen]
        if found:
            _, _, text = Browser().request("GET", f"{MAILPIT}/api/v1/message/{found[0]['ID']}")
            return json.loads(text)
        time.sleep(1)
    return None


def link_in(mail):
    found = re.search(rf"{re.escape(ISSUER)}/login-actions/action-token\?[^\s<>\"]+", mail["Text"])
    return html.unescape(found[0]) if found else None


def follow_link(browser, link):
    """Abre o link do e-mail e passa pela página intermediária, se houver."""
    _, page, url = browser.open(link)
    if not parse_form(page)[0]:
        proceed = re.search(r'href="([^"]*login-actions/[^"]*(?:execution|key)=[^"]*)"', page)
        if proceed:
            _, page, url = browser.open(urljoin(url, html.unescape(proceed[1])))
    return page, url


def set_by_link(link, password):
    """Devolve se a página do link tinha o formulário de senha nova e o usou."""
    browser = Browser()
    page, url = follow_link(browser, link)
    if "password-new" not in fields_of(page):
        return False
    browser.submit(page, url, {"password-new": password, "password-confirm": password})
    return True


def send_actions(admin, user):
    return admin.call("PUT", f"/arven/users/{user}/execute-actions-email",
                      ["VERIFY_EMAIL", "UPDATE_PASSWORD"], expect=None)


def cmd_senha():
    admin = Admin()
    address = "nova@arvenhub.com"
    user = admin.new_user("arven", address)
    status, _, _ = send_actions(admin, user)
    mail = new_mail(address, set()) if status == 204 else None
    if not check(mail is not None, f"primeiro acesso: o e-mail não chegou ({status})"):
        return
    check("sua conta" in mail["Text"].lower(), "primeiro acesso: o e-mail não está em português")
    password = new_password()
    link = link_in(mail)
    if not check(link and set_by_link(link, password),
                 "primeiro acesso: o link não abre o formulário de senha"):
        return
    check(admin.get(f"/arven/users/{user}")["emailVerified"] is True,
          "primeiro acesso: o e-mail não ficou verificado")
    check(not set_by_link(link, new_password()), "primeiro acesso: o link valeu duas vezes")
    entered, _ = kc_login(address, password)
    check(entered, "primeiro acesso: a senha definida não entra")

    # Esqueci a senha, pelo link da tela de login.
    seen = {m["ID"] for m in mails(address)}
    browser = Browser()
    _, page, url = browser.open(auth_url())
    forgot = re.search(r'href="([^"]*login-actions/reset-credentials[^"]*)"', page)
    if not check(forgot, "esqueci a senha: não há o link na tela de login"):
        return
    _, page, url = browser.open(urljoin(url, html.unescape(forgot[1])))
    browser.submit(page, url, {"username": address})
    mail = new_mail(address, seen)
    if not check(mail is not None, "esqueci a senha: o e-mail não chegou"):
        return
    changed = new_password()
    link = link_in(mail)
    check(link and set_by_link(link, changed), "esqueci a senha: o link não abre o formulário")
    check(not set_by_link(link, new_password()), "esqueci a senha: o link valeu duas vezes")
    check(not kc_login(address, password)[0], "esqueci a senha: a senha antiga ainda entra")
    check(kc_login(address, changed)[0], "esqueci a senha: a nova não entra")
    save(email=address, password=changed)

    # Com um nome que o certificado do SMTP não cobre, nada é enviado.
    server = admin.get("/arven")["smtpServer"]
    seen = {m["ID"] for m in mails(address)}
    admin.realm("arven", smtpServer=server | {"host": "smtp.outro.invalid",
                                              "password": os.environ["ARVEN_SMTP_PASSWORD"]})
    try:
        status, _, _ = send_actions(admin, user)
        time.sleep(5)
        check(status >= 500 and {m["ID"] for m in mails(address)} == seen,
              f"SMTP: com o certificado errado o envio saiu ({status})")
    finally:
        status, output = run_realm("apply")
        check(status == 0, f"SMTP: o apply não restaurou ({status})")


# --- login pelo portal e conexão do anchor --------------------------------------------------------


def portal_login(browser, email, password):
    _, page, url = browser.open(f"{PORTAL}/login")
    if "password" not in fields_of(page):
        return False
    values = {"password": password}
    if "username" in fields_of(page):
        values["username"] = email
    _, page, url = browser.submit(page, url, values)
    return url == f"{PORTAL}/" and "Você entrou" in page


def cmd_entrar():
    state = load()
    browser = Browser()
    if not check(portal_login(browser, state["email"], state["password"]),
                 "portal: o login não chegou à página inicial"):
        return
    # Sair do portal não encerra a sessão do emissor: o login seguinte tem de pedir a senha.
    _, page, _ = browser.open(f"{PORTAL}/")
    browser.submit(page, f"{PORTAL}/", {})
    _, page, url = browser.open(f"{PORTAL}/login")
    check(url.startswith(ISSUER) and "password" in fields_of(page),
          "portal: o segundo login entrou sem pedir a senha")


def cmd_conectar():
    state = load()
    browser = Browser()
    if not check(portal_login(browser, state["email"], state["password"]),
                 "conectar: o login no portal falhou"):
        return
    verifier, challenge = pkce()
    device = "018f4a2b7c1d7abc8def0000000000aa"
    asked = f"{PORTAL}/oauth/authorize?" + urlencode(
        {"response_type": "code", "client_id": "anchor-desktop", "redirect_uri": LOOPBACK,
         "code_challenge": challenge, "code_challenge_method": "S256", "state": secrets.token_hex(8),
         "device_id": device})
    _, page, url = browser.open(asked)
    if not check(state["email"] in page and 'value="connect"' in page,
                 "conectar: não apareceu o consentimento com o e-mail da conta: "
                 f"{visible(page)} em {urlsplit(url).path} {parse_qs(urlsplit(url).query).get('error')}"):
        return
    _, _, url = browser.submit(page, url, {"action": "connect", "label": "Ensaio"})
    code = parse_qs(urlsplit(url).query).get("code", [""])[0]
    if not check(url.startswith(LOOPBACK) and code, "conectar: o portal não voltou com o code"):
        return
    status, _, text = Browser().request(
        "POST", f"{PORTAL}/oauth/token",
        urlencode({"grant_type": "authorization_code", "client_id": "anchor-desktop", "code": code,
                   "code_verifier": verifier, "redirect_uri": LOOPBACK, "device_id": device}),
        {"Content-Type": "application/x-www-form-urlencoded"})
    if check(status == 200, f"conectar: a troca do code deu {status}"):
        print("TOKEN " + json.loads(text)["access_token"])


# --- o segundo fator do master --------------------------------------------------------------------


def totp(secret, step=0):
    counter = int(time.time() // 30) + step
    digest = hmac.new(secret.encode(), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def console_login(username, password):
    browser = Browser()
    url = auth_url("master", "security-admin-console", f"{CONSOLE}/admin/master/console/",
                   scope="openid")
    _, page, url = browser.open(url)
    _, page, url = browser.submit(page, url, {"username": username, "password": password})
    return browser, page, url


def cmd_master():
    admin = Admin()
    password = new_password()
    user = admin.new_user("master", "dono@arvenhub.com")
    admin.set_password("master", user, password)
    role = admin.get("/master/roles/admin")
    admin.call("POST", f"/master/users/{user}/role-mappings/realm", [role])

    browser, page, url = console_login("dono@arvenhub.com", password)
    if not check(not got_code(url) and "totpSecret" in fields_of(page),
                 "master: o primeiro login não pede o cadastro do segundo fator"):
        return
    secret = parse_form(page)[1]["totpSecret"]
    _, _, url = browser.submit(page, url, {"totp": totp(secret), "userLabel": "ensaio"})
    check(got_code(url), "master: o cadastro do segundo fator não entrou")

    browser, page, url = console_login("dono@arvenhub.com", password)
    check(not got_code(url) and "otp" in fields_of(page),
          "master: o segundo login não pede o código")
    _, page, url = browser.submit(page, url, {"otp": "000000"})
    check(not got_code(url), "master: um código errado entrou")
    # O código do passo seguinte: o de agora pode já ter sido usado no cadastro.
    _, _, url = browser.submit(page, url, {"otp": totp(secret, 1)})
    check(got_code(url), "master: o código certo não entrou")

    victim = admin.new_user("master", "forca@arvenhub.com")
    right = new_password()
    admin.set_password("master", victim, right)
    check("totpSecret" in fields_of(console_login("forca@arvenhub.com", right)[1]),
          "força bruta no master: controle, a senha não passa")
    for _ in range(11):
        console_login("forca@arvenhub.com", "errada-errada-errada")
        time.sleep(1.2)
    time.sleep(3)
    check("totpSecret" not in fields_of(console_login("forca@arvenhub.com", right)[1]),
          "força bruta no master: a senha certa passou depois de 11 falhas")
    for name in (user, victim):
        admin.call("DELETE", f"/master/users/{name}")


def cmd_quebrar():
    """Estraga o login do console, para a recuperação do README ter o que consertar."""
    admin = Admin()
    admin.requirement("master", lambda e: e["displayName"] == "forms", "DISABLED")
    _, page, _ = Browser().open(auth_url("master", "security-admin-console",
                                         f"{CONSOLE}/admin/master/console/", scope="openid"))
    check("password" not in fields_of(page), "recuperação: controle, o console ainda pede senha")


def cmd_consertado():
    _, page, _ = Browser().open(auth_url("master", "security-admin-console",
                                         f"{CONSOLE}/admin/master/console/", scope="openid"))
    check("password" in fields_of(page), "recuperação: o console não voltou")


def main():
    command = sys.argv[1]
    try:
        globals()[f"cmd_{command}"]()
    except Exception as error:
        line = traceback.extract_tb(error.__traceback__)[-1].lineno
        falhou(f"{command}: {type(error).__name__} na linha {line}: {str(error)[:300]}")


main()

"""Medição descartável da etapa 0 da fatia 2c-2a (não mesclar).

Sobe um Keycloak 26.8.4 de ensaio e imprime o que o plano precisa saber. O log é público: nunca
imprime senha, segredo nem token.
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import struct
import subprocess
import time
import traceback
from http.client import HTTPConnection
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

IMAGE = "arven-keycloak:medir"
BASE = "http://localhost:8080"
REDIRECT = "http://localhost:9999/cb"
PG_IMAGE = "postgres:17.11@sha256:ff87138949ad9a46f32ff23bd6852b52ce024a13dffe9b4087be98292cdd3b4f"
BLACKLIST_DIR = "/opt/keycloak/password-blacklists"

ENV = dict(os.environ, KC_DB_PASSWORD=secrets.token_hex(16))
ENV["POSTGRES_PASSWORD"] = ENV["KC_DB_PASSWORD"]
FAILED = []


def say(key, value):
    print(f"RESULT {key}: {value}", flush=True)


def docker(*args, check=True, timeout=300):
    done = subprocess.run(
        ["docker", *args], env=ENV, capture_output=True, text=True, timeout=timeout
    )
    if check and done.returncode:
        raise RuntimeError(f"docker {args[0]} saiu {done.returncode}: {done.stderr[-2000:]}")
    return done


def kc_env():
    return [
        "-e", "KC_DB_URL=jdbc:postgresql://db:5432/keycloak",
        "-e", "KC_DB_USERNAME=keycloak",
        "-e", "KC_DB_PASSWORD",
        "-e", f"KC_HOSTNAME={BASE}",
        "-e", "KC_HTTP_ENABLED=true",
    ]


OPTION = f"--spi-password-policy-password-blacklist-blacklists-path={BLACKLIST_DIR}"


def start_db():
    docker("network", "create", "medir")
    docker("run", "-d", "--name", "db", "--network", "medir", "-e", "POSTGRES_PASSWORD",
           "-e", "POSTGRES_USER=keycloak", "-e", "POSTGRES_DB=keycloak", PG_IMAGE)
    for _ in range(60):
        if docker("exec", "db", "pg_isready", "-h", "127.0.0.1", check=False).returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError("o banco não subiu")


def wait_kc():
    deadline = time.time() + 240
    while time.time() < deadline:
        try:
            if request("GET", "/realms/master")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("Keycloak não subiu: " + docker("logs", "--tail", "60", "kc").stdout)


def start_kc():
    docker("run", "-d", "--name", "kc", "--network", "medir", "-p", "127.0.0.1:8080:8080",
           *kc_env(), IMAGE, "start", "--optimized", OPTION)
    wait_kc()


def stop_kc():
    docker("stop", "kc")


def restart_kc():
    docker("start", "kc")
    wait_kc()


def bootstrap(client_id, secret):
    ENV["BOOT_SECRET"] = secret
    done = docker("run", "--rm", "--network", "medir", *kc_env(), "-e", "BOOT_SECRET", IMAGE,
                  "bootstrap-admin", "service", "--optimized", "--client-id", client_id,
                  "--client-secret:env", "BOOT_SECRET", "--no-prompt", check=False)
    tail = (done.stdout + done.stderr).strip().splitlines()[-4:]
    return done.returncode, [line[-220:] for line in tail]


# --- HTTP ---------------------------------------------------------------------------------------


def request(method, url, body=None, headers=None, jar=None):
    parts = urlsplit(urljoin(BASE, url))
    connection = HTTPConnection(parts.hostname, parts.port, timeout=60)
    headers = dict(headers or {})
    if jar:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    path = parts.path + ("?" + parts.query if parts.query else "")
    connection.request(method, path, body, headers)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    if jar is not None:
        for value in response.headers.get_all("Set-Cookie") or []:
            name, _, rest = value.partition("=")
            cookie = rest.split(";")[0]
            if cookie and "Max-Age=0" not in value:
                jar[name] = cookie
            else:
                jar.pop(name, None)
    connection.close()
    return response.status, response.headers, text


def form(url, fields, jar=None):
    return request("POST", url, urlencode(fields),
                   {"Content-Type": "application/x-www-form-urlencoded"}, jar)


def service_token(client_id, secret):
    status, _, text = form("/realms/master/protocol/openid-connect/token",
                           {"grant_type": "client_credentials", "client_id": client_id,
                            "client_secret": secret})
    return (status, json.loads(text).get("access_token"))


class Admin:
    def __init__(self, client_id, secret):
        self.client_id, self.secret = client_id, secret
        self.login()

    def login(self):
        status, self.token = service_token(self.client_id, self.secret)
        if not self.token:
            raise RuntimeError(f"conta de serviço não entrou: {status}")

    def call(self, method, path, data=None, expect=None):
        headers = {"Authorization": "Bearer " + self.token}
        if data is not None:
            headers["Content-Type"] = "application/json"
        status, response_headers, text = request(
            method, "/admin/realms" + path, None if data is None else json.dumps(data), headers)
        if status == 401:
            self.login()
            return self.call(method, path, data, expect)
        if expect is None:
            expect = (200, 201, 204)
        if status not in expect:
            raise RuntimeError(f"{method} {path}: {status} {text[:600]}")
        return status, response_headers, (json.loads(text) if text[:1] in ("[", "{") else text)

    def get(self, path):
        return self.call("GET", path)[2]


def visible(page, limit=500):
    page = re.sub(r"(?s)<(script|style|svg)[^>]*>.*?</\1>", " ", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    return " ".join(page.split())[:limit]


def parse_form(page, form_id=None):
    for match in re.finditer(r"(?s)<form([^>]*)>(.*?)</form>", page):
        attrs, body = match.groups()
        action = re.search(r'action="([^"]*)"', attrs)
        if not action or (form_id and f'id="{form_id}"' not in attrs):
            continue
        fields = {}
        for tag in re.findall(r"<input[^>]*>", body):
            name = re.search(r'name="([^"]*)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            if name:
                fields[name.group(1)] = html.unescape(value.group(1)) if value else ""
        return html.unescape(action.group(1)), fields
    return None, {}


def auth_url(realm, client_id, redirect, **extra):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    query = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
             "scope": "openid", "state": "s", "nonce": "n",
             "code_challenge": challenge.decode(), "code_challenge_method": "S256"}
    query.update(extra)
    query = {k: v for k, v in query.items() if v is not None}
    return f"/realms/{realm}/protocol/openid-connect/auth?{urlencode(query)}"


def follow(status, headers, page, jar):
    """Segue redirecionamentos dentro do emissor; para no endereço do cliente."""
    for _ in range(10):
        if status not in (302, 303):
            return status, page, None
        location = headers["Location"]
        if location.startswith("http://localhost:9999") or location.startswith(
                f"{BASE}/admin/master/console"):
            return status, "", location
        status, headers, page = request("GET", location, jar=jar)
    raise RuntimeError("redirecionamentos demais")


def open_page(url, jar):
    return follow(*request("GET", url, jar=jar), jar)


def submit(page, values, jar, form_id=None):
    action, fields = parse_form(page, form_id)
    if not action:
        raise RuntimeError("sem formulário: " + visible(page))
    fields.update(values)
    return follow(*form(action, fields, jar), jar)


def got_code(location):
    return bool(location) and "code" in parse_qs(urlsplit(location).query)


def totp(secret, step=0):
    counter = int(time.time() // 30) + step
    digest = hmac.new(secret.encode(), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def measure(name, function):
    try:
        function()
    except Exception:
        FAILED.append(name)
        print(f"FALHOU {name}\n{traceback.format_exc()}", flush=True)


# --- medições -------------------------------------------------------------------------------------

STATE = {}


def bootstrap_service():
    stop_kc()
    secret = secrets.token_hex(24)
    say("a.parado", bootstrap("tmp-a", secret))
    restart_kc()
    say("a.parado token", service_token("tmp-a", secret)[0])
    STATE["admin"] = Admin("tmp-a", secret)

    running = secrets.token_hex(24)
    say("a.no-ar", bootstrap("tmp-b", running))
    say("a.no-ar token", service_token("tmp-b", running)[0])

    stop_kc()
    other = secrets.token_hex(24)
    say("a.id repetido", bootstrap("tmp-a", other))
    restart_kc()
    say("a.id repetido, segredo novo entra", service_token("tmp-a", other)[0])
    say("a.id repetido, segredo velho entra", service_token("tmp-a", secret)[0])
    admin = STATE["admin"]
    admin.login()
    clients = admin.get("/master/clients?clientId=tmp-a")
    account = admin.get(f"/master/clients/{clients[0]['id']}/service-account-user")
    say("a.conta de serviço atributos", account.get("attributes"))
    say("a.cliente atributos", admin.get(f"/master/clients/{clients[0]['id']}").get("attributes"))
    roles = admin.get(f"/master/users/{account['id']}/role-mappings/realm")
    say("a.conta de serviço papéis", [role["name"] for role in roles])


def defaults():
    admin = STATE["admin"]
    admin.call("POST", "", {"realm": "arven", "enabled": False})
    realm = admin.get("/arven")
    keys = ["bruteForceProtected", "accessCodeLifespanLogin", "accessCodeLifespanUserAction",
            "sslRequired", "ssoSessionIdleTimeout", "accessTokenLifespan", "otpPolicyCodeReusable",
            "webAuthnPolicyPasswordlessPasskeysEnabled", "defaultRoles"]
    say("padrão do realm", {k: realm.get(k) for k in keys})
    say("ações do realm novo", {a["alias"]: [a["enabled"], a["defaultAction"]] for a in
                                admin.get("/arven/authentication/required-actions")})
    say("ações do master", {a["alias"]: [a["enabled"], a["defaultAction"]] for a in
                            admin.get("/master/authentication/required-actions")})
    say("clientes do realm novo", {
        c["clientId"]: [c["enabled"], c["publicClient"], c["directAccessGrantsEnabled"],
                        c.get("attributes", {}).get("pkce.code.challenge.method")]
        for c in admin.get("/arven/clients")})
    say("escopos opcionais", [s["name"] for s in admin.get("/arven/default-optional-client-scopes")])
    say("escopos padrão", [s["name"] for s in admin.get("/arven/default-default-client-scopes")])
    say("provedores de identidade", admin.get("/arven/identity-provider/instances"))
    smtp = {"host": "smtp.invalid", "port": "587", "from": "a@arvenhub.com", "auth": "true",
            "starttls": "true", "user": "u", "password": secrets.token_hex(8)}
    admin.call("PUT", "/arven", {"smtpServer": smtp})
    back = admin.get("/arven")["smtpServer"].get("password")
    say("senha do SMTP na leitura", "mascarada" if back == "**********" else
        ("igual à gravada" if back == smtp["password"] else "outra coisa"))


def passwords():
    admin = STATE["admin"]
    policy = "length(12) and notUsername and notEmail and passwordBlacklist(senhas.txt)"
    admin.call("PUT", "/arven", {"enabled": True, "passwordPolicy": policy,
                                 "registrationEmailAsUsername": True, "editUsernameAllowed": False,
                                 "internationalizationEnabled": True, "supportedLocales": ["pt-BR"],
                                 "defaultLocale": "pt-BR"})
    say("b.política gravada", admin.get("/arven").get("passwordPolicy"))
    listed = docker("exec", "kc", "bash", "-c",
                    f"grep -m1 -E '^[a-z0-9]{{14,}}$' {BLACKLIST_DIR}/senhas.txt").stdout.strip()
    STATE["users"] = {}
    for name in ("ana", "bia"):
        _, headers, _ = admin.call("POST", "/arven/users", {
            "username": f"{name}@arvenhub.com", "email": f"{name}@arvenhub.com", "enabled": True,
            "emailVerified": True, "firstName": name, "lastName": "Teste"})
        user = headers["Location"].rsplit("/", 1)[1]
        good = "Bx7-" + secrets.token_hex(10)
        for label, value in (("11", "Bx7-" + secrets.token_hex(4)[:7]), ("lista", listed),
                             ("boa", good)):
            status, _, text = admin.call("PUT", f"/arven/users/{user}/reset-password",
                                         {"type": "password", "value": value, "temporary": False},
                                         expect=(204, 400))
            if name == "ana":
                say(f"b.senha {label}", [status, str(text)[:300]])
        STATE["users"][name] = (user, f"{name}@arvenhub.com", good)


def client():
    admin = STATE["admin"]
    secret = secrets.token_hex(24)
    admin.call("POST", "/arven/clients", {
        "clientId": "portal", "publicClient": False, "secret": secret,
        "standardFlowEnabled": True, "directAccessGrantsEnabled": False,
        "redirectUris": [REDIRECT],
        "attributes": {"pkce.code.challenge.method": "S256"}})
    STATE["client_secret"] = secret
    for label, extra in (("sem code_challenge", {"code_challenge": None,
                                                 "code_challenge_method": None}),
                         ("plain", {"code_challenge_method": "plain"}),
                         ("redirect alterada", {"redirect_uri": REDIRECT + "x"})):
        status, page, location = open_page(auth_url("arven", "portal", REDIRECT, **extra), {})
        query = parse_qs(urlsplit(location or "").query)
        say(f"pkce {label}", [status, query.get("error"), visible(page, 120)])


def other_account():
    jar = {}
    _, ana_email, ana_password = STATE["users"]["ana"]
    _, bia_email, bia_password = STATE["users"]["bia"]
    ask = dict(prompt="login", max_age="0")
    _, page, _ = open_page(auth_url("arven", "portal", REDIRECT, **ask), jar)
    say("e.tela pt-BR", visible(page, 200))
    _, page, location = submit(page, {"username": ana_email, "password": ana_password}, jar)
    say("e.ana entra", got_code(location))

    # O logout do portal não fala com o emissor: a sessão da Ana continua no navegador.
    status, page, location = open_page(auth_url("arven", "portal", REDIRECT, **ask), jar)
    action, fields = parse_form(page)
    say("e.2º pedido", [status, got_code(location)])
    say("e.2º tela", visible(page, 600))
    say("e.2º campos", sorted(fields))
    say("e.2º mostra o e-mail da Ana", ana_email in page)
    links = [html.unescape(link) for link in re.findall(r'href="([^"]*login-actions[^"]*)"', page)]
    say("e.2º links", [urlsplit(link).path.rsplit("/", 1)[-1] + "?" + ",".join(
        sorted(parse_qs(urlsplit(link).query))) for link in links])
    if action:
        values = {"password": bia_password}
        if "username" in fields:
            values["username"] = bia_email
        _, answer, location = follow(*form(action, dict(fields, **values), dict(jar)), dict(jar))
        say("e.Bia no mesmo formulário", [got_code(location), visible(answer, 400),
                                          ana_email in answer])
    restart = [link for link in links if "restart" in link]
    if restart:
        copy = dict(jar)
        _, again, location = open_page(restart[0], copy)
        say("e.recomeçar tela", [visible(again, 400), ana_email in again])
        _, answer, location = submit(again, {"username": bia_email, "password": bia_password}, copy)
        say("e.Bia depois de recomeçar", [got_code(location), visible(answer, 400),
                                          ana_email in answer])
    status, page, location = open_page(auth_url("arven", "portal", REDIRECT, prompt="login"), jar)
    say("e.sem max_age mostra o e-mail da Ana", ana_email in page)


def seen(page):
    return re.sub(r"if \(typeof.*?\); \}", "", visible(page, 900))


def login_as_ana():
    jar = {}
    _, email, password = STATE["users"]["ana"]
    _, page, _ = open_page(auth_url("arven", "portal", REDIRECT, prompt="login", max_age="0"), jar)
    _, _, location = submit(page, {"username": email, "password": password}, jar)
    if not got_code(location):
        raise RuntimeError("a Ana não entrou")
    return jar


def try_bia(label, page, jar):
    _, email, password = STATE["users"]["bia"]
    action, fields = parse_form(page)
    say(f"{label} campos", sorted(fields))
    say(f"{label} mostra a Ana", STATE["users"]["ana"][1] in page)
    if not action or "username" not in fields:
        say(f"{label} tela", seen(page))
        return None
    _, answer, location = follow(*form(action, dict(fields, username=email, password=password),
                                       jar), jar)
    say(f"{label} Bia entra", got_code(location))
    if not got_code(location):
        say(f"{label} resposta", seen(answer))
        say(f"{label} resposta mostra a Ana", STATE["users"]["ana"][1] in answer)
    return answer


def switch_restart():
    ask = auth_url("arven", "portal", REDIRECT, prompt="login", max_age="0")
    jar = login_as_ana()
    _, page, _ = open_page(ask, jar)
    tags = re.findall(r"<a[^>]*(?:reset-login|restart)[^>]*>", page)
    say("e1.tag do link", [re.sub(r"(session_code|client_data|tab_id)=[^&\"]*", r"\1=x", t)
                           for t in tags])
    links = [html.unescape(x) for x in re.findall(r'href="([^"]*restart[^"]*)"', page)]
    if not links:
        say("e1.sem link de reinício", seen(page))
        return
    _, page, location = open_page(links[0], jar)
    say("e1.depois do link", [got_code(location), sorted(parse_form(page)[1])])
    try_bia("e1", page, jar)
    _, page, _ = open_page(ask, jar)
    try_bia("e1.novo pedido", page, jar)


def switch_logout():
    ask = auth_url("arven", "portal", REDIRECT, prompt="login", max_age="0")
    jar = login_as_ana()
    _, page, location = open_page(
        "/realms/arven/protocol/openid-connect/logout?client_id=portal", jar)
    say("e3.logout sem id_token_hint", seen(page))
    action, fields = parse_form(page)
    say("e3.confirmação campos", sorted(fields))
    if action:
        _, page, location = follow(*form(action, fields, jar), jar)
        say("e3.depois de confirmar", seen(page))
    _, page, _ = open_page(ask, jar)
    try_bia("e3", page, jar)


def switch_no_cookie():
    admin = STATE["admin"]
    path = "/arven/authentication/flows/browser/executions"
    cookie = next(e for e in admin.get(path) if e.get("providerId") == "auth-cookie")
    admin.call("PUT", path, dict(cookie, requirement="DISABLED"), expect=(200, 202, 204))
    ask = auth_url("arven", "portal", REDIRECT, prompt="login", max_age="0")
    jar = login_as_ana()
    _, page, _ = open_page(ask, jar)
    try_bia("e2", page, jar)
    say("e2.minha conta", request("GET", "/realms/arven/account/")[0])
    admin.call("PUT", path, dict(cookie, requirement="ALTERNATIVE"), expect=(200, 202, 204))


def flows():
    admin = STATE["admin"]
    return admin.get("/master/authentication/flows/browser/executions")


def show_flow(label):
    say(label, [[e["level"], e.get("providerId") or e["displayName"], e["requirement"]]
                for e in flows()])


def set_requirement(execution, requirement):
    STATE["admin"].call("PUT", "/master/authentication/flows/browser/executions",
                        dict(execution, requirement=requirement), expect=(200, 202, 204))


def find(predicate):
    return next(e for e in flows() if predicate(e))


def console_auth():
    return auth_url("master", "security-admin-console", f"{BASE}/admin/master/console/")


def second_factor():
    admin = STATE["admin"]
    password = "Bx7-" + secrets.token_hex(12)
    _, headers, _ = admin.call("POST", "/master/users", {"username": "dono", "enabled": True,
                                                         "email": "dono@arvenhub.com",
                                                         "firstName": "D", "lastName": "D"})
    user = headers["Location"].rsplit("/", 1)[1]
    admin.call("PUT", f"/master/users/{user}/reset-password",
               {"type": "password", "value": password, "temporary": False})
    role = admin.get("/master/roles/admin")
    admin.call("POST", f"/master/users/{user}/role-mappings/realm", [role])
    show_flow("c.fluxo antes")
    credentials = {"username": "dono", "password": password}

    otp = find(lambda e: e.get("providerId") == "auth-otp-form")
    subflow = [e for e in flows() if e.get("authenticationFlow") and e["level"] < otp["level"]
               and e["index"] >= 0 and "2FA" in e["displayName"]][-1]
    set_requirement(otp, "REQUIRED")
    probe = {}
    _, page, location = submit(open_page(console_auth(), probe)[1], credentials, probe)
    say("c.só o OTP REQUIRED: entra só com senha", [got_code(location), visible(page, 200)])
    set_requirement(find(lambda e: e.get("id") == subflow["id"]), "REQUIRED")
    show_flow("c.fluxo com os dois")

    jar = {}
    _, page, _ = open_page(console_auth(), jar)
    _, page, location = submit(page, credentials, jar)
    _, fields = parse_form(page)
    say("c.1º login", [got_code(location), sorted(fields), visible(page, 250)])
    secret = fields["totpSecret"]
    STATE["totp"] = secret
    _, page, location = submit(page, {"totp": totp(secret), "userLabel": "ensaio"}, jar)
    say("c.cadastro do OTP entra", [got_code(location), visible(page, 150)])

    jar = {}
    _, page, _ = open_page(console_auth(), jar)
    _, page, location = submit(page, credentials, jar)
    _, fields = parse_form(page)
    say("c.2º login pede", [got_code(location), sorted(fields)])
    _, page, location = submit(page, {"otp": "000000"}, jar)
    say("c.código errado entra", [got_code(location), visible(page, 250)])
    _, page, location = submit(page, {"otp": totp(secret, 1)}, jar)
    say("c.código certo entra", [got_code(location), visible(page, 150)])
    STATE["dono"] = (user, credentials)


def recovery():
    admin = STATE["admin"]
    forms = find(lambda e: e.get("authenticationFlow") and e["level"] == 0
                 and "forms" in e["displayName"])
    set_requirement(forms, "DISABLED")
    jar = {}
    status, page, _ = open_page(console_auth(), jar)
    say("c.fluxo quebrado", [status, parse_form(page)[0] is not None, visible(page, 200)])
    secret = secrets.token_hex(24)
    stop_kc()
    say("c.recuperação cria", bootstrap("tmp-rec", secret)[0])
    restart_kc()
    rescue = Admin("tmp-rec", secret)
    STATE["admin"] = rescue
    set_requirement(find(lambda e: e.get("id") == forms["id"]), "ALTERNATIVE")
    jar = {}
    _, page, _ = open_page(console_auth(), jar)
    say("c.depois de consertar", sorted(parse_form(page)[1]))
    admin.login()


def direct_grant():
    admin = STATE["admin"]
    _, email, password = STATE["users"]["ana"]
    _, credentials = STATE["dono"]
    for realm, user, value in (("arven", email, password),
                               ("master", "dono", credentials["password"])):
        client_data = admin.get(f"/{realm}/clients?clientId=admin-cli")[0]
        grant = {"client_id": "admin-cli", "grant_type": "password", "username": user,
                 "password": value}
        url = f"/realms/{realm}/protocol/openid-connect/token"
        status, _, text = form(url, grant)
        say(f"admin-cli {realm} ligado", [status, json.loads(text).get("error"),
                                          json.loads(text).get("error_description")])
        admin.call("PUT", f"/{realm}/clients/{client_data['id']}",
                   dict(client_data, directAccessGrantsEnabled=False))
        status, _, text = form(url, grant)
        say(f"admin-cli {realm} sem direct grant", [status, json.loads(text).get("error"),
                                                    json.loads(text).get("error_description")])


def pages():
    say("d.console", request("GET", "/admin/master/console/")[0])
    status, _, page = request("GET", "/realms/arven/account/")
    say("d.minha conta", [status, "<script" in page])
    jar = {}
    _, email, password = STATE["users"]["bia"]
    _, page, _ = open_page(auth_url("arven", "portal", REDIRECT), jar)
    say("d.cadastro com login fechado", "registration" in page)
    say("d.log com erro", [line[-200:] for line in
                           docker("logs", "kc").stdout.splitlines() if " ERROR " in line][:10])


def main():
    start_db()
    start_kc()
    measure("bootstrap", bootstrap_service)
    for name, function in (("padrões", defaults), ("senhas", passwords), ("cliente", client),
                           ("outra conta", other_account), ("reinício", switch_restart),
                           ("logout", switch_logout), ("sem cookie", switch_no_cookie),
                           ("segundo fator", second_factor), ("recuperação", recovery),
                           ("direct grant", direct_grant), ("páginas", pages)):
        measure(name, function)
    say("medições que falharam", FAILED)
    raise SystemExit(1 if FAILED else 0)


main()

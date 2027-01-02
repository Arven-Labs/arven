"""Configura os realms do Keycloak pela API de admin e confere o resultado (ADR 0016, 2c-2a).

Só a biblioteca padrão. Roda no serviço `keycloak-realm`, chamado pelo `aplicar-realm.sh`, com uma
conta de serviço temporária que o próprio `apply` apaga. Nunca apaga realm nem usuário, e a saída
nunca leva segredo: a deriva é dita só pelo NOME do ajuste. Não religa um realm que já esteve
ligado e foi desligado.

Uso: realm.py <preflight | apply | check | names>
Saída: 0 em ordem; 1 deriva ou falha; 2 entrada que falta (nada foi tocado).
"""

import json
import os
import signal
import sys
import time
from http.client import HTTPConnection
from urllib.parse import urlencode

HOST = "keycloak"
PORT = 8080
PORTAL = "https://conta.arvenhub.com"
CONSOLE = "http://localhost:8081"
OWN_PREFIX = "aplicar-"
# Atributo do realm `arven`: já foi ligado por este script.
MARK = "arvenConfigured"
INPUTS = ("ARVEN_PORTAL_OIDC_CLIENT_SECRET", "ARVEN_SMTP_HOST", "ARVEN_SMTP_PORT",
          "ARVEN_SMTP_FROM", "ARVEN_SMTP_USER", "ARVEN_SMTP_PASSWORD")

# A lista de senhas está na imagem (`Dockerfile`).
PASSWORDS = "length(12) and notUsername and notEmail and passwordBlacklist(senhas.txt)"
# Bloqueio temporário: quem sabe o e-mail tranca por até 15 min, não para sempre (ADR 0011).
BRUTE_FORCE = {
    "bruteForceProtected": True,
    "permanentLockout": False,
    "failureFactor": 10,
    "waitIncrementSeconds": 60,
    "maxFailureWaitSeconds": 900,
    "maxDeltaTimeSeconds": 43200,
    "quickLoginCheckMilliSeconds": 1000,
    "minimumQuickLoginWaitSeconds": 60,
}
MASTER = BRUTE_FORCE | {
    "passwordPolicy": PASSWORDS,
    "registrationAllowed": False,
    # Sem isto, um fluxo sem segundo fator ligado ao realm passaria pela conferência.
    "browserFlow": "browser",
}
ARVEN = BRUTE_FORCE | {
    "enabled": True,
    "registrationAllowed": False,
    "registrationEmailAsUsername": True,
    "loginWithEmailAllowed": True,
    "editUsernameAllowed": False,
    "duplicateEmailsAllowed": False,
    "verifyEmail": True,
    "resetPasswordAllowed": True,
    "rememberMe": False,
    "passwordPolicy": PASSWORDS,
    "internationalizationEnabled": True,
    "supportedLocales": ["pt-BR"],
    "defaultLocale": "pt-BR",
    # O portal pede `prompt=login`: a sessão do emissor pode ser curta.
    "ssoSessionIdleTimeout": 900,
    "ssoSessionMaxLifespan": 3600,
    "accessTokenLifespan": 300,
    # Não passa do tempo que o portal guarda o login pendente (15 min).
    "accessCodeLifespanLogin": 900,
    "actionTokenGeneratedByUserLifespan": 900,
    "sslRequired": "external",
    "defaultSignatureAlgorithm": "RS256",
    "browserFlow": "browser",
    "registrationFlow": "registration",
    "resetCredentialsFlow": "reset credentials",
    "directGrantFlow": "direct grant",
    "clientAuthenticationFlow": "clients",
    # O link da primeira senha, mandado pelo admin: o padrão do Keycloak, fixado.
    "actionTokenGeneratedByAdminLifespan": 43200,
}

# Sem segundo fator para as pessoas na v1: um invasor plantaria um que o reset não remove.
DISABLED_ACTIONS = ("CONFIGURE_TOTP", "delete_credential", "idp_link", "delete_account",
                    "TERMS_AND_CONDITIONS")
CLIENTS = {"account", "account-console", "admin-cli", "broker", "portal", "realm-management",
           "security-admin-console"}
DISABLED_CLIENTS = ("admin-cli", "security-admin-console")
PKCE = "pkce.code.challenge.method"
PKCE_CLIENTS = ("account", "account-console", "security-admin-console")
PORTAL_CLIENT = {
    "redirectUris": [f"{PORTAL}/login/callback"],
    "webOrigins": [],
    "publicClient": False,
    "standardFlowEnabled": True,
    "directAccessGrantsEnabled": False,
    "implicitFlowEnabled": False,
    "serviceAccountsEnabled": False,
    "fullScopeAllowed": False,
    "enabled": True,
}
PORTAL_ATTRIBUTES = {
    PKCE: "S256",
    "id.token.signed.response.alg": "RS256",
    "access.token.signed.response.alg": "RS256",
}
PORTAL_SCOPES = {"default": ["basic", "email"], "optional": []}

# (nível, executor ou nome do subfluxo, exigência) do fluxo `browser`, na ordem do Keycloak.
# No `master` o subfluxo do segundo fator E o código são obrigatórios: com um só dos dois, um
# admin sem segundo fator entra só com a senha (ou não entra de jeito nenhum).
_PASSWORD_STEPS = [
    (0, "auth-cookie", "ALTERNATIVE"),
    (0, "auth-spnego", "DISABLED"),
    (0, "identity-provider-redirector", "ALTERNATIVE"),
    (0, "forms", "ALTERNATIVE"),
    (1, "auth-username-password-form", "REQUIRED"),
]
BROWSER_FLOW = {
    "arven": _PASSWORD_STEPS + [(1, "Browser - Conditional 2FA", "CONDITIONAL"),
                                (2, "conditional-user-configured", "REQUIRED"),
                                (2, "auth-otp-form", "ALTERNATIVE")],
    "master": _PASSWORD_STEPS + [(1, "Browser - Conditional 2FA", "REQUIRED"),
                                 (2, "conditional-user-configured", "REQUIRED"),
                                 (2, "auth-otp-form", "REQUIRED")],
}


class ApiError(Exception):
    pass


def request(method, path, body=None, headers=None):
    connection = HTTPConnection(HOST, PORT, timeout=60)
    try:
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8", "replace")
    finally:
        connection.close()


class Admin:
    def __init__(self):
        self.client_id = os.environ["ARVEN_ADMIN_CLIENT_ID"]
        self.login()

    def login(self):
        status, text = request(
            "POST", "/realms/master/protocol/openid-connect/token",
            urlencode({"grant_type": "client_credentials", "client_id": self.client_id,
                       "client_secret": os.environ["ARVEN_ADMIN_CLIENT_SECRET"]}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        if status != 200:
            raise ApiError(f"a conta de administração não entrou ({status})")
        self.token = json.loads(text)["access_token"]

    def call(self, method, path, data=None, missing=False, retry=True):
        headers = {"Authorization": "Bearer " + self.token}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data)
        status, text = request(method, "/admin/realms" + path, body, headers)
        # Mudar o endereço do `master` invalida o token em uso.
        if status == 401 and retry:
            self.login()
            return self.call(method, path, data, missing, retry=False)
        if status == 404 and missing:
            return None
        if status >= 300:
            # Só o método, o caminho e o código: o corpo pode repetir o que foi enviado.
            raise ApiError(f"{method} {path.split('?')[0]}: {status}")
        return json.loads(text) if text[:1] in ("[", "{") else None

    def get(self, path, missing=False):
        return self.call("GET", path, missing=missing)

    def put(self, path, data):
        self.call("PUT", path, data)

    def client(self, realm, client_id):
        found = self.get(f"/{realm}/clients?{urlencode({'clientId': client_id})}")
        return found[0] if found else None


def smtp_server():
    env = os.environ
    return {"host": env["ARVEN_SMTP_HOST"], "port": env["ARVEN_SMTP_PORT"],
            "from": env["ARVEN_SMTP_FROM"], "fromDisplayName": "Conta Arven",
            "auth": "true", "starttls": "true", "ssl": "false",
            "user": env["ARVEN_SMTP_USER"], "password": env["ARVEN_SMTP_PASSWORD"]}


def flow_steps(executions):
    return [(e["level"], e.get("providerId") or e["displayName"], e["requirement"])
            for e in executions]


def temporary(representation):
    value = (representation.get("attributes") or {}).get("is_temporary_admin")
    return value in ("true", ["true"])


def temporary_admins(admin):
    """Os clientes e os usuários temporários do `master`, fora a conta em uso."""
    clients = [c for c in admin.get("/master/clients")
               if temporary(c) and c["clientId"] != admin.client_id]
    users = [u for u in admin.get("/master/users?briefRepresentation=false&max=1000")
             if temporary(u)]
    return clients, users


# --- conferir ------------------------------------------------------------------------------------


def different(found, wanted):
    if isinstance(wanted, list):
        return sorted(found or []) != sorted(wanted)
    return found != wanted


def settings_of(found, wanted, prefix):
    return {f"{prefix}.{name}": different(found.get(name), value)
            for name, value in wanted.items()}


def action_enabled(admin, realm, alias):
    path = f"/{realm}/authentication/required-actions/{alias}"
    found = admin.get(path, missing=True)
    return bool(found and found["enabled"])


def scope_names(admin, path):
    return sorted(scope["name"] for scope in admin.get(path))


def overridden(clients):
    """Algum cliente troca o fluxo de login do realm pelo seu."""
    return any(c.get("authenticationFlowBindingOverrides") for c in clients)


def examine_master(admin):
    realm = admin.get("/master")
    items = settings_of(realm, MASTER, "master")
    items["master.flowOverrides"] = overridden(admin.get("/master/clients"))
    items["master.frontendUrl"] = (realm.get("attributes") or {}).get("frontendUrl") != CONSOLE
    items["master.client.admin-cli.directAccessGrantsEnabled"] = \
        admin.client("master", "admin-cli")["directAccessGrantsEnabled"]
    items["master.secondFactor"] = flow_steps(
        admin.get("/master/authentication/flows/browser/executions")) != BROWSER_FLOW["master"]
    items["master.requiredAction.CONFIGURE_TOTP"] = \
        not action_enabled(admin, "master", "CONFIGURE_TOTP")
    clients, users = temporary_admins(admin)
    items["master.temporaryAdmin"] = bool(clients or users)
    return items


def examine_arven(admin):
    realm = admin.get("/arven", missing=True)
    if realm is None:
        return {"arven.enabled": True}
    items = settings_of(realm, ARVEN, "arven")
    items["arven.browserFlow"] |= flow_steps(
        admin.get("/arven/authentication/flows/browser/executions")) != BROWSER_FLOW["arven"]
    # A senha do SMTP volta mascarada: não há como conferi-la.
    server = realm.get("smtpServer") or {}
    items["arven.smtpServer"] = any(server.get(name) != value
                                    for name, value in smtp_server().items() if name != "password")
    items["arven.frontendUrl"] = bool((realm.get("attributes") or {}).get("frontendUrl"))
    items["arven.optionalScopes"] = bool(admin.get("/arven/default-optional-client-scopes"))
    composites = admin.get("/arven/roles/default-roles-arven/composites")
    items["arven.offlineAccessRole"] = any(r["name"] == "offline_access" for r in composites)
    items["arven.identityProviders"] = bool(admin.get("/arven/identity-provider/instances"))
    for alias in DISABLED_ACTIONS:
        items[f"arven.requiredAction.{alias}"] = action_enabled(admin, "arven", alias)

    clients = {c["clientId"]: c for c in admin.get("/arven/clients")}
    items["arven.clients"] = set(clients) != CLIENTS
    items["arven.flowOverrides"] = overridden(clients.values())
    # O `token` é público pelo proxy: nenhum cliente aceita senha pela API.
    items["arven.directAccessGrants"] = any(c.get("directAccessGrantsEnabled")
                                            for c in clients.values())
    items["arven.implicitFlow"] = any(c.get("implicitFlowEnabled") for c in clients.values())
    for client_id in DISABLED_CLIENTS:
        items[f"arven.client.{client_id}.enabled"] = \
            clients.get(client_id, {}).get("enabled") is not False
    for client_id in PKCE_CLIENTS:
        attributes = clients.get(client_id, {}).get("attributes") or {}
        items[f"arven.client.{client_id}.pkce"] = attributes.get(PKCE) != "S256"

    portal = clients.get("portal", {})
    attributes = portal.get("attributes") or {}
    prefix = "arven.client.portal"
    items |= settings_of(portal, PORTAL_CLIENT, prefix)
    items[f"{prefix}.pkce"] = attributes.get(PKCE) != "S256"
    items[f"{prefix}.idTokenAlg"] = any(attributes.get(name) != value
                                        for name, value in PORTAL_ATTRIBUTES.items()
                                        if name != PKCE)
    secret = admin.get(f"/arven/clients/{portal['id']}/client-secret") if portal else {}
    items[f"{prefix}.secret"] = \
        (secret or {}).get("value") != os.environ["ARVEN_PORTAL_OIDC_CLIENT_SECRET"]
    for kind, wanted in PORTAL_SCOPES.items():
        found = scope_names(admin, f"/arven/clients/{portal['id']}/{kind}-client-scopes") \
            if portal else None
        items[f"{prefix}.{kind}Scopes"] = found != wanted
    return items


def drift(admin):
    items = examine_master(admin) | examine_arven(admin)
    return sorted(name for name, wrong in items.items() if wrong)


def names():
    """Tudo o que o `check` sabe acusar."""
    prefix = "arven.client.portal"
    found = [f"master.{name}" for name in MASTER]
    found += ["master.flowOverrides", "arven.flowOverrides", "arven.directAccessGrants",
              "arven.implicitFlow"]
    found += ["master.frontendUrl", "master.client.admin-cli.directAccessGrantsEnabled",
              "master.secondFactor", "master.requiredAction.CONFIGURE_TOTP",
              "master.temporaryAdmin"]
    found += [f"arven.{name}" for name in ARVEN]
    found += ["arven.smtpServer", "arven.frontendUrl", "arven.optionalScopes",
              "arven.offlineAccessRole", "arven.identityProviders", "arven.clients"]
    found += [f"arven.requiredAction.{alias}" for alias in DISABLED_ACTIONS]
    found += [f"arven.client.{client_id}.enabled" for client_id in DISABLED_CLIENTS]
    found += [f"arven.client.{client_id}.pkce" for client_id in PKCE_CLIENTS]
    found += [f"{prefix}.{name}" for name in PORTAL_CLIENT]
    found += [f"{prefix}.{name}" for name in ("pkce", "idTokenAlg", "secret")]
    found += [f"{prefix}.{kind}Scopes" for kind in PORTAL_SCOPES]
    return found


# --- aplicar -------------------------------------------------------------------------------------


def set_action(admin, realm, alias, enabled):
    path = f"/{realm}/authentication/required-actions/{alias}"
    found = admin.get(path, missing=True)
    if found and found["enabled"] != enabled:
        admin.put(path, found | {"enabled": enabled})


def set_flow(admin, realm):
    wanted = {(level, name): value for level, name, value in BROWSER_FLOW[realm]}
    path = f"/{realm}/authentication/flows/browser/executions"
    for execution in admin.get(path):
        key = (execution["level"], execution.get("providerId") or execution["displayName"])
        if key in wanted and execution["requirement"] != wanted[key]:
            admin.put(path, execution | {"requirement": wanted[key]})


def change_client(admin, realm, client, changes, attributes=None):
    updated = client | changes
    if attributes:
        updated["attributes"] = (client.get("attributes") or {}) | attributes
    admin.put(f"/{realm}/clients/{client['id']}", updated)


def apply_master(admin):
    realm = admin.get("/master")
    attributes = (realm.get("attributes") or {}) | {"frontendUrl": CONSOLE}
    # Primeiro o endereço: ele troca o emissor dos tokens de admin.
    admin.put("/master", MASTER | {"attributes": attributes})
    admin.login()
    set_action(admin, "master", "CONFIGURE_TOTP", True)
    set_flow(admin, "master")
    change_client(admin, "master", admin.client("master", "admin-cli"),
                  {"directAccessGrantsEnabled": False})


def apply_portal_client(admin):
    secret = os.environ["ARVEN_PORTAL_OIDC_CLIENT_SECRET"]
    wanted = PORTAL_CLIENT | {"clientId": "portal", "secret": secret,
                              "protocol": "openid-connect"}
    if admin.client("arven", "portal") is None:
        admin.call("POST", "/arven/clients", wanted | {"attributes": PORTAL_ATTRIBUTES})
    client = admin.client("arven", "portal")
    change_client(admin, "arven", client, wanted, PORTAL_ATTRIBUTES)
    scopes = {s["name"]: s["id"] for s in admin.get("/arven/client-scopes")}
    for kind, names_wanted in PORTAL_SCOPES.items():
        path = f"/arven/clients/{client['id']}/{kind}-client-scopes"
        current = admin.get(path)
        for scope in current:
            if scope["name"] not in names_wanted:
                admin.call("DELETE", f"{path}/{scope['id']}")
        for name in names_wanted:
            if name not in {scope["name"] for scope in current}:
                if name not in scopes:
                    raise ApiError(f"o realm não tem o escopo {name}")
                admin.put(f"{path}/{scopes[name]}", {})


def apply_arven(admin):
    realm = admin.get("/arven", missing=True)
    if realm is None:
        # Um realm novo nasce sem proteção contra força bruta: só é ligado depois de configurado.
        admin.call("POST", "", {"realm": "arven", "enabled": False})
        realm = admin.get("/arven")
    # Quem liga o realm é o `apply`, depois de conferir.
    attributes = (realm.get("attributes") or {}) | {"frontendUrl": ""}
    settings = {name: value for name, value in ARVEN.items() if name != "enabled"}
    admin.put("/arven", settings | {"attributes": attributes, "smtpServer": smtp_server()})
    for alias in DISABLED_ACTIONS:
        set_action(admin, "arven", alias, False)
    for scope in admin.get("/arven/default-optional-client-scopes"):
        admin.call("DELETE", f"/arven/default-optional-client-scopes/{scope['id']}")
    offline = [r for r in admin.get("/arven/roles/default-roles-arven/composites")
               if r["name"] == "offline_access"]
    if offline:
        admin.call("DELETE", "/arven/roles/default-roles-arven/composites", offline)
    for client_id in DISABLED_CLIENTS:
        change_client(admin, "arven", admin.client("arven", client_id), {"enabled": False})
    for client_id in PKCE_CLIENTS:
        change_client(admin, "arven", admin.client("arven", client_id), {}, {PKCE: "S256"})
    apply_portal_client(admin)
    set_flow(admin, "arven")
    for client in admin.get("/arven/clients"):
        if client.get("directAccessGrantsEnabled") or client.get("implicitFlowEnabled"):
            change_client(admin, "arven", client,
                          {"directAccessGrantsEnabled": False, "implicitFlowEnabled": False})


def remove_accounts(admin, wanted):
    """Apaga as contas temporárias deste script cujo `clientId` passa em `wanted`."""
    for client in admin.get("/master/clients"):
        if temporary(client) and wanted(client["clientId"]):
            admin.call("DELETE", f"/master/clients/{client['id']}")


def remove_own_account(admin):
    # Um segundo sinal não interrompe o apagamento.
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, signal.SIG_IGN)
    try:
        admin.login()
        remove_accounts(admin, lambda client_id: client_id == admin.client_id)
    except (ApiError, OSError) as error:
        warn_left_account(admin.client_id, error)
        raise


def report(found):
    for name in found:
        print(f"DERIVA {name}")
    print("em ordem" if not found else f"{len(found)} ajuste(s) fora do esperado")
    return 1 if found else 0


def enable_once_in_order(admin, found):
    """Liga o realm que nunca esteve ligado, e só sem nada fora do esperado."""
    if set(found) - {"arven.enabled"}:
        return found
    attributes = admin.get("/arven").get("attributes") or {}
    admin.put("/arven", {"enabled": True, "attributes": attributes | {MARK: "true"}})
    return drift(admin)


def warn_left_account(client_id, error):
    print(f"a conta temporária {client_id} pode ter sobrado: rode de novo ({error})",
          file=sys.stderr)


def in_use(admin):
    """O realm `arven` está ligado ou já foi ligado: dali em diante o script não o liga mais.

    A marca é gravada assim que ele é visto ligado, mesmo com ajuste fora: um realm ligado pelo
    console antes de o script terminar também não pode ser religado depois.
    """
    realm = admin.get("/arven", missing=True)
    if not realm:
        return False
    attributes = realm.get("attributes") or {}
    if attributes.get(MARK) == "true":
        return True
    if realm.get("enabled"):
        admin.put("/arven", {"attributes": attributes | {MARK: "true"}})
        return True
    return False


def apply():
    try:
        admin = Admin()
    except (ApiError, OSError) as error:
        warn_left_account(os.environ.get("ARVEN_ADMIN_CLIENT_ID"), error)
        raise
    try:
        # Antes de conferir: a sobra de uma execução interrompida não é um alarme.
        remove_accounts(admin, lambda client_id: client_id.startswith(OWN_PREFIX)
                        and client_id != admin.client_id)
        configured = in_use(admin)
        # Numa primeira vez tudo está fora: não há mudança de ninguém para contar.
        before = drift(admin) if configured else []
        try:
            apply_master(admin)
            apply_arven(admin)
            found = drift(admin)
            if not configured:
                found = enable_once_in_order(admin, found)
        except BaseException:
            # Parte pode já ter sido desfeita, e a próxima execução não veria mais nada.
            for name in before:
                print(f"ESTAVA FORA {name}")
            if before:
                print("a execução falhou; confira no console se foram corrigidos")
            raise
        fixed = [name for name in before if name not in found]
        for name in fixed:
            print(f"CORRIGIDO {name}")
        if fixed:
            print(f"{len(fixed)} ajuste(s) estavam fora e foram corrigidos; se você não trocou "
                  "o SMTP, o segredo nem o script, confira quem mexeu")
        if "arven.enabled" in found:
            print("arven está desligado e o script não o liga assim: confira o que está fora e, "
                  "num realm que já esteve ligado, ligue pelo console")
        status = report(found)
    finally:
        # Também quando algo acima falha: a conta temporária é administradora de tudo.
        remove_own_account(admin)
    return status


def wait_for_keycloak(seconds=60):
    """A conta temporária só é criada com o Keycloak no ar: sem ele, ninguém a apagaria."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if request("GET", "/realms/master")[0] == 200:
                return True
        except OSError:
            pass
        time.sleep(2)
    return False


def missing_inputs():
    wrong = [name for name in INPUTS if not os.environ.get(name, "").strip()]
    port = os.environ.get("ARVEN_SMTP_PORT", "")
    if port and not port.isdecimal():
        wrong.append("ARVEN_SMTP_PORT")
    return wrong


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "names":
        print("\n".join(names()))
        return 0
    if command not in ("preflight", "apply", "check"):
        print("uso: realm.py <preflight | apply | check | names>", file=sys.stderr)
        return 2
    wrong = missing_inputs()
    if wrong:
        print("recusado, preencha: " + " ".join(wrong), file=sys.stderr)
        return 2
    if command == "preflight":
        if wait_for_keycloak():
            return 0
        print("recusado, o Keycloak não ficou pronto: suba o conjunto com `up -d --wait`",
              file=sys.stderr)
        return 1
    # Um `docker stop` no meio do `apply` passa pelo `finally`, que apaga a conta.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        return apply() if command == "apply" else report(drift(Admin()))
    except (ApiError, OSError, KeyError) as error:
        print(f"falhou: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

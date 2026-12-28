"""Julga o realm lido pelo `conferir.sh` (ADR 0016).

A lista do que vale está aqui, e não é o `arven-realm.json`: um erro no arquivo não muda o esperado
junto. Imprime só o nome do item que derivou, nunca o valor. Uso: julgar.py <pasta da coleta>.
"""

import json
import pathlib
import sys

CALLBACK = "https://conta.arvenhub.com/login/callback"
FLOW = "arven first broker login"
CLIENTS = {
    "account",
    "account-console",
    "admin-cli",
    "broker",
    "portal",
    "realm-management",
    "security-admin-console",
}
ACTIONS = {"VERIFY_EMAIL", "UPDATE_PASSWORD", "UPDATE_PROFILE", "VERIFY_PROFILE"}
EVENTS = {"UPDATE_CREDENTIAL", "UPDATE_PASSWORD", "DELETE_ACCOUNT"}
POLICY = {"length(12)", "notUsername", "notEmail", "passwordBlacklist(senhas.txt)"}
# Os passos do fluxo de vínculo, em ordem: quem executa (ou o nome do subfluxo) e a exigência.
STEPS = [
    ("idp-review-profile", "REQUIRED"),
    ("arven user creation or linking", "REQUIRED"),
    ("idp-create-user-if-unique", "ALTERNATIVE"),
    ("arven handle existing account", "ALTERNATIVE"),
    ("idp-confirm-link", "REQUIRED"),
    ("arven account verification", "REQUIRED"),
    ("idp-email-verification", "DISABLED"),
    ("arven reauthentication", "ALTERNATIVE"),
    ("idp-username-password-form", "REQUIRED"),
    ("arven broker 2fa", "CONDITIONAL"),
    ("conditional-user-configured", "REQUIRED"),
    ("auth-otp-form", "REQUIRED"),
]


def marked(value):
    """Há um `${NOME}` que o import não trocou."""
    if isinstance(value, str):
        return value.startswith("${ARVEN_")
    if isinstance(value, dict):
        return any(marked(item) for item in value.values())
    if isinstance(value, list):
        return any(marked(item) for item in value)
    return False


def checks(docs):
    realm = docs["realm"]
    events = docs["events"]
    for name, want in (
        ("registrationAllowed", True),
        ("registrationEmailAsUsername", True),
        ("editUsernameAllowed", False),
        ("duplicateEmailsAllowed", False),
        ("verifyEmail", True),
        ("resetPasswordAllowed", True),
        ("rememberMe", False),
        ("sslRequired", "external"),
        ("bruteForceProtected", True),
        ("permanentLockout", False),
        ("enabled", True),
        ("loginWithEmailAllowed", True),
        ("waitIncrementSeconds", 60),
        ("maxFailureWaitSeconds", 900),
        ("maxDeltaTimeSeconds", 43200),
        ("browserFlow", "browser"),
        ("registrationFlow", "registration"),
        ("resetCredentialsFlow", "reset credentials"),
        ("firstBrokerLoginFlow", FLOW),
    ):
        yield name, realm.get(name) == want
    for name, ceiling in (
        ("failureFactor", 10),
        ("ssoSessionIdleTimeout", 900),
        ("ssoSessionMaxLifespan", 3600),
        ("accessTokenLifespan", 300),
    ):
        yield name, 0 < realm.get(name, 0) <= ceiling
    yield "passwordPolicy", set((realm.get("passwordPolicy") or "").split(" and ")) == POLICY
    smtp = realm.get("smtpServer") or {}
    yield "smtp.host", bool(smtp.get("host"))
    yield "smtp.from", bool(smtp.get("from"))
    yield "smtp.starttls", smtp.get("starttls") == "true"
    yield "smtp.auth", smtp.get("auth") == "true"
    yield "marcador", not any(marked(doc) for doc in docs.values())
    attributes = realm.get("attributes") or {}
    yield "adminEventsExpiration", attributes.get("adminEventsExpiration") == "604800"
    # Um `frontendUrl` no realm troca o emissor.
    yield "frontendUrl", not attributes.get("frontendUrl")
    # Sem `ALWAYS_SET_PASSWORD_ON_REGISTER_FORM` (ADR 0011): a opção fica na configuração deste
    # passo, que não tem nenhuma. Com ela, o cadastro volta a gravar a senha antes de o e-mail ser
    # confirmado.
    password_step = [
        step
        for step in docs["registration"]
        if step.get("providerId") == "registration-password-action"
    ]
    yield (
        "cadastro",
        len(password_step) == 1
        and password_step[0].get("requirement") == "REQUIRED"
        and not password_step[0].get("authenticationConfig"),
    )

    for name, want in (
        ("eventsEnabled", True),
        ("eventsListeners", []),
        ("eventsExpiration", 604800),
        ("adminEventsEnabled", True),
        ("adminEventsDetailsEnabled", False),
    ):
        yield name, events.get(name) == want
    yield "enabledEventTypes", set(events.get("enabledEventTypes") or []) == EVENTS

    clients = {client["clientId"]: client for client in docs["clients"]}
    yield "clientes", set(clients) == CLIENTS
    portal = clients.get("portal", {})
    for name, want in (
        ("enabled", True),
        ("webOrigins", []),
        ("clientAuthenticatorType", "client-secret"),
        ("publicClient", False),
        ("standardFlowEnabled", True),
        ("implicitFlowEnabled", False),
        ("directAccessGrantsEnabled", False),
        ("serviceAccountsEnabled", False),
        ("fullScopeAllowed", False),
        ("redirectUris", [CALLBACK]),
        ("optionalClientScopes", []),
    ):
        yield f"portal.{name}", portal.get(name) == want
    yield (
        "portal.defaultClientScopes",
        sorted(portal.get("defaultClientScopes") or []) == ["basic", "email"],
    )
    attributes = portal.get("attributes") or {}
    yield "portal.pkce", attributes.get("pkce.code.challenge.method") == "S256"
    yield "portal.rs256", attributes.get("id.token.signed.response.alg") == "RS256"
    for name, key in (
        ("portal.device", "oauth2.device.authorization.grant.enabled"),
        ("portal.ciba", "oidc.ciba.grant.enabled"),
        ("portal.token-exchange", "standard.token.exchange.enabled"),
    ):
        yield name, attributes.get(key, "false") == "false"
    # Um mapeador próprio poderia, por exemplo, dar `email_verified` a quem não confirmou o e-mail.
    yield "portal.protocolMappers", not portal.get("protocolMappers")
    yield "portal.fluxos-proprios", not portal.get("authenticationFlowBindingOverrides")
    for name in ("directAccessGrantsEnabled", "implicitFlowEnabled", "serviceAccountsEnabled"):
        yield (
            f"outros-clientes.{name}",
            not any(c.get(name) for c in docs["clients"] if c["clientId"] != "portal"),
        )
    for name in ("admin-cli", "security-admin-console"):
        yield f"{name}.enabled", clients.get(name, {}).get("enabled") is False

    yield "provedores", docs["idps"] == []
    yield "acoes", {a["alias"] for a in docs["actions"] if a.get("enabled")} == ACTIONS
    steps = [
        (step.get("providerId") or step.get("displayName"), step.get("requirement"))
        for step in docs["executions"]
    ]
    yield "fluxo", steps == STEPS

    enforced = {
        profile["name"]
        for profile in docs["profiles"].get("profiles") or []
        if any(e.get("executor") == "pkce-enforcer" for e in profile.get("executors") or [])
    }
    yield (
        "politica-pkce",
        any(
            policy.get("enabled") is True
            and [c.get("condition") for c in policy.get("conditions") or []] == ["any-client"]
            and enforced & set(policy.get("profiles") or [])
            for policy in docs["policies"].get("policies") or []
        ),
    )


def main(folder):
    names = (
        "realm",
        "clients",
        "events",
        "idps",
        "actions",
        "executions",
        "registration",
        "policies",
        "profiles",
    )
    try:
        docs = {
            name: json.loads(pathlib.Path(folder, name + ".json").read_text()) for name in names
        }
        results = list(checks(docs))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"conferir: a coleta não dá para ler ({type(error).__name__})")
        return 2
    drifted = [name for name, ok in results if not ok]
    for name in drifted:
        print(f"deriva: {name}")
    if drifted:
        return 1
    print(f"realm conferido ({len(results)} itens)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

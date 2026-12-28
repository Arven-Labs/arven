# shellcheck shell=bash
# Os testes do Keycloak (ADR 0016, fatia 2c-1). Lido pelo `testar.sh`, que define `fail`, `keep`,
# `dc`, `inspect`, `address`, `wait_healthy`, `WORK`, `HERE`, `SECRETS`, `HSTS` e `MARK`.

AUTH_HOST=auth.arvenhub.com
AUTH=https://$AUTH_HOST
REALM=$AUTH/realms/arven
OIDC=$REALM/protocol/openid-connect
CALLBACK='https%3A%2F%2Fconta.arvenhub.com%2Flogin%2Fcallback'
ACURL=(curl -s -m 30 --cacert "$WORK/ca.pem" --resolve "$AUTH_HOST:443:127.0.0.1" --path-as-is)
VERIFIER=$(openssl rand -hex 32)
CHALLENGE=$(printf '%s' "$VERIFIER" | openssl dgst -sha256 -binary | basenc --base64url -w0 | tr -d '=')

# kc <nome> <status, com alternativas> <argumentos do curl...>: status, um só HSTS e o nosso.
kc() {
    local name=$1 want=$2 got
    shift 2
    : >"$WORK/body"
    : >"$WORK/headers"
    got=$("${ACURL[@]}" -o "$WORK/body" -D "$WORK/headers" -w '%{http_code}|%{redirect_url}' "$@")
    IFS='|' read -r code redirect <<<"$got"
    case "|$want|" in
    *"|$code|"*) ;;
    *) fail "$name: esperava $want, veio $code" ;;
    esac
    got=$(grep -i '^strict-transport-security:' "$WORK/headers" | tr -d '\r' | cut -d' ' -f2- | tr '\n' ' ')
    [ "$got" = "$HSTS " ] || fail "$name: HSTS '$got'"
}

authorize() { printf '%s' "$OIDC/auth?client_id=portal&response_type=code&scope=openid%20email&state=$MARK-state&nonce=$MARK-nonce&$1"; }
FULL="redirect_uri=$CALLBACK&code_challenge=$CHALLENGE&code_challenge_method=S256"

body_has() { grep -q -- "$2" "$WORK/body" || fail "$1: a resposta não tem '$2'"; }

keycloak_tests() {
    wait_healthy keycloak 180 || { dc logs --no-color keycloak; fail "subida: keycloak não ficou saudável"; }
    for _ in $(seq 30); do
        [ "$("${ACURL[@]}" -o /dev/null -w '%{http_code}' "$REALM/.well-known/openid-configuration")" = 200 ] && break
        sleep 1
    done

    # --- o que o proxy publica
    kc "discovery" 200 -H 'X-Forwarded-Host: outro.invalid' -H 'X-Forwarded-Proto: http' \
        -H 'X-Forwarded-Port: 8080' -H 'X-Forwarded-Prefix: /outro' \
        -H 'Forwarded: host=outro.invalid;proto=http' "$REALM/.well-known/openid-configuration"
    body_has "discovery: emissor" "\"issuer\":\"$REALM\""
    body_has "discovery: authorization_endpoint" "\"authorization_endpoint\":\"$OIDC/auth\""
    body_has "discovery: token_endpoint" "\"token_endpoint\":\"$OIDC/token\""
    body_has "discovery: jwks_uri" "\"jwks_uri\":\"$OIDC/certs\""
    grep -q 'outro.invalid' "$WORK/body" && fail "discovery: o cabeçalho forjado mudou um endereço"

    local path
    for path in / /admin/ /admin/master/console/ //admin/ /metrics /health \
        /realms/master/.well-known/openid-configuration /realms/arven/account/ \
        /realms/arven/clients-registrations/openid-connect /realms/arven/protocol/saml \
        /realms/arven/protocol/openid-connect/userinfo /realms/arven/../master/ \
        /realms/arven/protocol/openid-connect/registrations \
        '/realms/arven/%2e%2e/master/' '/resources/..;/admin/' /resources/../admin/ \
        /realms/arven/login-actions/../account/; do
        kc "fechado: $path" 404 "$AUTH$path"
        grep -qx 'arven-proxy' "$WORK/body" || fail "fechado: $path não é o 404 do proxy"
    done
    # Controle: por dentro o realm master existe, então o 404 de fora é do proxy.
    dc exec -T proxy wget -q -T 10 -O /dev/null http://keycloak:8080/realms/master ||
        fail "fechado: controle, o proxy não alcança o master por dentro"

    # --- o cliente do portal
    kc "autorização" 200 -c "$WORK/jar" -b "$WORK/jar" "$(authorize "$FULL")"
    body_has "autorização: página de login" 'login-actions/authenticate'
    local action resource signup
    signup=$(grep -o 'href="[^"]*login-actions/registration[^"]*"' "$WORK/body" |
        head -n1 | sed 's/^href="//; s/"$//; s/&amp;/\&/g')
    [ -n "$signup" ] || fail "autorização: a página não tem o link de cadastro"
    case $signup in
    /*) signup=$AUTH$signup ;;
    esac
    action=$(grep -o 'action="[^"]*login-actions/authenticate[^"]*"' "$WORK/body" |
        head -n1 | sed 's/^action="//; s/"$//; s/&amp;/\&/g')
    resource=$(grep -o '[="]/resources/[^"]*\.css' "$WORK/body" | head -n1 | sed 's/^[="]*//')
    [ -n "$resource" ] || fail "autorização: a página não aponta para /resources/"
    kc "recursos da página" 200 "$AUTH$resource"

    # Um login errado, com o e-mail marcado, para os logs terem o que vazar.
    kc "login errado" 200 -c "$WORK/jar" -b "$WORK/jar" --data-urlencode "username=$MARK-login@exemplo.invalid" \
        --data-urlencode "password=$MARK-senha" "${action:-$REALM/sem-formulario}"
    body_has "login errado: a recusa" 'Invalid username or password'

    kc "sem PKCE" 302 "$(authorize "redirect_uri=$CALLBACK")"
    case ${redirect:-} in
    *error=invalid_request*code_challenge*) ;;
    *) fail "sem PKCE: redirecionou para '${redirect:-}'" ;;
    esac
    kc "PKCE plain" 302 "$(authorize "redirect_uri=$CALLBACK&code_challenge=$VERIFIER&code_challenge_method=plain")"
    case ${redirect:-} in
    *error=invalid_request*code*challenge*) ;;
    *) fail "PKCE plain: redirecionou para '${redirect:-}'" ;;
    esac
    kc "outra redirect_uri" 400 "$(authorize "redirect_uri=https%3A%2F%2Fconta.arvenhub.com%2Foutra&code_challenge=$CHALLENGE&code_challenge_method=S256")"
    body_has "outra redirect_uri: o motivo" 'redirect_uri'

    # O cadastro é o link da página de login, sob `login-actions/`.
    kc "cadastro: a autorização" 200 -c "$WORK/jar2" -b "$WORK/jar2" "$(authorize "$FULL")"
    signup=$(grep -o 'href="[^"]*login-actions/registration[^"]*"' "$WORK/body" |
        head -n1 | sed 's/^href="//; s/"$//; s/&amp;/\&/g')
    case $signup in
    /*) signup=$AUTH$signup ;;
    esac
    kc "cadastro" 200 -c "$WORK/jar2" -b "$WORK/jar2" "${signup:-$REALM/sem-link}"
    body_has "cadastro: o formulário" 'name="email"'
    # Com a verificação de e-mail, a senha só é pedida depois dela: quem registra o e-mail de outra
    # pessoa não deixa uma senha na conta (ADR 0011).
    grep -q 'type="password"\|name="password' "$WORK/body" && fail "cadastro: o formulário pede senha"

    # --- o token
    local secret
    secret=$(sed -n 's/^ARVEN_PORTAL_OIDC_CLIENT_SECRET=//p' "$SECRETS/portal-login.env")
    token() {
        local name=$1 want=$2 error=$3
        shift 3
        kc "$name" "$want" "$OIDC/token" "$@"
        grep -Eq "\"error\":\"($error)\"" "$WORK/body" || fail "$name: erro inesperado: $(head -c 200 "$WORK/body")"
        grep -q 'access_token' "$WORK/body" && fail "$name: entregou um token"
    }
    # `code` é o status que o `kc` grava: o nome aqui é outro.
    local grant=(-d grant_type=authorization_code -d code=falso -d "redirect_uri=$CALLBACK" -d "code_verifier=$VERIFIER")
    token "code falso, segredo certo" 400 invalid_grant -u "portal:$secret" "${grant[@]}"
    token "code falso, segredo errado" 401 'unauthorized_client|invalid_client' -u "portal:errado" "${grant[@]}"
    token "portal: senha direta" '400|401' 'unauthorized_client|invalid_client' -u "portal:$secret" \
        -d grant_type=password -d username=a@exemplo.invalid -d password=b
    token "portal: client_credentials" '400|401' 'unauthorized_client|invalid_client' -u "portal:$secret" \
        -d grant_type=client_credentials
    token "admin-cli: senha direta" '400|401' 'unauthorized_client|invalid_client|invalid_grant' \
        -d client_id=admin-cli -d grant_type=password -d username=a@exemplo.invalid -d password=b

    # --- banco: o isolamento é por papel, o servidor é o mesmo
    local got
    as() { dc exec -T db psql -h 127.0.0.1 -U "$1" -d "$2" -tAc "$3" 2>&1; }
    [ "$(as keycloak keycloak 'SELECT 1')" = 1 ] || fail "banco: controle, keycloak não entra no banco dele"
    for pair in "keycloak portal" "portal_app keycloak" "portal_owner keycloak"; do
        read -r role database <<<"$pair"
        got=$(as "$role" "$database" 'SELECT 1')
        case $got in
        *'permission denied for database'*) ;;
        *) fail "banco: $role no banco $database: $got" ;;
        esac
    done
    got=$(dc exec -T db psql -U postgres -tAc "SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls FROM pg_roles WHERE rolname = 'keycloak'")
    [ "$got" = f ] || fail "banco: atributos do papel keycloak: '$got'"
    got=$(dc exec -T db psql -U postgres -tAc "SELECT count(*) FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname = 'keycloak')")
    [ "$got" = 0 ] || fail "banco: keycloak herda papéis: $got"
    got=$(dc exec -T db psql -U postgres -tAc "SELECT count(*) FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE d.datname = 'keycloak' AND a.grantee = 0")
    [ "$got" = 0 ] || fail "banco: PUBLIC ainda tem '$got' privilégio(s) no banco keycloak"

    # --- redes, com controle pela mesma ferramenta
    kc_reach() { dc exec -T keycloak timeout 3 bash -c "exec 3<>/dev/tcp/$1/$2" >/dev/null 2>&1; }
    local db_kc token_token token_db kc_auth
    db_kc=$(address db db-keycloak)
    token_token=$(address portal-token token)
    token_db=$(address portal-token db-token)
    kc_auth=$(address keycloak auth)
    if [ -n "$db_kc" ] && [ -n "$kc_auth" ]; then
        kc_reach "$db_kc" 5432 || fail "redes: controle, o keycloak não alcança o banco"
        kc_reach "$token_token" 8000 && fail "redes: o keycloak alcança o token"
        kc_reach "$token_db" 8000 && fail "redes: o keycloak alcança o token pela rede do banco"
        reach portal-login "$kc_auth" 8080 && fail "redes: o login alcança o keycloak por dentro"
        dc exec -T proxy nc -z -w 3 "$db_kc" 5432 && fail "redes: o proxy alcança o banco do keycloak"
    else
        fail "redes: o keycloak não está nas redes do desenho"
    fi

    keycloak_admin
}

# O primeiro administrador, o conferidor do realm e a recriação: o procedimento do README.
keycloak_admin() {
    local admin=ensaio password kid before after
    password=adm-$(openssl rand -hex 24)
    keep "senha do administrador do ensaio" "$password"
    kids() { "${ACURL[@]}" "$OIDC/certs" | grep -o '"kid":"[^"]*"' | LC_ALL=C sort | tr '\n' ' '; }
    before=$(kids)
    [ -n "$before" ] || fail "chaves: nenhum kid antes de recriar"
    dc logs --no-color keycloak >"$WORK/logs-keycloak-antes" 2>&1
    dc stop keycloak >/dev/null 2>&1
    KC_NOVO=$admin KC_NOVA_SENHA=$password dc run --rm -T -e KC_NOVO -e KC_NOVA_SENHA keycloak \
        bootstrap-admin user --optimized --no-prompt --username:env KC_NOVO \
        --password:env KC_NOVA_SENHA >"$WORK/bootstrap" 2>&1 ||
        { cat "$WORK/bootstrap"; fail "administrador: o bootstrap-admin falhou"; }
    dc up -d --force-recreate keycloak >/dev/null 2>&1 || fail "keycloak: não recriou"
    wait_healthy keycloak 180 || fail "keycloak: recriado não ficou saudável"
    for _ in $(seq 30); do
        after=$(kids)
        [ -n "$after" ] && break
        sleep 1
    done
    [ "$after" = "$before" ] || fail "chaves: mudaram ao recriar ('$before' -> '$after')"

    export KC_ADMIN=$admin KC_ADMIN_PASSWORD=$password
    "$HERE/keycloak/conferir.sh" >"$WORK/conferir" 2>&1 ||
        fail "conferir: o realm importado não passou: $(tr '\n' ' ' <"$WORK/conferir")"
    mkdir -p "$WORK/realm"
    "$HERE/keycloak/conferir.sh" coletar "$WORK/realm" >"$WORK/conferir" 2>&1 ||
        fail "conferir: a coleta falhou: $(tr '\n' ' ' <"$WORK/conferir")"
    julgar_mutacoes

    # Ao vivo: uma mudança pelo kcadm aparece, e sem credencial não passa.
    kcadm() { dc exec -T -e KC_CLI_PASSWORD="$password" keycloak /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/teste.config; }
    kcadm config credentials --server http://localhost:8080 --realm master --user "$admin" >/dev/null 2>&1 ||
        fail "kcadm: não entrou"
    kcadm update realms/arven -s verifyEmail=false >/dev/null 2>&1 || fail "kcadm: não alterou o realm"
    "$HERE/keycloak/conferir.sh" >"$WORK/conferir" 2>&1 && fail "conferir: passou com verifyEmail desligado"
    grep -q 'deriva: verifyEmail' "$WORK/conferir" || fail "conferir: não nomeou verifyEmail"
    kcadm update realms/arven -s verifyEmail=true >/dev/null 2>&1
    KC_ADMIN_PASSWORD=errada "$HERE/keycloak/conferir.sh" >"$WORK/conferir" 2>&1 &&
        fail "conferir: passou com a senha errada"
    grep -q 'realm conferido' "$WORK/conferir" && fail "conferir: disse 'conferido' sem credencial"
    unset KC_ADMIN KC_ADMIN_PASSWORD
}

# Cada item do conferidor, alterado sozinho na coleta, tem de reprovar e dar o próprio nome.
julgar_mutacoes() {
    python3 -I - "$HERE/keycloak/julgar.py" "$WORK/realm" <<'EOF' || fail "conferir: algum item passou alterado (acima)"
import copy, json, pathlib, shutil, subprocess, sys, tempfile

judge, source = sys.argv[1], pathlib.Path(sys.argv[2])


def client(docs, name):
    return next(c for c in docs["clients"] if c["clientId"] == name)


def step(docs, provider):
    return next(e for e in docs["executions"] if e.get("providerId") == provider)


def realm(key, value):
    return lambda d: d["realm"].__setitem__(key, value)


def events(key, value):
    return lambda d: d["events"].__setitem__(key, value)


def portal(key, value):
    return lambda d: client(d, "portal").__setitem__(key, value)


CASES = {
    "registrationAllowed": realm("registrationAllowed", False),
    "registrationEmailAsUsername": realm("registrationEmailAsUsername", False),
    "editUsernameAllowed": realm("editUsernameAllowed", True),
    "duplicateEmailsAllowed": realm("duplicateEmailsAllowed", True),
    "verifyEmail": realm("verifyEmail", False),
    "resetPasswordAllowed": realm("resetPasswordAllowed", False),
    "rememberMe": realm("rememberMe", True),
    "sslRequired": realm("sslRequired", "none"),
    "passwordPolicy": realm("passwordPolicy", "length(8) and notUsername and notEmail"),
    "bruteForceProtected": realm("bruteForceProtected", False),
    "permanentLockout": realm("permanentLockout", True),
    "failureFactor": realm("failureFactor", 30),
    "ssoSessionIdleTimeout": realm("ssoSessionIdleTimeout", 1800),
    "ssoSessionMaxLifespan": realm("ssoSessionMaxLifespan", 36000),
    "firstBrokerLoginFlow": realm("firstBrokerLoginFlow", "first broker login"),
    "smtp": realm("smtpServer", {}),
    "marcador": realm("smtpServer", {"host": "${ARVEN_SMTP_HOST}", "from": "a@exemplo.invalid"}),
    "adminEventsExpiration": realm("attributes", {}),
    "eventsEnabled": events("eventsEnabled", False),
    "eventsListeners": events("eventsListeners", ["jboss-logging"]),
    "enabledEventTypes": events("enabledEventTypes", ["UPDATE_PASSWORD"]),
    "eventsExpiration": events("eventsExpiration", 3600),
    "adminEventsEnabled": events("adminEventsEnabled", False),
    "adminEventsDetailsEnabled": events("adminEventsDetailsEnabled", True),
    "clientes": lambda d: d["clients"].append({"clientId": "intruso", "enabled": True}),
    "portal.publicClient": portal("publicClient", True),
    "portal.standardFlowEnabled": portal("standardFlowEnabled", False),
    "portal.implicitFlowEnabled": portal("implicitFlowEnabled", True),
    "portal.directAccessGrantsEnabled": portal("directAccessGrantsEnabled", True),
    "portal.serviceAccountsEnabled": portal("serviceAccountsEnabled", True),
    "portal.fullScopeAllowed": portal("fullScopeAllowed", True),
    "portal.redirectUris": portal("redirectUris", ["https://conta.arvenhub.com/*"]),
    "portal.attributes": portal("attributes", {}),
    "portal.defaultClientScopes": portal("defaultClientScopes", ["email"]),
    "portal.optionalClientScopes": portal("optionalClientScopes", ["offline_access"]),
    "admin-cli.enabled": lambda d: client(d, "admin-cli").__setitem__("enabled", True),
    "provedores": lambda d: d["idps"].append({"alias": "intruso"}),
    "acoes": lambda d: next(a for a in d["actions"] if a["alias"] == "CONFIGURE_TOTP").__setitem__("enabled", True),
    "fluxo": lambda d: step(d, "idp-email-verification").__setitem__("requirement", "ALTERNATIVE"),
    "politica-pkce": lambda d: d["policies"]["policies"][0].__setitem__("enabled", False),
}


def run(docs):
    with tempfile.TemporaryDirectory() as folder:
        for name, value in docs.items():
            pathlib.Path(folder, name + ".json").write_text(json.dumps(value))
        return subprocess.run([sys.executable, "-I", judge, folder], capture_output=True, text=True, timeout=30)


docs = {p.stem: json.loads(p.read_text()) for p in source.glob("*.json")}
failed = []
if run(docs).returncode != 0:
    failed.append("controle: a coleta sem alteração reprovou")
for label, change in CASES.items():
    changed = copy.deepcopy(docs)
    try:
        change(changed)
    except (KeyError, StopIteration, IndexError):
        failed.append(f"{label}: não deu para alterar")
        continue
    result = run(changed)
    if result.returncode != 1 or f"deriva: {label}" not in result.stdout:
        failed.append(f"{label}: saiu {result.returncode}: {result.stdout.strip()[:200]}")
    elif "${" in result.stdout + result.stderr:
        failed.append(f"{label}: imprimiu o valor")
for name in docs:
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(source, folder, dirs_exist_ok=True)
        pathlib.Path(folder, name + ".json").write_text("")
        empty = subprocess.run([sys.executable, "-I", judge, folder], capture_output=True, text=True, timeout=30)
        if empty.returncode == 0:
            failed.append(f"{name} vazio passou")
for line in failed:
    print(line)
print(f"{len(CASES)} itens alterados")
sys.exit(1 if failed else 0)
EOF
}

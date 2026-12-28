#!/usr/bin/env bash
# Teste do conjunto do Compose (ADR 0016, fatia 2b). Uso: testar.sh <imagem do portal>
# Gera segredos e uma CA, sobe o `compose.yml` que vai ao host e junta todas as falhas antes de
# sair. Saída 1: o conjunto falhou. Saída 2: a preparação falhou. Precisa de `sudo` sem senha.
#
# O log do CI é público: toda a saída vai para um arquivo, que só é impresso depois de conferido
# que nenhum segredo gerado está nele. Não use `set -x` nem `docker compose config`.
set -u -o pipefail

IMAGE=${1:?uso: testar.sh <imagem>}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(dirname "$HERE")
HOST=conta.arvenhub.com
# Vai em query, cabeçalho e corpo; o segundo vai no caminho, que o portal registra e o proxy não.
MARK=valormarca7f3a9c
PATHMARK=caminhomarca51be
# No lugar do método, que só aceita maiúsculas.
VERBMARK=METODOMARCA
FORGED=198.51.100
HSTS='max-age=31536000'
WORK=$(mktemp -d)
SECRETS=$WORK/secrets
# Fora de `deploy/secrets/`, para o git ter de barrar cada arquivo pelo nome.
INSIDE=$HERE/ensaio-gerado
OUT=$WORK/saida
failures=()
names=()
values=()

export ARVEN_PORTAL_IMAGE=$IMAGE ARVEN_SECRETS=$SECRETS
# Sem a variável, para conferir que o padrão publica só na própria máquina.
unset ARVEN_HTTPS_ADDRESS
# Projeto próprio: o fim do teste apaga o volume, e não pode ser o do `name:` do Compose.
PROJECT=arven-teste
export COMPOSE_PROJECT_NAME=$PROJECT
dc() { docker compose -f "$HERE/compose.yml" "$@"; }

exec 3>&1 >"$OUT" 2>&1

finish() {
    local status=$? i leaked=()
    for i in "${!values[@]}"; do
        grep -qF -- "${values[$i]}" "$OUT" && leaked+=("${names[$i]}")
    done
    if [ "${#leaked[@]}" -gt 0 ]; then
        echo "segredo na saída, que não será impressa: ${leaked[*]}" >&3
        status=1
    else
        cat "$OUT" >&3
    fi
    docker rm -f "$PROJECT-cliente-1" "$PROJECT-cliente-2" "$PROJECT-ocupante" >/dev/null 2>&1
    dc down -v --remove-orphans >/dev/null 2>&1
    sudo rm -rf "$WORK" "$INSIDE"
    exit "$status"
}
trap finish EXIT

fail() {
    failures+=("$1")
    echo "FALHOU: $1"
}

abort() {
    echo "ABORTOU na preparação: $1"
    exit 2
}

# keep <nome> <valor>: o valor não pode aparecer na saída.
keep() {
    names+=("$1")
    values+=("$2")
}

# --- segredos, CA e certificado -----------------------------------------------------------------

"$HERE/preparar.sh" "$SECRETS" >"$WORK/preparar" || abort "gerar os segredos"
for file in db migrate portal-login portal-token; do
    while IFS='=' read -r name value; do
        case $name in
        *PASSWORD* | *SECRET*) keep "$file.env:$name" "$value" ;;
        esac
    done <"$SECRETS/$file.env"
done
keep "chave de assinatura" "$(sed -n 2p "$SECRETS/chave.pem")"

openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=CA de ensaio' \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'nameConstraints=critical,permitted;DNS:arvenhub.com' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$WORK/ca.key" -out "$WORK/ca.pem" 2>/dev/null || abort "criar a CA"
openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$SECRETS/tls/key.pem" \
    -out "$WORK/leaf.csr" 2>/dev/null || abort "criar o pedido de certificado"
printf '%s\n' "subjectAltName=DNS:$HOST" 'basicConstraints=CA:FALSE' \
    'keyUsage=critical,digitalSignature,keyEncipherment' 'extendedKeyUsage=serverAuth' \
    'authorityKeyIdentifier=keyid' >"$WORK/leaf.ext"
openssl x509 -req -in "$WORK/leaf.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" -CAcreateserial \
    -days 2 -extfile "$WORK/leaf.ext" -out "$SECRETS/tls/fullchain.pem" 2>/dev/null ||
    abort "assinar o certificado"
keep "chave TLS" "$(sed -n 2p "$SECRETS/tls/key.pem")"
keep "chave da CA" "$(sed -n 2p "$WORK/ca.key")"
chmod 0644 "$WORK/ca.pem"
# Fechado, para o comando impresso ser quem abre o certificado ao proxy.
chmod 0600 "$SECRETS/tls/fullchain.pem"
chmod 0755 "$WORK"
key_digest=$(sha256sum "$SECRETS/chave.pem" | cut -d' ' -f1)
# Os comandos que o `preparar.sh` manda rodar, tais como ele os imprime.
sed -n 's/^ *sudo /sudo /p' "$WORK/preparar" >"$WORK/donos"
[ -s "$WORK/donos" ] || abort "ler os comandos que o preparar.sh imprime"
bash -e "$WORK/donos" || abort "rodar os comandos que o preparar.sh imprime"

# --- subida ---------------------------------------------------------------------------------------

timeout -k 10 300 docker compose -f "$HERE/compose.yml" up -d ||
    { dc logs --no-color; abort "subir o conjunto"; }

container() { dc ps -a -q "$1"; }
inspect() { docker inspect -f "$2" "$(container "$1")" 2>/dev/null; }

wait_healthy() {
    local service=$1
    for _ in $(seq 60); do
        [ "$(inspect "$service" '{{.State.Health.Status}}')" = healthy ] && return 0
        sleep 1
    done
    return 1
}

for service in db portal-login portal-token; do
    wait_healthy "$service" || fail "subida: $service não ficou saudável"
done

migrate=$(inspect migrate '{{.State.Status}} {{.State.ExitCode}} {{.RestartCount}} {{.HostConfig.RestartPolicy.Name}}')
[ "$migrate" = "exited 0 0 no" ] || fail "migrate: estado '$migrate', esperava 'exited 0 0 no'"

CURL=(curl -s -m 20 --cacert "$WORK/ca.pem" --resolve "$HOST:443:127.0.0.1" --path-as-is)
URL=https://$HOST

for _ in $(seq 30); do
    "${CURL[@]}" -o /dev/null "$URL/" && break
    sleep 1
done

# expect <nome> <status, com alternativas separadas por |> <argumentos do curl...>
expect() {
    local name=$1 want=$2 got
    shift 2
    : >"$WORK/body"
    got=$("${CURL[@]}" -o "$WORK/body" -w '%{http_code}|%header{strict-transport-security}|%{redirect_url}' "$@")
    IFS='|' read -r code hsts redirect <<<"$got"
    case "|$want|" in
    *"|$code|"*) ;;
    *) fail "$name: esperava $want, veio $code" ;;
    esac
    [ "$hsts" = "$HSTS" ] || fail "$name: HSTS '$hsts'"
}

expect_json() {
    local name=$1
    shift
    expect "$name" 400 "$@"
    grep -q '"error"' "$WORK/body" || fail "$name: a resposta não é o JSON do portal"
}

expect "página inicial" 302 "$URL/"
case ${redirect:-} in
*/login) ;;
*) fail "página inicial: não manda para /login (foi para '${redirect:-}')" ;;
esac
expect_json "token inválido" -d 'grant_type=nada' "$URL/oauth/token"
expect_json "token com %74" -d 'grant_type=nada' "$URL/oauth/%74oken"
expect_json "revoke inválido" -d 'grant_type=nada' "$URL/oauth/revoke"
# Vai ao processo do token (o 502 abaixo o mostra), e o Django não casa a barra dobrada.
expect "token com barra dobrada" 404 -d 'grant_type=nada' "$URL//oauth/token"

head -c 20000 /dev/zero | tr '\0' a >"$WORK/big"
expect "corpo de 20 KiB" 413 --data-binary "@$WORK/big" "$URL/oauth/token?code=$MARK-413"

"${CURL[@]}" -k --resolve "outro.invalid:443:127.0.0.1" -o /dev/null "https://outro.invalid/"
status=$?
# 35: o handshake falhou. Uma resposta vazia (52) quer dizer que houve TLS.
[ "$status" = 35 ] || fail "SNI desconhecido: esperava o handshake recusado (35), curl saiu $status"
"${CURL[@]}" -o /dev/null -H 'Host: outro.invalid' "$URL/?code=$MARK-host"
status=$?
[ "$status" = 52 ] || fail "Host errado: esperava conexão fechada sem resposta (52), curl saiu $status"

published=$(for id in $(dc ps -a -q); do docker port "$id"; done | sort -u)
[ "$published" = "443/tcp -> 127.0.0.1:443" ] || fail "portas publicadas: $published"

# --- roteamento com o processo do token parado --------------------------------------------------

dc stop portal-token >/dev/null || abort "parar o processo do token"
expect "token parado" '502|504' -H "Referer: https://outro.invalid/?code=$MARK-502ref" \
    -d 'grant_type=nada' "$URL/oauth/token?code=$MARK-502"
expect "revoke parado" '502|504' -d 'grant_type=nada' "$URL/oauth/revoke"
expect "barra dobrada parado" '502|504' -d 'grant_type=nada' "$URL//oauth/token"
expect "login com o token parado" 302 "$URL/"
dc start portal-token >/dev/null || abort "voltar o processo do token"
wait_healthy portal-token || fail "subida: portal-token não voltou"
# O proxy só volta a achar o processo na próxima consulta ao DNS.
for _ in $(seq 20); do
    [ "$("${CURL[@]}" -o /dev/null -w '%{http_code}' -d 'grant_type=nada' "$URL/oauth/token")" = 400 ] &&
        break
    sleep 1
done

# --- um balde por cliente -------------------------------------------------------------------------

cat >"$WORK/request.py" <<'EOF'
import http.client
import socket
import ssl
import sys

context = ssl.create_default_context(cafile="/teste/ca.pem")


class Connection(http.client.HTTPSConnection):
    def connect(self):
        raw = socket.create_connection(("proxy", 443), 5)
        self.sock = context.wrap_socket(raw, server_hostname=self.host)


connection = Connection("conta.arvenhub.com", context=context, timeout=15)
headers = {"Content-Type": "application/x-www-form-urlencoded", "X-Forwarded-For": sys.argv[1]}
connection.request("POST", "/oauth/token", body="grant_type=nada", headers=headers)
print(connection.getresponse().status)
EOF
chmod 0644 "$WORK/request.py"
for client in "$PROJECT-cliente-1" "$PROJECT-cliente-2"; do
    docker run -d --name "$client" --network "${PROJECT}_web" -v "$WORK/ca.pem:/teste/ca.pem:ro" \
        -v "$WORK/request.py:/teste/request.py:ro" "$IMAGE" sleep 600 >/dev/null ||
        abort "subir $client"
done

admin() { dc exec -T db psql -U postgres -d portal -tAc "$1" 2>/dev/null; }

buckets() {
    admin 'DELETE FROM throttle_ratewindow' >/dev/null
    for pair in "$PROJECT-cliente-1 $FORGED.1" "$PROJECT-cliente-1 $FORGED.2" \
        "$PROJECT-cliente-2 $FORGED.3"; do
        read -r client address <<<"$pair"
        got=$(docker exec "$client" python /teste/request.py "$address")
        # Dentro de `$(...)`: o `fail` daqui se perderia, então o erro vai no resultado.
        [ "$got" = 400 ] || echo -n "$client recebeu '$got'; "
    done
    admin "SELECT count(DISTINCT window_start) || ':' || string_agg(count::text, ',' ORDER BY count) FROM throttle_ratewindow"
}
result=$(buckets)
# A janela de 10 minutos pode virar no meio: repete uma vez.
case $result in
*2:*) result=$(buckets) ;;
esac
[ "$result" = "1:1,2" ] || fail "baldes: esperava um por cliente ('1:1,2'), veio '$result'"

# --- pedidos com o valor-marca --------------------------------------------------------------------

expect "callback com marca" 400 "$URL/login/callback?code=$MARK-callback&state=$MARK-callback"
expect "cabeçalhos com marca" 302 -H "Referer: https://outro.invalid/?code=$MARK-referer" \
    -H "Cookie: x=$MARK-cookie" -H "Authorization: Bearer $MARK-authorization" \
    -A "$MARK-agente" "$URL/"
expect "formulário de outro site" 403 -X POST \
    -H "Referer: https://outro.invalid/?code=$MARK-csrf" "$URL/logout"
expect_json "corpo com marca" -d "grant_type=$MARK-corpo" "$URL/oauth/token"
expect_json "query com marca" -d 'grant_type=nada' "$URL/oauth/token?code=$MARK-query"
expect "caminho desconhecido" 404 "$URL/$PATHMARK"
malformed=$(printf 'GET /?code=%s-malformado HTTP/1.1\r\nHost: %s\r\nX: \001\r\n\r\n' "$MARK" "$HOST" |
    timeout 10 openssl s_client -quiet -servername "$HOST" -connect 127.0.0.1:443 2>/dev/null | head -n1)
case $malformed in
*' 400 '*) ;;
*) fail "pedido malformado: esperava 400, veio '$malformed'" ;;
esac
# Método em minúsculas: quem recusa é o próprio proxy, sem chegar ao portal.
refused=$(printf 'get /?code=%s-recusado HTTP/1.1\r\nHost: %s\r\n\r\n' "$MARK" "$HOST" |
    timeout 10 openssl s_client -quiet -servername "$HOST" -connect 127.0.0.1:443 2>/dev/null | head -n1)
case $refused in
*' 400 '*) ;;
*) fail "pedido recusado pelo proxy: esperava 400, veio '$refused'" ;;
esac
"${CURL[@]}" -o /dev/null -X "$VERBMARK" "$URL/" || fail "método desconhecido: sem resposta"

# --- banco ----------------------------------------------------------------------------------------

app() { dc exec -T db psql -h 127.0.0.1 -U portal_app -d portal -tAc "$1"; }

# Erros de SQL com valor: no texto do comando e no `DETAIL` da restrição.
app "SELECT 1/0 /* $MARK-sql */" >/dev/null 2>&1
insert="INSERT INTO throttle_ratewindow (key, window_start, count) VALUES ('$MARK-chave', now(), 1)"
app "$insert" >/dev/null 2>&1 || fail "banco: portal_app não insere"
app "$insert" >/dev/null 2>&1 && fail "banco: a chave repetida entrou"
admin 'DELETE FROM throttle_ratewindow' >/dev/null

roles=$(admin "SELECT string_agg(rolname || ':' || rolsuper || rolcreaterole || rolcreatedb || rolreplication || rolbypassrls, ' ' ORDER BY rolname) FROM pg_roles WHERE rolname IN ('portal_app', 'portal_owner')")
nothing=falsefalsefalsefalsefalse
[ "$roles" = "portal_app:$nothing portal_owner:$nothing" ] || fail "banco: atributos '$roles'"
memberships=$(admin "SELECT count(*) FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname LIKE 'portal%')")
[ "$memberships" = 0 ] || fail "banco: papéis herdados: $memberships"
public=$(admin "SELECT count(*) FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE d.datname = 'portal' AND a.grantee = 0")
[ "$public" = 0 ] || fail "banco: PUBLIC ainda tem $public privilégio(s) no banco portal"
tables=$(admin "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
[ "${tables:-0}" -ge 5 ] 2>/dev/null || fail "banco: só ${tables:-0} tabelas"
full=$(admin "SELECT count(*) FROM (SELECT table_name FROM information_schema.role_table_grants WHERE grantee = 'portal_app' AND table_schema = 'public' AND table_name <> 'django_migrations' GROUP BY table_name HAVING string_agg(privilege_type, ',' ORDER BY privilege_type) = 'DELETE,INSERT,SELECT,UPDATE') AS exact")
[ "$full" = "$((${tables:-0} - 1))" ] ||
    fail "banco: $full tabelas com exatamente os quatro privilégios, de $((${tables:-0} - 1))"
history=$(admin "SELECT string_agg(privilege_type, ',' ORDER BY privilege_type) FROM information_schema.role_table_grants WHERE grantee = 'portal_app' AND table_name = 'django_migrations'")
[ "$history" = SELECT ] || fail "banco: portal_app em django_migrations: '$history'"
denied=$(app 'CREATE TABLE intrusa ()' 2>&1)
case $denied in
*'permission denied for schema'*) ;;
*) fail "banco: portal_app criou tabela ($denied)" ;;
esac
denied=$(app 'DROP TABLE throttle_ratewindow' 2>&1)
case $denied in
*'must be owner'*) ;;
*) fail "banco: portal_app apagou tabela ($denied)" ;;
esac
for service in portal-login portal-token; do
    user=$(dc exec -T "$service" python manage.py shell -c \
        'from django.db import connection; c = connection.cursor(); c.execute("select current_user"); print(c.fetchone()[0])' |
        tail -n1)
    [ "$user" = portal_app ] || fail "banco: $service conectado como '$user'"
done

# --- contêineres ----------------------------------------------------------------------------------

# A lista vem do conjunto: um serviço novo entra em todas as checagens sem editar nada aqui.
mapfile -t services < <(dc ps -a --services | sort)
[ "${#services[@]}" -ge 5 ] || abort "listar os serviços (${#services[@]})"

# Volumes pelo nome, montagens do host pela origem.
mounts() {
    inspect "$1" '{{range .Mounts}}{{if eq (print .Type) "volume"}}{{println .Name}}{{else}}{{println .Source}}{{end}}{{end}}' |
        grep . | LC_ALL=C sort | tr '\n' ' '
}
env_of() { inspect "$1" '{{range .Config.Env}}{{println .}}{{end}}'; }
sorted() { printf '%s\n' "$@" | LC_ALL=C sort | tr '\n' ' '; }

for service in "${services[@]}"; do
    case $service in
    portal-token) want=$(sorted "$SECRETS/chave.pem") ;;
    proxy) want=$(sorted "$HERE/nginx/nginx.conf" "$SECRETS/tls/fullchain.pem" "$SECRETS/tls/key.pem") ;;
    db) want=$(sorted "${PROJECT}_pgdata" "$HERE/postgres/papeis.sh") ;;
    *) want="" ;;
    esac
    got=$(mounts "$service")
    [ "$got" = "$want" ] || fail "montagens: $service tem '$got', esperava '$want'"
    if [ "$service" != portal-token ]; then
        env_of "$service" | grep -q '^ARVEN_PORTAL_SIGNING_KEY_FILE=' &&
            fail "chave: variável em $service"
    fi
done

# Cada segredo só no ambiente destes serviços. A lista é fixa: tirada dos próprios `.env`, um
# segredo gravado no arquivo errado mudaria o esperado junto.
for i in "${!values[@]}"; do
    case ${names[$i]} in
    db.env:POSTGRES_PASSWORD) want="db " ;;
    db.env:PORTAL_OWNER_PASSWORD | migrate.env:*DB_PASSWORD) want="db migrate " ;;
    db.env:PORTAL_APP_PASSWORD | portal-*.env:*DB_PASSWORD) want="db portal-login portal-token " ;;
    portal-*.env:*SECRET_KEY) want="portal-login portal-token " ;;
    migrate.env:*SECRET*) want="migrate " ;;
    portal-login.env:*OIDC*) want="portal-login " ;;
    portal-token.env:*OIDC*) want="portal-token " ;;
    *.env:*) want="(segredo sem dono declarado no teste)" ;;
    *) continue ;;
    esac
    got=""
    for service in "${services[@]}"; do
        env_of "$service" | grep -qF -- "${values[$i]}" && got+="$service "
    done
    [ "$got" = "$want" ] || fail "segredo ${names[$i]}: em '$got', esperava '$want'"
done

for service in "${services[@]}"; do
    if [ "$service" != db ]; then
        hardening=$(inspect "$service" '{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}')
        [ "$hardening" = "true [ALL]" ] || fail "endurecimento: $service '$hardening'"
    fi
    case $(inspect "$service" '{{.HostConfig.SecurityOpt}}') in
    *no-new-privileges*) ;;
    *) fail "endurecimento: $service sem no-new-privileges" ;;
    esac
    hardening=$(inspect "$service" '{{.HostConfig.Privileged}} {{.HostConfig.CapAdd}} {{.HostConfig.LogConfig.Type}} {{index .HostConfig.LogConfig.Config "max-size"}} {{index .HostConfig.LogConfig.Config "max-file"}}')
    [ "$hardening" = "false [] json-file 10m 5" ] || fail "endurecimento: $service '$hardening'"
    if [ "$service" != migrate ]; then
        restart=$(inspect "$service" '{{.HostConfig.RestartPolicy.Name}}')
        [ "$restart" = unless-stopped ] || fail "reinício: $service com '$restart'"
    fi
done
grep -qx 'name: arven' "$HERE/compose.yml" || fail "compose: o nome do projeto, o do volume, mudou"

# --- redes ----------------------------------------------------------------------------------------

address() {
    inspect "$1" "{{with index .NetworkSettings.Networks \"${PROJECT}_$2\"}}{{.IPAddress}}{{end}}"
}

# reach <serviço do portal> <ip> <porta>
reach() {
    dc exec -T "$1" python -c \
        'import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3)' \
        "$2" "$3" >/dev/null 2>&1
}

for network in token db-login db-token; do
    internal=$(docker network inspect -f '{{.Internal}}' "${PROJECT}_$network" 2>/dev/null)
    [ "$internal" = true ] || fail "redes: $network não é interna"
done
db_login=$(address db db-login)
db_token=$(address db db-token)
token_token=$(address portal-token token)
token_db=$(address portal-token db-token)
if [ -n "$db_login" ] && [ -n "$db_token" ] && [ -n "$token_token" ] && [ -n "$token_db" ]; then
    reach portal-login "$db_login" 5432 || fail "redes: controle, o login não alcança o banco"
    dc exec -T proxy nc -z -w 3 "$token_token" 8000 || fail "redes: controle, o proxy não alcança o token"
    for ip in "$db_login" "$db_token"; do
        dc exec -T proxy nc -z -w 3 "$ip" 5432 && fail "redes: o proxy alcança o banco em $ip"
    done
    for ip in "$token_token" "$token_db"; do
        reach portal-login "$ip" 8000 && fail "redes: o login alcança o processo do token em $ip"
    done
else
    fail "redes: falta uma das redes do desenho"
fi

# --- configuração do nginx ------------------------------------------------------------------------

dc exec -T proxy nginx -T >"$WORK/nginx" 2>/dev/null || fail "nginx: não mostrou a configuração"
# lines <quantas> <trecho exato, sem o recuo>
lines() {
    local got
    got=$(sed 's/^[[:space:]]*//' "$WORK/nginx" | grep -cxF -- "$2")
    [ "$got" = "$1" ] || fail "nginx: '$2' aparece $got vezes, esperava $1"
}
lines 2 'keepalive 0;'
lines 1 'error_log stderr warn;'
lines 1 'error_log stderr emerg;'
lines 1 'proxy_set_header X-Forwarded-For $remote_addr;'
# As rajadas não distinguem a taxa nem a rajada configuradas: as linhas fixam os números.
for zone in home callback revoke; do
    lines 1 "limit_req_zone \$limit_$zone zone=$zone:10m rate=60r/m;"
    lines 1 "limit_req zone=$zone burst=30 nodelay;"
done

# --- limite de taxa (por último: enche os baldes do proxy) ----------------------------------------

# burst <nome> <quantos> <caminho> [argumentos do curl]
burst() {
    local name=$1 count=$2 path=$3 started codes
    shift 3
    local urls=()
    for i in $(seq "$count"); do
        urls+=("$URL$path?code=$MARK-rajada$i" -o /dev/null)
    done
    started=$(date +%s)
    "${CURL[@]}" --parallel --parallel-immediate --parallel-max "$count" \
        -w '%{http_code} %header{strict-transport-security}\n' "$@" "${urls[@]}" >"$WORK/burst"
    seconds=$(($(date +%s) - started))
    codes=$(cut -d' ' -f1 "$WORK/burst" | sort | uniq -c | tr '\n' ' ')
    echo "rajada $name: $codes em ${seconds}s"
    [ "$seconds" -lt 15 ] || fail "rajada $name: ${seconds}s, o proxy enfileirou em vez de recusar"
    grep -vq " $HSTS\$" "$WORK/burst" && fail "rajada $name: resposta sem HSTS"
}
# limited <nome> <status de quem passa>: os 31 da rajada mais um por segundo; o resto é 429.
limited() {
    local total accepted
    total=$(grep -c . "$WORK/burst")
    accepted=$(grep -c "^$2 " "$WORK/burst")
    [ "$total" = 60 ] || fail "rajada $1: $total respostas, esperava 60"
    grep -q '^429 ' "$WORK/burst" || fail "rajada $1: nenhum 429"
    grep -qvE "^($2|429) " "$WORK/burst" && fail "rajada $1: status que não é $2 nem 429"
    [ "$accepted" -ge 25 ] && [ "$accepted" -le $((32 + seconds)) ] ||
        fail "rajada $1: passaram $accepted, esperava de 25 a $((32 + seconds))"
}

burst "página inicial" 60 /
limited "página inicial" 302
burst "callback" 60 /login/%63allback
limited "callback" 400
burst "revoke" 60 /oauth/revoke -d 'grant_type=nada'
limited "revoke" 400
burst "token" 60 /oauth/token -d 'grant_type=nada'
passed=$(grep -c '^400 ' "$WORK/burst")
[ "$passed" = 60 ] || fail "rajada token: $passed de 60 passaram; o proxy não limita esta rota"

# --- logs -----------------------------------------------------------------------------------------

sleep 1
dc logs --no-color >"$WORK/logs" 2>&1
dc logs --no-color proxy >"$WORK/logs-proxy" 2>&1
dc logs --no-color db >"$WORK/logs-db" 2>&1
echo '--- logs ---'
cat "$WORK/logs"
echo '--- fim dos logs ---'
# Premissas: sem as linhas, a ausência da marca não diz nada.
# Com o token parado o proxy responde 502 ou 504, e nos dois casos o erro levaria o pedido ao log.
for status in 400 413 429 444 '50[24]'; do
    grep -qE " $status [0-9.]+\$" "$WORK/logs-proxy" || fail "logs: o proxy não registrou um $status"
done
grep -q 'login refused' "$WORK/logs" || fail "logs: a recusa do callback não apareceu"
grep -q 'division by zero' "$WORK/logs-db" || fail "logs: o erro de SQL não apareceu no do banco"
grep -q 'duplicate key' "$WORK/logs-db" || fail "logs: a chave repetida não apareceu no do banco"
leaked=$(grep -o "$MARK-[a-z0-9]*" "$WORK/logs" | sed 's/[0-9]*$//' | sort -u | tr '\n' ' ')
[ -z "$leaked" ] || fail "logs: o valor-marca apareceu: $leaked"
grep -q "$PATHMARK" "$WORK/logs-proxy" && fail "logs: o proxy registrou um caminho do cliente"
grep -qE ' outro / [0-9]{3} ' "$WORK/logs-proxy" || fail "logs: o método desconhecido não virou 'outro'"
grep -q "$VERBMARK" "$WORK/logs-proxy" && fail "logs: o proxy registrou o método do cliente"
addresses=("$FORGED.")
addresses+=("$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' "${PROJECT}_web")")
for client in "$PROJECT-cliente-1" "$PROJECT-cliente-2"; do
    addresses+=("$(docker inspect -f "{{(index .NetworkSettings.Networks \"${PROJECT}_web\").IPAddress}}" "$client")")
done
for ip in "${addresses[@]}"; do
    [ -n "$ip" ] || abort "ler o endereço de um cliente"
    grep -qF "$ip" "$WORK/logs" && fail "logs: o endereço $ip apareceu"
done

# --- o proxy acha o contêiner recriado ------------------------------------------------------------

before=$(address portal-login web)
dc rm -sf portal-login >/dev/null || abort "remover o login"
# Ocupa o endereço liberado, para o novo contêiner ter outro.
docker run -d --name "$PROJECT-ocupante" --network "${PROJECT}_web" "$IMAGE" sleep 300 >/dev/null ||
    abort "subir o ocupante"
dc up -d portal-login >/dev/null || abort "recriar o login"
wait_healthy portal-login || fail "subida: portal-login recriado não ficou saudável"
after=$(address portal-login web)
[ -n "$after" ] && [ "$after" != "$before" ] || abort "o login recriado ficou com o mesmo endereço"
# Passada a rajada, o balde de `/` esvazia a um por segundo.
found=""
for _ in $(seq 20); do
    got=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$URL/")
    [ "$got" = 302 ] && found=1 && break
    sleep 1
done
[ -n "$found" ] || fail "recriação: o proxy não achou o login novo (último status $got)"

# --- segredos no disco ----------------------------------------------------------------------------

again=$("$HERE/preparar.sh" "$SECRETS" 2>&1) && fail "preparar.sh: aceitou uma pasta que já existe"
case $again in
*'recusado:'*) ;;
*) fail "preparar.sh: a segunda execução não foi recusada pelo motivo certo ($again)" ;;
esac
now=$(sudo sha256sum "$SECRETS/chave.pem" | cut -d' ' -f1)
[ "$now" = "$key_digest" ] || fail "preparar.sh: a chave mudou"

"$HERE/preparar.sh" "$INSIDE" >/dev/null || fail "preparar.sh: não gerou dentro do repositório"
[ -f "$INSIDE/portal-token.env" ] || fail "preparar.sh: faltam os arquivos para o teste do git"
for file in "$INSIDE"/*.env "$INSIDE/chave.pem" "$INSIDE/tls/key.pem" "$HERE/secrets/qualquer"; do
    git -C "$REPO" check-ignore -q "$file" || fail "git: ${file#"$HERE"/} não é ignorado"
done

# --- parada ---------------------------------------------------------------------------------------

timeout -k 5 120 docker compose -f "$HERE/compose.yml" stop >/dev/null || fail "parada: o stop não voltou"
for service in "${services[@]}"; do
    code=$(inspect "$service" '{{.State.ExitCode}}')
    [ "$code" = 0 ] || fail "parada: $service saiu com $code"
done

if [ "${#failures[@]}" -gt 0 ]; then
    echo "=== ${#failures[@]} falha(s) ==="
    printf 'FALHOU: %s\n' "${failures[@]}"
    exit 1
fi
echo "=== conjunto aprovado ==="

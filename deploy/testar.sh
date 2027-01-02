#!/usr/bin/env bash
# Teste do conjunto do Compose (ADR 0016, fatias 2b, 2c-1 e 3).
# Uso: testar.sh <imagem do portal> <imagem do gateway> <imagem do Keycloak>
# Gera segredos e uma CA, sobe o `compose.yml` que vai ao host e junta todas as falhas antes de
# sair. Saída 1: o conjunto falhou. Saída 2: a preparação falhou. Precisa de `sudo` sem senha.
#
# O log do CI é público: toda a saída vai para um arquivo, que só é impresso depois de conferido
# que nenhum segredo gerado está nele. Não use `set -x` nem `docker compose config`.
set -u -o pipefail

IMAGE=${1:?uso: testar.sh <imagem do portal> <imagem do gateway> <imagem do Keycloak>}
GATEWAY_IMAGE=${2:?falta a imagem do gateway}
KEYCLOAK_IMAGE=${3:?falta a imagem do Keycloak}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(dirname "$HERE")
HOST=conta.arvenhub.com
BACKUP_HOST=backup.arvenhub.com
AUTH_HOST=auth.arvenhub.com
# O IP que o proxy diz ao Keycloak no lugar do cliente (RFC 5737, só documentação).
FIXED_IP=192.0.2.1
# O S3 do ensaio: o mesmo Garage dos testes do arca, fora do Compose que vai ao host.
GARAGE_IMAGE='dxflrs/garage:v2.5.0@sha256:677e5b758e4425a325b811c425c026bf35a4bf42f7ddbaa773de3f4fd779a5a5'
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

# A imagem do portal que confia na CA de ensaio, para o login falar com o emissor.
TRUSTING_IMAGE=arven-portal:ensaio
export ARVEN_PORTAL_IMAGE=$TRUSTING_IMAGE ARCA_GATEWAY_IMAGE=$GATEWAY_IMAGE ARVEN_SECRETS=$SECRETS
export ARVEN_KEYCLOAK_IMAGE=$KEYCLOAK_IMAGE
# Sem a variável, para conferir que o padrão publica só na própria máquina.
unset ARVEN_HTTPS_ADDRESS
# Projeto próprio: o fim do teste apaga o volume, e não pode ser o do `name:` do Compose.
PROJECT=arven-teste
export COMPOSE_PROJECT_NAME=$PROJECT
# O `aplicar-realm.sh` respeita o `COMPOSE_FILE`: o ensaio acrescenta o arquivo dele adiante.
export COMPOSE_FILE=$HERE/compose.yml
dc() { docker compose "$@"; }
# A caixa de e-mail do ensaio (SMTP com STARTTLS e senha).
MAIL_IMAGE='axllent/mailpit:v1.35.1@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721'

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
    docker rm -f "$PROJECT-cliente-1" "$PROJECT-cliente-2" "$PROJECT-ocupante" \
        "$PROJECT-garage" "$PROJECT-purge" "$PROJECT-admin" "$PROJECT-ensaio" "$PROJECT-mail" \
        >/dev/null 2>&1
    dc down -v --remove-orphans >/dev/null 2>&1
    docker network rm "$PROJECT-preparo" >/dev/null 2>&1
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
for path in "$SECRETS"/*.env; do
    while IFS='=' read -r name value; do
        case $name in
        # As credenciais do S3 nascem vazias: um valor vazio casaria com qualquer saída.
        *PASSWORD* | *SECRET*) [ -z "$value" ] || keep "${path##*/}:$name" "$value" ;;
        esac
    done <"$path"
done
keep "chave de assinatura" "$(sed -n 2p "$SECRETS/chave.pem")"

openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=CA de ensaio' \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'nameConstraints=critical,permitted;DNS:arvenhub.com' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$WORK/ca.key" -out "$WORK/ca.pem" 2>/dev/null || abort "criar a CA"
openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$SECRETS/tls/key.pem" \
    -out "$WORK/leaf.csr" 2>/dev/null || abort "criar o pedido de certificado"
printf '%s\n' "subjectAltName=DNS:$HOST,DNS:$BACKUP_HOST,DNS:$AUTH_HOST" 'basicConstraints=CA:FALSE' \
    'keyUsage=critical,digitalSignature,keyEncipherment' 'extendedKeyUsage=serverAuth' \
    'authorityKeyIdentifier=keyid' >"$WORK/leaf.ext"
openssl x509 -req -in "$WORK/leaf.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" -CAcreateserial \
    -days 2 -extfile "$WORK/leaf.ext" -out "$SECRETS/tls/fullchain.pem" 2>/dev/null ||
    abort "assinar o certificado"
keep "chave TLS" "$(sed -n 2p "$SECRETS/tls/key.pem")"
keep "chave da CA" "$(sed -n 2p "$WORK/ca.key")"
chmod 0644 "$WORK/ca.pem"
cat >"$WORK/ensaio.yml" <<EOF
services:
  keycloak:
    environment:
      KC_TRUSTSTORE_PATHS: /ensaio-ca.pem
    volumes:
      - $WORK/ca.pem:/ensaio-ca.pem:ro
EOF
export COMPOSE_FILE=$HERE/compose.yml:$WORK/ensaio.yml
# Fechado, para o comando impresso ser quem abre o certificado ao proxy.
chmod 0600 "$SECRETS/tls/fullchain.pem"
chmod 0755 "$WORK"
key_digest=$(sha256sum "$SECRETS/chave.pem" | cut -d' ' -f1)
# Os comandos que o `preparar.sh` manda rodar, tais como ele os imprime.
sed -n 's/^ *sudo /sudo /p' "$WORK/preparar" >"$WORK/donos"
[ -s "$WORK/donos" ] || abort "ler os comandos que o preparar.sh imprime"
bash -e "$WORK/donos" || abort "rodar os comandos que o preparar.sh imprime"

mkdir "$WORK/imagem" && cp "$WORK/ca.pem" "$WORK/imagem/ca.pem"
printf '%s\n' "FROM $IMAGE" 'COPY --chmod=0444 ca.pem /ensaio-ca.pem' \
    'ENV SSL_CERT_FILE=/ensaio-ca.pem' >"$WORK/imagem/Dockerfile"
DOCKER_BUILDKIT=1 docker build -q -t "$TRUSTING_IMAGE" "$WORK/imagem" >/dev/null ||
    abort "construir a imagem do portal que confia na CA de ensaio"

# --- o S3 do ensaio ---------------------------------------------------------------------------------

docker network create "$PROJECT-preparo" >/dev/null || abort "criar a rede do Garage"
cat >"$WORK/garage.toml" <<EOF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$(openssl rand -hex 32)"

[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:3900"
root_domain = ".s3.garage.localhost"
EOF
chmod 0444 "$WORK/garage.toml"
GARAGE=$PROJECT-garage
docker run -d --name "$GARAGE" --network "$PROJECT-preparo" \
    -v "$WORK/garage.toml:/etc/garage.toml:ro" "$GARAGE_IMAGE" >/dev/null || abort "subir o Garage"
for _ in $(seq 30); do
    docker exec "$GARAGE" /garage status >/dev/null 2>&1 && break
    sleep 1
done
node=$(docker exec "$GARAGE" /garage status | awk '/^[0-9a-f]{16}/ {print $1; exit}')
[ -n "$node" ] || abort "o Garage não ficou pronto"
docker exec "$GARAGE" /garage layout assign -z dc1 -c 2G "$node" >/dev/null &&
    docker exec "$GARAGE" /garage layout apply --version 1 >/dev/null &&
    docker exec "$GARAGE" /garage bucket create backup >/dev/null ||
    abort "preparar o Garage"

# set_env <arquivo> <nome> <valor>: troca a linha que o preparar.sh deixou. Um nome que ele não
# deixou é erro (o gateway não subiria no host); só o `ALLOW_HTTP` é do ensaio.
set_env() {
    if grep -q "^$2=" "$1" 2>/dev/null; then
        sed -i "s|^$2=.*|$2=$3|" "$1"
    else
        [[ $2 == *_S3_ALLOW_HTTP ]] || fail "preparar.sh: $(basename "$1") não tem $2"
        printf '%s=%s\n' "$2" "$3" >>"$1"
    fi
}

# Uma chave do S3 para o gateway e outra para o purge, como em produção. No Garage as duas apagam.
for pair in "gateway ARCA_GATEWAY" "purge ARCA_GATEWAY_PURGE"; do
    read -r name prefix <<<"$pair"
    docker exec "$GARAGE" /garage key create "$name" >"$WORK/key" || abort "criar a chave $name"
    docker exec "$GARAGE" /garage bucket allow --read --write --owner backup --key "$name" \
        >/dev/null || abort "liberar o bucket"
    key_id=$(awk '/^Key ID:/ {print $3}' "$WORK/key")
    secret=$(awk '/^Secret key:/ {print $3}' "$WORK/key")
    [ -n "$key_id" ] && [ -n "$secret" ] || abort "ler a chave do Garage"
    keep "$name.env:${prefix}_S3_SECRET_ACCESS_KEY" "$secret"
    file=$SECRETS/$name.env
    [ -f "$file" ] || fail "preparar.sh: não gerou $name.env"
    set_env "$file" "${prefix}_S3_ENDPOINT" http://garage:3900
    set_env "$file" "${prefix}_S3_REGION" garage
    set_env "$file" "${prefix}_S3_BUCKET" backup
    set_env "$file" "${prefix}_S3_ACCESS_KEY_ID" "$key_id"
    set_env "$file" "${prefix}_S3_SECRET_ACCESS_KEY" "$secret"
    set_env "$file" "${prefix}_S3_ALLOW_HTTP" true
done
rm -f "$WORK/key"

# --- subida ---------------------------------------------------------------------------------------

timeout -k 10 300 docker compose up -d ||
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

docker network connect --alias garage "${PROJECT}_s3" "$GARAGE" ||
    fail "redes: não há a rede s3 para o Garage"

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
        -v "$WORK/request.py:/teste/request.py:ro" "$IMAGE" sleep 2000 >/dev/null ||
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

# --- o emissor (ADR 0016, fatia 2c-1) -------------------------------------------------------------

AUTH=https://$AUTH_HOST
ISSUER=$AUTH/realms/arven
CURL+=(--resolve "$AUTH_HOST:443:127.0.0.1")
KC_NET_IP=172.30.254.3

wait_healthy_slow() {
    local _
    for _ in $(seq 4); do
        wait_healthy "$1" && return 0
    done
    return 1
}

# --- os realms, pelo `aplicar-realm.sh` (ADR 0016, fatia 2c-2a) -----------------------------------

# kcadm <argumentos>: dentro do contêiner, onde fica a sessão da conta de serviço do ensaio.
kcadm() {
    dc exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config
}
# kc_login <cliente> <segredo>
kc_login() {
    dc exec -T -e KC_CLI_CLIENT_SECRET="$2" keycloak /opt/keycloak/bin/kcadm.sh \
        config credentials --server http://localhost:8080 --realm master --client "$1" \
        --config /tmp/kcadm.config
}
# temporary_admin <cliente> <segredo>: como o dono na recuperação (README.md).
temporary_admin() {
    ARVEN_TMP_SECRET=$2 dc run -T --rm -e ARVEN_TMP_SECRET keycloak-admin bootstrap-admin \
        service --optimized --client-id "$1" --client-secret:env ARVEN_TMP_SECRET --no-prompt \
        >"$WORK/admin" 2>&1
}
# aplicar <o que se espera: a saída> <nome>
aplicar() {
    local got
    "$HERE/aplicar-realm.sh" >"$WORK/aplicar" 2>&1
    got=$?
    echo "--- aplicar-realm.sh ($2): saída $got ---"
    show_clean "$WORK/aplicar" "aplicar-realm.sh ($2)"
    [ "$got" = "$1" ] || fail "aplicar-realm.sh ($2): saiu $got, esperava $1"
}
# show_clean <arquivo> <nome>: só imprime o que não leva um segredo (o log do CI é público).
has_secret() { sed 's/sha256:[0-9a-f]*//g' "$1" | grep -qE '[0-9a-f]{48}'; }
show_clean() {
    if has_secret "$1"; then
        fail "$2: há um segredo na saída, que não é impressa"
    else
        cat "$1"
    fi
}
# Clientes administradores que deviam ter sumido. `attributes(*)`: sem o `(*)` o `kcadm` devolve
# o campo vazio, e a lista sairia sempre vazia.
temporary_clients() {
    kcadm get clients -r master --fields 'clientId,attributes(*)' |
        python3 -I -c 'import json, sys
print(" ".join(c["clientId"] for c in json.load(sys.stdin)
               if c.get("attributes", {}).get("is_temporary_admin") == "true"
               or c["clientId"].startswith("aplicar-")))'
}
# ensaio <comando> [argumentos do docker exec]: cada linha FALHOU do roteiro vira uma falha.
ensaio() {
    local command=$1 line
    shift
    docker exec "$@" "$PROJECT-ensaio" python -I /ensaio/ensaio.py "$command" >"$WORK/ensaio" 2>&1 ||
        fail "ensaio $command: o roteiro saiu com erro"
    while IFS= read -r line; do
        case $line in
        'FALHOU '*) fail "${line#FALHOU }" ;;
        'TOKEN '*) anchor_token=${line#TOKEN } ;;
        *) echo "$line" ;;
        esac
    done <"$WORK/ensaio"
}

admin_password=$(openssl rand -hex 16)
person_password=$(openssl rand -hex 16)
ensaio_secret=$(openssl rand -hex 16)
temporary_secret=$(openssl rand -hex 16)
# Com `$`, que o Compose interpolaria se o arquivo de ambiente não fosse lido como está.
smtp_password=$(openssl rand -hex 16)'$x'
keep "senha do admin de ensaio" "$admin_password"
keep "senha da pessoa de ensaio" "$person_password"
keep "segredo do admin do ensaio" "$ensaio_secret"
keep "segredo temporário do ensaio" "$temporary_secret"
keep "senha do SMTP" "$smtp_password"

wait_healthy_slow keycloak || fail "emissor: o Keycloak não ficou saudável"

# Sem SMTP, o script recusa antes de criar qualquer coisa.
aplicar 2 "sem SMTP"
expect "sem SMTP: o realm não pode existir" 404 "$ISSUER/.well-known/openid-configuration"

openssl req -newkey rsa:2048 -nodes -subj '/CN=smtp.arvenhub.com' -keyout "$WORK/smtp.key" \
    -out "$WORK/smtp.csr" 2>/dev/null || abort "criar o pedido do certificado do SMTP"
printf '%s\n' 'subjectAltName=DNS:smtp.arvenhub.com' 'basicConstraints=CA:FALSE' \
    'extendedKeyUsage=serverAuth' 'authorityKeyIdentifier=keyid' >"$WORK/smtp.ext"
openssl x509 -req -in "$WORK/smtp.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" -CAcreateserial \
    -days 2 -extfile "$WORK/smtp.ext" -out "$WORK/smtp.pem" 2>/dev/null || abort "assinar o SMTP"
chmod 0644 "$WORK/smtp.pem" "$WORK/smtp.key"
MP_SMTP_AUTH="keycloak:$smtp_password" docker create --name "$PROJECT-mail" \
    --network "${PROJECT}_mail" --network-alias smtp.arvenhub.com \
    --network-alias smtp.outro.invalid -e MP_SMTP_AUTH -e MP_SMTP_REQUIRE_STARTTLS=true \
    -e MP_SMTP_TLS_CERT=/smtp.pem -e MP_SMTP_TLS_KEY=/smtp.key -v "$WORK/smtp.pem:/smtp.pem:ro" \
    -v "$WORK/smtp.key:/smtp.key:ro" "$MAIL_IMAGE" >/dev/null || abort "criar a caixa de e-mail"
docker network connect --alias mailpit "${PROJECT}_web" "$PROJECT-mail" || fail "redes: mailpit"
docker start "$PROJECT-mail" >/dev/null || abort "subir a caixa de e-mail"

set_env "$SECRETS/keycloak-realm.env" ARVEN_SMTP_HOST smtp.arvenhub.com
set_env "$SECRETS/keycloak-realm.env" ARVEN_SMTP_PORT 1025
set_env "$SECRETS/keycloak-realm.env" ARVEN_SMTP_FROM nao-responda@arvenhub.com
set_env "$SECRETS/keycloak-realm.env" ARVEN_SMTP_USER keycloak
set_env "$SECRETS/keycloak-realm.env" ARVEN_SMTP_PASSWORD "$smtp_password"

aplicar 0 "num Keycloak vazio"
grep -q '^CORRIGIDO ' "$WORK/aplicar" && fail "aplicar: disse ter corrigido num Keycloak vazio"
aplicar 0 "de novo"
grep -q '^CORRIGIDO ' "$WORK/aplicar" && fail "aplicar: disse ter corrigido sem nada mudado"

# A conta de serviço permanente do ensaio nasce de uma temporária.
temporary_admin tmp-ensaio "$temporary_secret" ||
    fail "emissor: o serviço avulso não criou a conta temporária: $(tail -n5 "$WORK/admin")"
docker create --name "$PROJECT-ensaio" --network "${PROJECT}_web" \
    --env-file "$SECRETS/keycloak-realm.env" -e ARVEN_ADMIN_CLIENT_ID=ensaio-admin \
    -e ARVEN_ADMIN_CLIENT_SECRET="$ensaio_secret" -v "$WORK/ca.pem:/teste/ca.pem:ro" \
    -v "$HERE/ensaio/ensaio.py:/ensaio/ensaio.py:ro" -v "$HERE/keycloak/realm.py:/realm/realm.py:ro" \
    "$IMAGE" sleep 2000 >/dev/null || abort "criar o contêiner do ensaio"
docker network connect "${PROJECT}_auth" "$PROJECT-ensaio" || fail "redes: ensaio"
docker start "$PROJECT-ensaio" >/dev/null || abort "subir o contêiner do ensaio"
ensaio admin -e ARVEN_ADMIN_CLIENT_ID=tmp-ensaio -e ARVEN_ADMIN_CLIENT_SECRET="$temporary_secret" \
    -e ENSAIO_SECRET="$ensaio_secret"
kc_login ensaio-admin "$ensaio_secret" || fail "emissor: o admin de ensaio não entra"

kcadm create users -r arven -s enabled=true -s email="$MARK-usuario@arvenhub.com" \
    -s username="$MARK-usuario@arvenhub.com" -s emailVerified=true -s firstName=A -s lastName=B ||
    fail "emissor: não criou a pessoa de ensaio"
kcadm set-password -r arven --username "$MARK-usuario@arvenhub.com" \
    --new-password "$person_password" || fail "emissor: não definiu a senha da pessoa"
subject=$(kcadm get users -r arven -q "username=$MARK-usuario@arvenhub.com" --fields id)
[[ $subject == *'"id"'* ]] || fail "aplicar: controle, não leu a conta antes"
aplicar 0 "com uma conta criada"
[ "$(kcadm get users -r arven -q "username=$MARK-usuario@arvenhub.com" --fields id)" = "$subject" ] ||
    fail "aplicar: a conta ou o sub mudaram"

delete_master_client() {
    kcadm delete "clients/$(kcadm get clients -r master -q "clientId=$1" --fields id |
        python3 -I -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])')" -r master
}
# Uma conta temporária que não é deste script (a da recuperação, esquecida) é acusada.
temporary_admin tmp-plantado "$temporary_secret" || fail "emissor: não plantou a conta temporária"
got=$(temporary_clients) || fail "aplicar: controle, não listou os clientes do master"
[ "$got" = tmp-plantado ] || fail "aplicar: controle, a conta plantada não aparece na lista: '$got'"
aplicar 1 "com uma conta temporária esquecida"
grep -qx 'DERIVA master.temporaryAdmin' "$WORK/aplicar" ||
    fail "aplicar: não acusou a conta temporária esquecida"
delete_master_client tmp-plantado || fail "emissor: não apagou a conta plantada"
# A sobra de uma execução interrompida deste script é apagada, sem alarme.
temporary_admin aplicar-sobra "$temporary_secret" || fail "emissor: não plantou a sobra"
aplicar 0 "com a sobra de uma execução anterior"
got=$(temporary_clients) || fail "aplicar: controle, não listou os clientes do master"
[ -z "$got" ] || fail "aplicar: a sobra continua: $got"

# Com o Keycloak fora do ar a conta não é criada: não haveria quem a apagasse.
dc stop keycloak >/dev/null || fail "emissor: não parou o Keycloak"
aplicar 1 "com o Keycloak parado"
grep -q 'o Keycloak não ficou pronto' "$WORK/aplicar" ||
    fail "aplicar: parado, não disse o motivo"
dc start keycloak >/dev/null || fail "emissor: o Keycloak não voltou"
wait_healthy_slow keycloak || fail "emissor: o Keycloak não voltou saudável"
kc_login ensaio-admin "$ensaio_secret" || fail "emissor: o admin de ensaio não voltou"
got=$(temporary_clients) || fail "aplicar: controle, não listou os clientes do master"
[ -z "$got" ] || fail "aplicar: parado, deixou uma conta: $got"

ensaio deriva
# Sem o escopo `basic` o script não tem como terminar; a conta temporária dele tem de sumir.
aplicar 1 "sem o escopo basic"
grep -qx 'ESTAVA FORA arven.registrationAllowed' "$WORK/aplicar" ||
    fail "aplicar: falhou no meio sem dizer o que estava fora"
grep -qx 'a execução falhou; confira no console se foram corrigidos' "$WORK/aplicar" ||
    fail "aplicar: falhou no meio sem mandar conferir"
got=$(temporary_clients) || fail "aplicar: controle, não listou os clientes do master"
[ -z "$got" ] || fail "aplicar: sobrou conta temporária depois de falhar: $got"
ensaio restaurar
ensaio metade
# O último a gravar o SMTP tem de ser o script, pelo Compose: os `apply` do ensaio leem a senha
# por outro caminho e esconderiam um `$` interpolado.
aplicar 0 "depois da deriva"
got=$(temporary_clients) || fail "aplicar: controle, não listou os clientes do master"
[ -z "$got" ] || fail "aplicar: sobrou conta temporária: $got"

listed=$(dc exec -T keycloak grep -m1 -E '^[a-z0-9]{14,}$' \
    /opt/keycloak/password-blacklists/senhas.txt) || fail "senha: não há a lista na imagem"
ensaio politica -e SENHA_DA_LISTA="$listed"
ensaio senha
ensaio entrar
ensaio master

# Recuperação do README: o login do console quebrado, consertado com uma conta temporária.
ensaio quebrar
temporary_admin tmp-recupera "$temporary_secret" || fail "recuperação: não criou a conta"
kc_login tmp-recupera "$temporary_secret" || fail "recuperação: a conta temporária não entra"
# O passo vai INTEIRO: só `id` e `requirement` zeraria a prioridade e mudaria a ordem do fluxo.
step=$(kcadm get authentication/flows/browser/executions -r master |
    python3 -I -c 'import json, sys
step = next(e for e in json.load(sys.stdin) if e["displayName"] == "forms")
print(json.dumps(step | {"requirement": "ALTERNATIVE"}))')
kcadm update authentication/flows/browser/executions -r master -b "$step" ||
    fail "recuperação: não consertou"
kcadm delete "clients/$(kcadm get clients -r master -q clientId=tmp-recupera --fields id |
    python3 -I -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])')" -r master ||
    fail "recuperação: não apagou a conta temporária"
ensaio consertado
kc_login ensaio-admin "$ensaio_secret" || fail "emissor: o admin de ensaio não voltou"

# O admin humano temporário, como o dono o cria: o `check` o acusa enquanto existir.
dc stop keycloak >/dev/null || fail "emissor: não parou o Keycloak"
dc run -T --name "$PROJECT-admin" -e SENHA="$admin_password" keycloak-admin \
    bootstrap-admin user --optimized --username ensaio --password:env SENHA >"$WORK/admin" 2>&1 ||
    fail "emissor: o serviço avulso não criou o admin: $(tail -n5 "$WORK/admin")"
got=$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}' \
    "$PROJECT-admin")
[ "$got" = "true [ALL] [no-new-privileges:true]" ] || fail "endurecimento: keycloak-admin '$got'"
got=$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' "$PROJECT-admin")
[ "$got" = "${PROJECT}_db-auth " ] || fail "redes: keycloak-admin está em '$got'"
docker rm "$PROJECT-admin" >/dev/null || fail "emissor: não removeu o serviço avulso"
dc start keycloak >/dev/null || fail "emissor: o Keycloak não voltou"
wait_healthy_slow keycloak || fail "emissor: o Keycloak não voltou saudável"
kc_login ensaio-admin "$ensaio_secret" || fail "emissor: o admin de ensaio não voltou"
aplicar 1 "com o admin temporário"
grep -qx 'DERIVA master.temporaryAdmin' "$WORK/aplicar" ||
    fail "aplicar: não acusou o admin temporário"
kcadm delete "users/$(kcadm get users -r master -q username=ensaio --fields id |
    python3 -I -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])')" -r master ||
    fail "emissor: não apagou o admin temporário"
aplicar 0 "sem o admin temporário"
# Para provar, abaixo, que o Keycloak não acredita no IP que o cliente diz ter.
kcadm update realms/arven -s eventsEnabled=true || fail "emissor: não ligou os eventos"

expect "discovery do emissor" 200 -D "$WORK/headers" "$ISSUER/.well-known/openid-configuration"
[ "$(grep -ci '^strict-transport-security:' "$WORK/headers")" = 1 ] ||
    fail "emissor: o HSTS não aparece exatamente uma vez"
cp "$WORK/body" "$WORK/discovery"
reason=$(python3 -I - "$WORK/discovery" "$ISSUER" 2>&1 <<'EOF'
import json
import sys

document = json.load(open(sys.argv[1]))
issuer = sys.argv[2]
if document["issuer"] != issuer:
    print("issuer", document["issuer"])
for name in ("authorization_endpoint", "token_endpoint", "jwks_uri", "end_session_endpoint"):
    if not str(document.get(name, "")).startswith(issuer + "/"):
        print(name, document.get(name))
EOF
)
[ -z "$reason" ] || fail "emissor: discovery fora do endereço público: $reason"

# O que o proxy não publica tem de ser recusado por ele mesmo, sem chegar ao Keycloak.
for path in /admin /admin/ /admin/realms/arven /admin/master/console/ /realms/master \
    /realms/master/.well-known/openid-configuration /realms/master/protocol/openid-connect/token \
    /health /health/ready /metrics / /realms/arven \
    /realms/arven/clients-registrations/openid-connect \
    /realms/arven/clients-managements/register-node /realms/arven/authz/protection/resource_set \
    /realms/arven/broker/x/endpoint /realms/arven/protocol/saml \
    /realms/arven/protocol/openid-connect/registrations \
    /realms/arven/protocol/openid-connect/token/introspect //admin '/realms//master' \
    /realms/arven/protocol/openid-connect/userinfo /resources/master/account/en \
    '/realms/arven/account/../../master' '/realms/arven/account/%2e%2e/%2e%2e/master' \
    '/realms/arven/account/..%2f..%2f..%2fadmin/master/console/' \
    '/admin/realms/master/users/..%2f..%2f..%2f..%2frealms%2farven%2faccount' \
    '/realms/arven/account/%252e%252e/x' '/realms/arven;x=y/account' \
    '/resources/..%2fadmin' "/realms/arven/$PATHMARK"; do
    expect "emissor fora da lista: $path" 404 "$AUTH$path"
    grep -q '<center>nginx</center>' "$WORK/body" ||
        fail "emissor fora da lista: $path não foi recusado pelo proxy"
done

# Cada rota publicada chega ao Keycloak. O `..` literal só dá certo se o `proxy_pass` leva o
# caminho: sem ele o Keycloak recebe o `..` cru e recusa.
expect "caminho normalizado" 200 "$ISSUER/login-actions/../account/"
expect "chaves do emissor" 200 "$ISSUER/protocol/openid-connect/certs"
grep -q '"keys"' "$WORK/body" || fail "emissor: certs sem chaves"
# O status de cada uma, sem parâmetros, separa a resposta certa do 404 do próprio Keycloak.
expect "rota publicada: logout" 200 "$ISSUER/protocol/openid-connect/logout"
expect "rota publicada: logout/" 400 "$ISSUER/protocol/openid-connect/logout/logout-confirm"
expect "rota publicada: iframe da sessão" 200 \
    "$ISSUER/protocol/openid-connect/login-status-iframe.html"
expect "rota publicada: 3p-cookies" 200 "$ISSUER/protocol/openid-connect/3p-cookies/step1.html"

expect "minha conta" 200 "$ISSUER/account/"
asset=$(grep -oE '/resources/[A-Za-z0-9._/-]+\.js' "$WORK/body" | head -n1)
[ -n "$asset" ] || fail "emissor: a página minha conta não cita um script"
expect "script da minha conta" 200 "$AUTH${asset:-/resources/sem-script}"

# Um login pela rede `web`, como um navegador, com um X-Forwarded-For forjado.
cat >"$WORK/entrar.py" <<'EOF'
import base64
import hashlib
import html
import http.client
import os
import re
import secrets
import socket
import ssl
from urllib.parse import urlencode, urlsplit

HOST = "auth.arvenhub.com"
context = ssl.create_default_context(cafile="/teste/ca.pem")
jar = {}


class Connection(http.client.HTTPSConnection):
    def connect(self):
        raw = socket.create_connection(("proxy", 443), 5)
        self.sock = context.wrap_socket(raw, server_hostname=self.host)


def request(method, url, body=None, headers=None):
    parts = urlsplit(url)
    connection = Connection(HOST, context=context, timeout=30)
    head = {
        "Cookie": "; ".join(f"{name}={value}" for name, value in jar.items()),
        "X-Forwarded-For": "198.51.100.77",
        "X-Forwarded-Host": "outro.invalid",
        "Forwarded": "for=198.51.100.78;host=outro.invalid",
        **(headers or {}),
    }
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    connection.request(method, path, body=body, headers=head)
    response = connection.getresponse()
    data = response.read().decode("utf-8", "replace")
    for value in response.headers.get_all("Set-Cookie") or []:
        name, _, rest = value.partition("=")
        jar[name] = rest.split(";")[0]
    return response.status, response.headers, data


user = os.environ["PESSOA"]
base = f"https://{HOST}/realms/arven"
verifier = secrets.token_urlsafe(48)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
client = {"client_id": "account-console", "redirect_uri": f"{base}/account/"}
query = urlencode(
    {
        **client,
        "response_type": "code",
        "scope": "openid",
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
    }
)
_, _, page = request("GET", f"{base}/protocol/openid-connect/auth?{query}")
form = {"Content-Type": "application/x-www-form-urlencoded"}
for password in (f"{user}-senha", os.environ["SENHA"]):
    action = html.unescape(re.search(r'action="([^"]+)"', page).group(1))
    status, headers, page = request(
        "POST", action, urlencode({"username": user, "password": password}), form
    )
    print("senha", status)
code = re.search(r"code=([^&#]+)", headers["Location"]).group(1)
body = urlencode(
    {**client, "grant_type": "authorization_code", "code": code, "code_verifier": verifier}
)
status, _, answer = request("POST", f"{base}/protocol/openid-connect/token", body, form)
print("token", status)
token = re.search(r'"access_token":"([^"]+)"', answer).group(1)
status, _, _ = request(
    "GET",
    f"{base}/account/credentials",
    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
)
print("credenciais", status)
EOF
chmod 0644 "$WORK/entrar.py"
docker cp "$WORK/entrar.py" "$PROJECT-cliente-1:/tmp/entrar.py" || fail "emissor: não copiou o login"
got=$(docker exec -e PESSOA="$MARK-usuario@arvenhub.com" -e SENHA="$person_password" "$PROJECT-cliente-1" \
    python /tmp/entrar.py 2>&1 | tr '\n' ' ')
[ "$got" = "senha 200 senha 302 token 200 credenciais 200 " ] ||
    fail "emissor: o login pelo proxy deu '${got//$MARK/marca}'"

# Um login errado direto no Keycloak, sem passar pelo proxy: ele não pode acreditar no cabeçalho.
ensaio ip -e PESSOA="$MARK-usuario@arvenhub.com"
direct_address=$(docker inspect -f "{{(index .NetworkSettings.Networks \"${PROJECT}_auth\").IPAddress}}" \
    "$PROJECT-ensaio")
[ -n "$direct_address" ] || fail "emissor: não achou o endereço do ensaio na rede auth"

# O que o Keycloak gravou dos logins: prova que as senhas erradas aconteceram e de que endereços
# ele soube (o fixo do proxy e, no pedido direto, o do contêiner do ensaio na rede `auth`).
kcadm get events -r arven >"$WORK/eventos" || fail "emissor: não leu os eventos"
grep -q '"LOGIN_ERROR"' "$WORK/eventos" || fail "emissor: o login errado não virou evento"
addresses_seen=$(grep -oE '"ipAddress" *: *"[^"]*"' "$WORK/eventos" | grep -oE '[0-9.:a-f]+"$' |
    tr -d '"' | sort -u | tr '\n' ' ')
expected=$(printf '%s\n' "$direct_address" "$FIXED_IP" | sort -u | tr '\n' ' ')
[ "$addresses_seen" = "$expected" ] ||
    fail "emissor: os eventos guardam '$addresses_seen', esperava '$expected'"

expect "login do portal no emissor" 302 "$URL/login"
case ${redirect:-} in
"$ISSUER/protocol/openid-connect/auth?"*) ;;
*) fail "login do portal: não manda ao emissor (foi para '${redirect%%\?*}')" ;;
esac

# O console, pelo endereço que o dono alcança por túnel SSH.
console=$(curl -s -m 20 "http://$KC_NET_IP:8080/admin/master/console/")
for name in serverBaseUrl adminBaseUrl authServerUrl; do
    grep -qF "\"$name\": \"http://localhost:8081\"" <<<"$console" ||
        fail "console: $name não aponta para localhost:8081"
done
curl -s -m 20 "http://$KC_NET_IP:8080/realms/master/.well-known/openid-configuration" |
    grep -qF '"issuer":"http://localhost:8081/realms/master"' ||
    fail "console: o realm master não usa o endereço local"
curl -s -m 20 -G "http://$KC_NET_IP:8080/realms/master/protocol/openid-connect/auth" \
    -d client_id=security-admin-console --data-urlencode \
    'redirect_uri=http://localhost:8081/admin/master/console/' -d response_type=code -d scope=openid \
    -d code_challenge=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM -d code_challenge_method=S256 |
    grep -qF 'action="http://localhost:8081/realms/master/login-actions/authenticate' ||
    fail "console: o login do master não posta no endereço local"
# A pasta `data` gravável: sem ela cada subida espera ~30 s pelo log de transações.
dc logs keycloak >"$WORK/kc.log" 2>&1
grep -q 'started in' "$WORK/kc.log" || fail "emissor: controle, o log não mostra a subida"
! grep -q 'ARJUNA048006' "$WORK/kc.log" || fail "emissor: o Keycloak não grava o log de transações"
! grep -qi 'jgroups' "$WORK/kc.log" || fail "emissor: o Keycloak subiu em modo de cluster"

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

# O banco do emissor é separado do portal: nenhum dos papéis entra no do outro.
# as_role <papel> <banco>
as_role() { dc exec -T db psql -h 127.0.0.1 -U "$1" -d "$2" -tAc 'SELECT 1' 2>&1; }
for pair in "portal_app portal" "keycloak keycloak"; do
    read -r role database <<<"$pair"
    [ "$(as_role "$role" "$database")" = 1 ] || fail "banco: controle, $role não entra em $database"
done
for pair in "portal_app keycloak" "portal_owner keycloak" "keycloak portal" "keycloak postgres" \
    "keycloak template1"; do
    read -r role database <<<"$pair"
    case $(as_role "$role" "$database") in
    *'permission denied for database'*) ;;
    *) fail "banco: $role não foi recusado em $database" ;;
    esac
done
attributes=$(admin "SELECT rolsuper || ' ' || rolcreaterole || ' ' || rolcreatedb || ' ' || rolreplication || ' ' || rolbypassrls || ' ' || rolconnlimit FROM pg_roles WHERE rolname = 'keycloak'")
[ "$attributes" = "false false false false false 30" ] || fail "banco: keycloak tem '$attributes'"

# --- gateway --------------------------------------------------------------------------------------

GCURL=(curl -s -m 30 --cacert "$WORK/ca.pem" --resolve "$BACKUP_HOST:443:127.0.0.1" --path-as-is)
OBJECTS=https://$BACKUP_HOST/arca/v1/objects
hashes=()

account() { printf '018f4a2b-7c1d-7abc-8def-%012x' "$1"; }

# mint <conta> <backup:rw|backup:ro> <cota em bytes> [alheia]: o token sai do `Issuer` do portal,
# com a chave dele ou, com `alheia`, com o mesmo `kid` e outra chave.
mint() {
    dc exec -T -e ACC="$1" -e SCOPE="$2" -e QUOTA="$3" -e OTHER="${4:-}" portal-token \
        python manage.py shell -c '
import dataclasses, os, time, uuid
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from apps.entitlements.issuer import Scope
from apps.entitlements.keys import get_issuer
issuer = get_issuer()
if os.environ["OTHER"]:
    issuer = dataclasses.replace(issuer, private_key=Ed25519PrivateKey.generate())
env = os.environ
print(issuer.issue(uuid.UUID(env["ACC"]), Scope(env["SCOPE"]), int(env["QUOTA"]), int(time.time())))
' | tail -n1
}

# token <variável> <argumentos do mint>
token() {
    local variable=$1 value
    shift
    value=$(mint "$@") || fail "token: o portal não assinou ($variable)"
    keep "token $variable" "${value:-sem-token-$variable}"
    printf -v "$variable" 'Authorization: Bearer %s' "$value"
}

# envelope <arquivo> <bytes>: o que o gateway aceita (cabeçalho do arca e corpo aleatório).
envelope() {
    { printf 'ARCA\000\001\001\001\000\000\000\001'; head -c $(($2 - 12)) /dev/urandom; } >"$1"
}
# blob <arquivo>: a URL do objeto, cujo id é o SHA-256 do conteúdo.
blob() {
    local hash
    hash=$(sha256sum "$1" | cut -d' ' -f1)
    printf '%s/blob/%s' "$OBJECTS" "$hash"
}
# object <nome> <bytes>: cria o arquivo e guarda o hash, que não pode ir para log algum.
object() {
    envelope "$WORK/$1" "$2"
    hashes+=("$(sha256sum "$WORK/$1" | cut -d' ' -f1)")
}

# gexpect <nome> <status> <argumentos do curl...>: corpo em $WORK/body, cabeçalhos em $WORK/headers.
gexpect() {
    local name=$1 want=$2 got
    shift 2
    : >"$WORK/body"
    : >"$WORK/headers"
    got=$("${GCURL[@]}" -o "$WORK/body" -D "$WORK/headers" -w '%{http_code}' "$@")
    [ "$got" = "$want" ] || fail "$name: esperava $want, veio $got"
    grep -qi "^strict-transport-security: $HSTS" "$WORK/headers" || fail "$name: sem HSTS"
}
# put <arquivo> <cabeçalho de autorização>: sem `Expect`, como o app.
put() { gexpect "$1" "$2" -m 300 -H 'Expect:' -H "$3" -T "$WORK/$4" "$(blob "$WORK/$4")"; }

object pequeno 600
object outro 8000
# Cabe sozinho na cota de A (o gateway cobra em blocos de 4 KiB), mas não somado ao `pequeno`.
object mais 700
object teto $((256 * 1024 * 1024 + 1024))
cp "$WORK/teto" "$WORK/acima"
printf 'x' >>"$WORK/acima"
object recusado $((32 * 1024 * 1024))

# Conta A: cota de um objeto pequeno e nada mais. B: cabe o teto. C: estoura o limite de pedidos.
token a "$(account 1)" backup:rw 4096
token a_ro "$(account 1)" backup:ro 0
token b "$(account 2)" backup:rw $((300 * 1024 * 1024))
token c "$(account 3)" backup:rw $((64 * 1024 * 1024))
token alheio "$(account 1)" backup:rw 4096 alheia

# O proxy só acha o gateway depois de uma consulta ao DNS.
for _ in $(seq 20); do
    got=$("${GCURL[@]}" -o /dev/null -w '%{http_code}' -H "$a" "$OBJECTS?kind=blob")
    [ "$got" = 200 ] && break
    sleep 1
done

gexpect "sem token" 401 "$OBJECTS?kind=blob"
gexpect "token de outra chave" 401 -H "$alheio" "$OBJECTS?kind=blob"
put "envio" 204 "$a" pequeno
gexpect "leitura" 200 -H "$a" "$(blob "$WORK/pequeno")"
cmp -s "$WORK/body" "$WORK/pequeno" || fail "leitura: os bytes não são os enviados"
put "só leitura tenta gravar" 403 "$a_ro" pequeno
put "acima da cota" 507 "$a" outro
put "cota já usada" 507 "$a" mais
put "objeto no teto" 204 "$b" teto
gexpect "leitura do teto" 200 -m 300 -H "$b" "$(blob "$WORK/teto")"
cmp -s "$WORK/body" "$WORK/teto" || fail "leitura do teto: os bytes não são os enviados"
gexpect "um byte acima do teto" 413 -m 300 -H 'Expect:' -H "$b" -T "$WORK/acima" \
    "$OBJECTS/blob/$(sha256sum "$WORK/acima" | cut -d' ' -f1)"
gexpect "caminho fora do contrato" 404 "https://$BACKUP_HOST/$PATHMARK"

# Recusas com o corpo ainda sendo enviado: o gateway descarta o corpo destas e responde.
put "cota, com corpo grande" 507 "$a" recusado
# Cinco vezes: sem o descarte o `403` ainda chega de vez em quando.
for n in 1 2 3 4 5; do put "só leitura, com corpo grande ($n)" 403 "$a_ro" recusado; done

# Deste ele não descarta; o `401` tem chegado, mas depende de tempo (ADR 0016).
put "token de outra chave, com corpo grande" 401 "$alheio" recusado

# Limite de 120 pedidos por conta em 60 s.
urls=()
for _ in $(seq 125); do urls+=("$OBJECTS?kind=blob" -o /dev/null); done
"${GCURL[@]}" --parallel --parallel-max 4 -H "$c" -w '%{http_code} %header{retry-after}\n' \
    "${urls[@]}" >"$WORK/conta"
echo "limite da conta: $(cut -d' ' -f1 "$WORK/conta" | sort | uniq -c | tr '\n' ' ')"
grep -qE '^200' "$WORK/conta" || fail "limite da conta: nenhum pedido passou"
grep -qE '^429 [0-9]+' "$WORK/conta" || fail "limite da conta: nenhum 429 com Retry-After"
put "limite da conta, com corpo grande" 429 "$c" recusado

# Um contêiner novo: o volume guarda o que a conta já usou. O log do antigo some com ele.
dc logs --no-color gateway >"$WORK/logs-gateway-antes" 2>&1
dc up -d --force-recreate gateway >/dev/null || fail "gateway: não recriou"
for _ in $(seq 30); do
    got=$("${GCURL[@]}" -o /dev/null -w '%{http_code}' -H "$a" "$(blob "$WORK/pequeno")")
    [ "$got" = 200 ] && break
    sleep 1
done
gexpect "depois de recriar: leitura" 200 -H "$a" "$(blob "$WORK/pequeno")"
cmp -s "$WORK/body" "$WORK/pequeno" || fail "depois de recriar: os bytes mudaram"
put "depois de recriar: a cota já usada" 507 "$a" mais

# --- de ponta a ponta: login no portal, consentimento, token e backup --------------------------

account_id=$(admin "SELECT id FROM accounts_account WHERE email = 'nova@arvenhub.com'")
[ -n "$account_id" ] || fail "ponta a ponta: a conta do login não apareceu no portal"
dc exec -T portal-login python manage.py backup_subscription grant "${account_id:-sem-conta}" \
    --until "$(date -d '+30 days' +%F)" --quota-gib 1 >/dev/null ||
    fail "ponta a ponta: não liberou a assinatura"
anchor_token=""
ensaio conectar
if [ -n "$anchor_token" ]; then
    keep "token do login de ponta a ponta" "$anchor_token"
    object conectado $((8 * 1024 * 1024))
    put "ponta a ponta: envio" 204 "Authorization: Bearer $anchor_token" conectado
    gexpect "ponta a ponta: leitura" 200 -H "Authorization: Bearer $anchor_token" \
        "$(blob "$WORK/conectado")"
    cmp -s "$WORK/body" "$WORK/conectado" || fail "ponta a ponta: os bytes não são os enviados"
else
    fail "ponta a ponta: não houve token"
fi

# --- exclusão de uma conta, com o gateway no ar e um envio no meio ---------------------------------

acc=$(account 4)
token p "$acc" backup:rw $((1024 * 1024))
object antes 700
object em_voo 900
object depois 800
put "purge: envio antes" 204 "$p" antes

volume=$(docker volume inspect -f '{{.Mountpoint}}' "${PROJECT}_gateway-state" 2>/dev/null)
# locks <padrão>: as linhas do /proc/locks sobre os arquivos de trava das contas.
locks() {
    local inode
    # O `true`: com `pipefail`, a última conta sem trava derrubaria o resultado das outras.
    {
        for inode in $(sudo find "${volume:-/nao-ha}" -name 'acct-*' -printf '%i\n' 2>/dev/null); do
            grep -E ":$inode " /proc/locks
        done
        true
    } | grep -E -- "$1"
}
# wait_for <segundos> <comando...>
wait_for() {
    local limit=$1
    shift
    for _ in $(seq "$limit"); do
        "$@" >/dev/null && return 0
        sleep 1
    done
    return 1
}

mkfifo "$WORK/confirma"
timeout -k 5 200 docker compose run -T --name "$PROJECT-purge" purge "$acc" \
    <"$WORK/confirma" >"$WORK/purge" 2>&1 &
purge_pid=$!
exec 4>"$WORK/confirma"
wait_for 60 grep -q 'type the account id' "$WORK/purge" || fail "purge: não pediu a confirmação"
docker pause "$GARAGE" >/dev/null || fail "purge: não pausou o Garage"
"${GCURL[@]}" -m 150 -o /dev/null -w '%{http_code}' -H 'Expect:' -H "$p" -T "$WORK/em_voo" \
    "$(blob "$WORK/em_voo")" >"$WORK/em_voo.status" &
put_pid=$!
# O envio segura a trava compartilhada enquanto o S3 não responde.
wait_for 30 locks 'FLOCK +ADVISORY +READ' || fail "purge: o envio em voo não segurou a trava"
# Num subshell: se o purge já saiu, o SIGPIPE mata só ele.
(echo "$acc" >&4) 2>/dev/null
exec 4>&-
wait_for 30 locks '-> +FLOCK +ADVISORY +WRITE' || fail "purge: não ficou esperando a trava do envio"
put "purge: envio novo durante a espera" 410 "$p" depois
docker unpause "$GARAGE" >/dev/null || fail "purge: não despausou o Garage"
wait "$put_pid"
got=$(cat "$WORK/em_voo.status")
[ "$got" = 204 ] || fail "purge: o envio em voo terminou com $got, não 204"
wait "$purge_pid"
status=$?
[ "$status" = 0 ] || {
    cat "$WORK/purge"
    fail "purge: saiu com $status"
}
grep -q ' deleted=2 ' "$WORK/purge" ||
    fail "purge: esperava deleted=2, veio '$(grep -o 'scanned=.*' "$WORK/purge")'"
gexpect "depois do purge: o de antes" 404 -H "$p" "$(blob "$WORK/antes")"
gexpect "depois do purge: o em voo" 404 -H "$p" "$(blob "$WORK/em_voo")"
put "conta excluída, com corpo grande" 410 "$p" recusado

# O purge não entra na lista de serviços, então as travas do contêiner dele vêm aqui.
got=$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}} {{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}} {{range .Mounts}}{{.Name}}{{end}}' \
    "$PROJECT-purge" 2>/dev/null)
want="true [ALL] [no-new-privileges:true] ${PROJECT}_s3 ${PROJECT}_gateway-state"
[ "$got" = "$want" ] || fail "purge: contêiner '$got', esperava '$want'"
docker rm -f "$PROJECT-purge" >/dev/null 2>&1

# --- um balde de falhas por cliente ----------------------------------------------------------------

cat >"$WORK/gateway.py" <<'EOF'
import http.client
import socket
import ssl
import sys

context = ssl.create_default_context(cafile="/teste/ca.pem")


class Connection(http.client.HTTPSConnection):
    def connect(self):
        raw = socket.create_connection(("proxy", 443), 5)
        self.sock = context.wrap_socket(raw, server_hostname=self.host)


# Uso: <quantos>. Cada pedido vai sem token e com um X-Forwarded-For forjado diferente.
for number in range(int(sys.argv[1])):
    connection = Connection("backup.arvenhub.com", context=context, timeout=15)
    connection.request("GET", "/arca/v1/objects?kind=blob",
                       headers={"X-Forwarded-For": f"198.51.100.{number + 10}"})
    print(connection.getresponse().status)
    connection.close()
EOF
chmod 0644 "$WORK/gateway.py"
for client in "$PROJECT-cliente-1" "$PROJECT-cliente-2"; do
    docker cp "$WORK/gateway.py" "$client:/tmp/gateway.py" || fail "baldes: não copiou para $client"
done
first=$(docker exec "$PROJECT-cliente-1" python /tmp/gateway.py 25 | sort | uniq -c | tr -s ' \n' ' ')
# 20 falhas em 60 s bloqueiam o IP; um X-Forwarded-For forjado não abre um balde novo.
echo "falhas do cliente 1: $first"
case $first in
*' 429 '*) ;;
*) fail "baldes: o cliente 1 não foi bloqueado ($first)" ;;
esac
second=$(docker exec "$PROJECT-cliente-2" python /tmp/gateway.py 1)
[ "$second" = 401 ] || fail "baldes: o cliente 2 pagou pelas falhas do 1 (veio '$second')"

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
    gateway) want=$(sorted "${PROJECT}_gateway-state") ;;
    # Só no ensaio: a CA que o Keycloak aceita no SMTP.
    keycloak) want=$(sorted "$WORK/ca.pem") ;;
    *) want="" ;;
    esac
    got=$(mounts "$service")
    [ "$got" = "$want" ] || fail "montagens: $service tem '$got', esperava '$want'"
    # O conjunto exato de redes: uma a mais abre um caminho que as sondas abaixo não veriam.
    case $service in
    db) want=$(sorted db-auth db-login db-token) ;;
    keycloak) want=$(sorted auth db-auth mail) ;;
    migrate) want=$(sorted db-login) ;;
    portal-login) want=$(sorted db-login web) ;;
    portal-token) want=$(sorted db-token token) ;;
    proxy) want=$(sorted auth backup token web) ;;
    gateway) want=$(sorted backup s3) ;;
    *) want="(serviço sem redes declaradas no teste)" ;;
    esac
    got=$(inspect "$service" '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' |
        grep . | sed "s/^${PROJECT}_//" | LC_ALL=C sort | tr '\n' ' ')
    [ "$got" = "$want" ] || fail "redes: $service está em '$got', esperava '$want'"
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
    db.env:KEYCLOAK_DB_PASSWORD | keycloak.env:*DB_PASSWORD) want="db keycloak " ;;
    portal-*.env:*SECRET_KEY) want="portal-login portal-token " ;;
    migrate.env:*SECRET*) want="migrate " ;;
    # O mesmo valor no cliente `portal`; o serviço que o grava não fica no ar.
    portal-login.env:*OIDC* | keycloak-realm.env:*OIDC*) want="portal-login " ;;
    portal-token.env:*OIDC*) want="portal-token " ;;
    gateway.env:*) want="gateway " ;;
    # A credencial que apaga só existe no contêiner do purge, que não é um serviço no ar.
    purge.env:*) want="" ;;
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

for network in backup token db-login db-token auth db-auth; do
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

keycloak_auth=$(address keycloak auth)
[ "$keycloak_auth" = "$KC_NET_IP" ] || fail "redes: o Keycloak está em '$keycloak_auth'"
dc exec -T proxy nc -z -w 3 "$KC_NET_IP" 8080 || fail "redes: controle, o proxy não alcança o emissor"
for port in 8080 9000; do
    reach portal-login "$KC_NET_IP" "$port" && fail "redes: o login alcança o Keycloak na $port"
done

gateway_backup=$(address gateway backup)
garage_s3=$(docker inspect -f "{{with index .NetworkSettings.Networks \"${PROJECT}_s3\"}}{{.IPAddress}}{{end}}" "$GARAGE")
if [ -n "$gateway_backup" ] && [ -n "$garage_s3" ]; then
    dc exec -T proxy nc -z -w 3 "$gateway_backup" 8443 ||
        fail "redes: controle, o proxy não alcança o gateway"
    dc exec -T proxy nc -z -w 3 "$garage_s3" 3900 && fail "redes: o proxy alcança o S3"
    reach portal-login "$gateway_backup" 8443 && fail "redes: o login alcança o gateway"
    reach portal-login "$garage_s3" 3900 && fail "redes: o login alcança o S3"
else
    fail "redes: o gateway não está nas redes do desenho"
fi

# --- configuração do nginx ------------------------------------------------------------------------

dc exec -T proxy nginx -T >"$WORK/nginx" 2>/dev/null || fail "nginx: não mostrou a configuração"
# lines <quantas> <trecho exato, sem o recuo>
lines() {
    local got
    got=$(sed 's/^[[:space:]]*//' "$WORK/nginx" | grep -cxF -- "$2")
    [ "$got" = "$1" ] || fail "nginx: '$2' aparece $got vezes, esperava $1"
}
lines 4 'keepalive 0;'
lines 1 'error_log stderr warn;'
lines 1 'error_log stderr emerg;'
lines 2 'proxy_set_header X-Forwarded-For $remote_addr;'
lines 1 'proxy_set_header X-Forwarded-For 192.0.2.1;'
lines 1 'limit_req_zone $limit_auth zone=auth:10m rate=60r/m;'
lines 1 'limit_req zone=auth burst=30 nodelay;'
# Nada do envio passa pelo disco do proxy, e sobra folga no teto de 64 conexões do gateway.
lines 1 'proxy_request_buffering off;'
lines 2 'proxy_max_temp_file_size 0;'
lines 1 'limit_conn gateway 60;'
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
# No emissor só os formulários são limitados: o portal inteiro sai de um endereço só.
portal_url=$URL
URL=$ISSUER
burst "formulário do emissor" 60 /login-actions/authenticate
limited "formulário do emissor" 400
burst "discovery do emissor" 60 /.well-known/openid-configuration
passed=$(grep -c '^200 ' "$WORK/burst")
[ "$passed" = 60 ] || fail "rajada discovery: $passed de 60 passaram; o proxy não limita esta rota"
URL=$portal_url

# --- logs -----------------------------------------------------------------------------------------

sleep 1
dc logs --no-color >"$WORK/logs" 2>&1
cat "$WORK/logs-gateway-antes" >>"$WORK/logs"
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
grep -qE ' PUT /arca/v1/objects/blob 204 ' "$WORK/logs-proxy" ||
    fail "logs: o proxy não registrou o envio pelo rótulo"
[ "$(grep -c 'arca-gateway: listening on' "$WORK/logs")" -ge 2 ] ||
    fail "logs: falta o gateway de antes ou o de depois da recriação"
[ "${#hashes[@]}" -ge 5 ] || fail "logs: faltam os hashes a procurar"
for hash in "${hashes[@]}"; do
    grep -qF "$hash" "$WORK/logs" && fail "logs: o hash de um objeto apareceu"
done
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
[ -f "$INSIDE/keycloak.env" ] || fail "preparar.sh: não gerou keycloak.env"
[ -f "$INSIDE/keycloak-realm.env" ] || fail "preparar.sh: não gerou keycloak-realm.env"
for file in "$INSIDE"/*.env "$INSIDE/chave.pem" "$INSIDE/tls/key.pem" "$HERE/secrets/qualquer"; do
    git -C "$REPO" check-ignore -q "$file" || fail "git: ${file#"$HERE"/} não é ignorado"
done

# --- parada ---------------------------------------------------------------------------------------

timeout -k 5 120 docker compose stop >/dev/null || fail "parada: o stop não voltou"
for service in "${services[@]}"; do
    code=$(inspect "$service" '{{.State.ExitCode}}')
    # A imagem do gateway para com `SIGKILL`: ele não trata sinais (runbook do arca).
    want=0
    [ "$service" = gateway ] && want=137
    # O Java do Keycloak sai com 128 + SIGTERM numa parada ordenada.
    [ "$service" = keycloak ] && want=143
    [ "$code" = "$want" ] || fail "parada: $service saiu com $code, não $want"
done
printf '%s\n' "${services[@]}" | grep -qx gateway || fail "compose: não há o serviço gateway"

if [ "${#failures[@]}" -gt 0 ]; then
    echo "=== ${#failures[@]} falha(s) ==="
    printf 'FALHOU: %s\n' "${failures[@]}"
    exit 1
fi
echo "=== conjunto aprovado ==="

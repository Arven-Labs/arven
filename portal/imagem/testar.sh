#!/usr/bin/env bash
# Teste da imagem do portal (ADR 0016, fatias 1 e 2a). Uso: testar.sh <imagem>
# Sobe um PostgreSQL descartável e os dois processos do portal (o do login, pelo comando padrão e
# sem a chave; o do token, com ela), com chave e segredos gerados a cada rodada, e junta todas as
# falhas antes de sair. Saída 1: a imagem falhou. Saída 2: a preparação falhou.
set -u -o pipefail

IMAGE=${1:?uso: testar.sh <imagem>}
# O mesmo digest do portal.yml.
POSTGRES='postgres:17.11@sha256:ff87138949ad9a46f32ff23bd6852b52ce024a13dffe9b4087be98292cdd3b4f'
SUFFIX=$$
NET=portal-teste-$SUFFIX
DB=portal-db-$SUFFIX
APP=portal-login-$SUFFIX
TOKEN=portal-token-$SUFFIX
NOKEY=portal-semchave-$SUFFIX
BASE=http://127.0.0.1:8000
TOKEN_BASE=http://127.0.0.1:8001
TOKEN_CMD=(gunicorn --config gunicorn.conf.py config.wsgi_token)
# Vai na query e no `Referer`: onde o `code` e o `state` viajam.
MARK=valormarca7f3a9c
WORK=$(mktemp -d)
failures=()

fail() {
    failures+=("$1")
    echo "FALHOU: $1"
}

abort() {
    echo "ABORTOU na preparação: $1"
    exit 2
}

cleanup() {
    docker rm -f "$APP" "$TOKEN" "$NOKEY" "$DB" >/dev/null 2>&1
    docker network rm "$NET" >/dev/null 2>&1
    rm -rf "$WORK"
}
trap cleanup EXIT

openssl genpkey -algorithm ed25519 -out "$WORK/chave" 2>/dev/null || abort "gerar a chave"
# Legível pelo usuário do contêiner; o portal só recusa escrita por grupo ou outros.
chmod 0444 "$WORK/chave" || abort "permissão da chave"
db_password=$(openssl rand -hex 16) || abort "gerar a senha"
cat >"$WORK/env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$(openssl rand -hex 32)
ARVEN_PORTAL_DB_NAME=portal
ARVEN_PORTAL_DB_USER=portal
ARVEN_PORTAL_DB_PASSWORD=$db_password
ARVEN_PORTAL_DB_HOST=$DB
ARVEN_PORTAL_DB_PORT=5432
ARVEN_PORTAL_ALLOWED_HOSTS=conta.invalid
ARVEN_PORTAL_ORIGIN=https://conta.invalid
ARVEN_PORTAL_OIDC_ISSUER=https://idp.invalid/realms/arven
ARVEN_PORTAL_OIDC_CLIENT_ID=portal
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(openssl rand -hex 16)
ARVEN_PORTAL_BEHIND_TLS_PROXY=1
EOF
# Tudo o que é da assinatura vai só para o processo do token.
KEY_ARGS=(
    -e ARVEN_PORTAL_SIGNING_KEY_FILE=/run/secrets/chave -v "$WORK/chave:/run/secrets/chave:ro"
    -e ARVEN_PORTAL_KID=teste -e ARVEN_PORTAL_ISS=https://conta.invalid
    -e ARVEN_PORTAL_AUD=https://backup.invalid
)

docker network create "$NET" >/dev/null || abort "criar a rede"
docker run -d --name "$DB" --network "$NET" -e POSTGRES_USER=portal \
    -e POSTGRES_PASSWORD="$db_password" -e POSTGRES_DB=portal "$POSTGRES" >/dev/null ||
    abort "subir o PostgreSQL"
ready=0
for _ in $(seq 60); do
    # Por TCP: o servidor temporário da inicialização só escuta no socket.
    if docker exec "$DB" pg_isready -h 127.0.0.1 -U portal >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
[ "$ready" = 1 ] || abort "o PostgreSQL não ficou pronto"

# Sem a chave: os comandos não assinam nada (ADR 0016, item 2).
RUN_ONCE=(docker run --rm --network "$NET" --env-file "$WORK/env" "$IMAGE")
timeout -k 5 120 "${RUN_ONCE[@]}" python manage.py migrate --noinput ||
    fail "migrate: não rodou na imagem"
timeout -k 5 60 "${RUN_ONCE[@]}" python manage.py backup_subscription --help >/dev/null ||
    fail "fusos: backup_subscription não carrega"

docker run -d --name "$APP" --network "$NET" -p 127.0.0.1:8000:8000 --env-file "$WORK/env" \
    "$IMAGE" >/dev/null || fail "subida: o processo do login não iniciou"
docker run -d --name "$TOKEN" --network "$NET" -p 127.0.0.1:8001:8000 --env-file "$WORK/env" \
    "${KEY_ARGS[@]}" "$IMAGE" "${TOKEN_CMD[@]}" >/dev/null ||
    fail "subida: o processo do token não iniciou"
for url in "$BASE" "$TOKEN_BASE"; do
    for _ in $(seq 30); do
        curl -s -o /dev/null -m 2 "$url/" && break
        sleep 1
    done
done

PROXY=(-H 'Host: conta.invalid' -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 203.0.113.7')

# expect <nome> <status> <argumentos do curl...>: o corpo fica em $WORK/body.
expect() {
    local name=$1 want=$2 got
    shift 2
    : >"$WORK/body"
    got=$(curl -s -m 10 -o "$WORK/body" -w '%{http_code} %{redirect_url}' "$@")
    [ "${got%% *}" = "$want" ] || fail "$name: esperava $want, veio ${got%% *}"
    last_redirect=${got#* }
}

expect "página inicial" 302 "${PROXY[@]}" "$BASE/"
case $last_redirect in
*/login) ;;
*) fail "página inicial: não manda para /login (foi para '$last_redirect')" ;;
esac
expect "sem https" 503 -H 'Host: conta.invalid' "$BASE/"
expect "outro Host" 503 -H 'Host: outro.invalid' -H 'X-Forwarded-Proto: https' "$BASE/"

expect "token com grant inválido" 400 "${PROXY[@]}" -d 'grant_type=nada' "$TOKEN_BASE/oauth/token"
grep -q '"error"' "$WORK/body" || fail "token com grant inválido: a resposta não é o JSON de erro"
rows=$(docker exec "$DB" psql -U portal -d portal -tAc 'SELECT count(*) FROM throttle_ratewindow')
[ "${rows:-0}" -ge 1 ] 2>/dev/null || fail "banco: o pedido do token não gravou o contador"

# Cada processo só tem as suas rotas.
expect "token no processo do login" 404 "${PROXY[@]}" -d 'grant_type=nada' "$BASE/oauth/token"
expect "login no processo do token" 404 "${PROXY[@]}" "$TOKEN_BASE/login"

# Cada caminho tem o seu sufixo, para a falha dizer qual pedido vazou.
expect "callback com marca" 400 "${PROXY[@]}" \
    "$BASE/login/callback?code=$MARK-callback&state=$MARK-callback"
expect "authorize com marca" 400 "${PROXY[@]}" \
    "$BASE/oauth/authorize?client_id=x&state=$MARK-authorize"
expect "token com marca na query" 400 "${PROXY[@]}" -d 'grant_type=nada' \
    "$TOKEN_BASE/oauth/token?code=$MARK-token"
expect "rota trocada com marca" 404 "${PROXY[@]}" "$TOKEN_BASE/login/callback?code=$MARK-trocado"
expect "Referer com marca" 302 "${PROXY[@]}" \
    -H "Referer: https://outro.invalid/?code=$MARK-referer" "$BASE/"
# Sem `Origin`, o Django confere o `Referer` e o cita na recusa.
expect "formulário de outro site" 403 "${PROXY[@]}" -X POST \
    -H "Referer: https://outro.invalid/?code=$MARK-csrf" "$BASE/logout"
# Linha sem versão: o servidor a recusa antes do Django e a cita inteira no erro.
malformed=$(timeout 10 bash -c "exec 3<>/dev/tcp/127.0.0.1/8000 && printf 'GET /?code=$MARK-malformado\r\nHost: conta.invalid\r\n\r\n' >&3 && head -n1 <&3")
case $malformed in
*' 400 '*) ;;
*) fail "pedido malformado: esperava 400, veio '$malformed'" ;;
esac

sleep 1
docker logs "$APP" >"$WORK/logs-login" 2>&1
docker logs "$TOKEN" >"$WORK/logs-token" 2>&1
for role in login token; do
    echo "--- logs do $role ---"
    cat "$WORK/logs-$role"
done
echo '--- fim dos logs ---'
cat "$WORK/logs-login" "$WORK/logs-token" >"$WORK/logs"
# Premissa: sem uma linha conhecida, a ausência da marca não diz nada.
grep -q 'login refused' "$WORK/logs-login" || fail "logs: a recusa do callback não apareceu"
grep -q 'invalid request' "$WORK/logs-login" || fail "logs: o pedido malformado não apareceu"
grep -q 'csrf refused' "$WORK/logs-login" || fail "logs: a recusa por CSRF não apareceu"
grep -q 'signing key loaded' "$WORK/logs-token" || fail "chave: o processo do token não a carregou"
leaked=$(grep -o "$MARK-[a-z]*" "$WORK/logs" | sort -u | tr '\n' ' ')
[ -z "$leaked" ] || fail "logs: o valor-marca apareceu: $leaked"
# Quem conecta é o gateway da rede; o outro endereço é o que o proxy informa.
gateway=$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' "$NET")
[ -n "$gateway" ] || abort "ler o gateway da rede"
for address in 203.0.113.7 "$gateway"; do
    grep -qF "$address" "$WORK/logs" && fail "logs: o endereço $address apareceu"
done
grep -qi 'control' "$WORK/logs" && fail "socket de controle: aparece nos logs"

uid=$(docker exec "$APP" stat -c %u /proc/1 2>/dev/null)
[ "$uid" = 10001 ] || fail "usuário: o processo roda como uid '${uid}', não 10001"
docker exec "$APP" test -f /app/manage.py || fail "código: /app/manage.py não existe"
docker exec "$APP" sh -c 'echo x >>/app/manage.py' 2>/dev/null && fail "código: o processo altera /app"
docker exec "$APP" sh -c 'touch /app/novo' 2>/dev/null && fail "código: o processo cria arquivo em /app"
# Controle: o mesmo `find` acha o que o processo pode escrever.
[ "$(docker exec "$APP" find /tmp -maxdepth 0 -writable)" = /tmp ] ||
    fail "código: a busca por escrita não funciona na imagem"
writable=$(docker exec "$APP" find /app /venv -writable -not -type l)
[ -z "$writable" ] || fail "código: o processo pode escrever em: $writable"
sockets=$(docker exec "$APP" sh -c 'find / -xdev -type s 2>/dev/null')
[ -z "$sockets" ] || fail "socket de controle: há socket no contêiner: $sockets"

content=$(docker run --rm --entrypoint sh "$IMAGE" -c 'cd /app && ls -A | LC_ALL=C sort | tr "\n" " "')
[ "$content" = "apps config gunicorn.conf.py manage.py " ] ||
    fail "conteúdo de /app: '$content'"

modules=$(docker run --rm --entrypoint python "$IMAGE" -c '
from importlib.util import find_spec
print(" ".join(m for m in ("django", "gunicorn", "pytest", "pytest_django", "ruff") if find_spec(m)))')
[ "$modules" = "django gunicorn" ] ||
    fail "dependências: esperava só as de execução, achei '$modules'"

for container in "$APP" "$TOKEN"; do
    if docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null | grep -q true; then
        started=$(date +%s)
        docker stop -t 20 "$container" >/dev/null
        seconds=$(($(date +%s) - started))
        code=$(docker inspect -f '{{.State.ExitCode}}' "$container")
        echo "docker stop $container: ${seconds}s, código $code"
        { [ "$code" = 0 ] && [ "$seconds" -lt 15 ]; } ||
            fail "parada: $container, código $code em ${seconds}s"
    else
        fail "parada: $container não estava rodando"
    fi
done

# `-k`: um processo 1 que ignore o SIGTERM repassado deixaria o `docker run` preso para sempre.
timeout -k 5 60 docker run --name "$NOKEY" --network "$NET" --env-file "$WORK/env" "$IMAGE" \
    "${TOKEN_CMD[@]}" >"$WORK/nokey" 2>&1
status=$?
case $status in
0 | 124 | 137) fail "sem chave: o processo do token não saiu sozinho com erro ($status)" ;;
esac
grep -q 'ARVEN_PORTAL_SIGNING_KEY_FILE' "$WORK/nokey" || fail "sem chave: o erro não cita a variável"

# O serviço do token que perca o comando sobe como login, com a chave: tem de recusar.
docker rm -f "$NOKEY" >/dev/null 2>&1
timeout -k 5 60 docker run --name "$NOKEY" --network "$NET" --env-file "$WORK/env" \
    "${KEY_ARGS[@]}" "$IMAGE" >"$WORK/withkey" 2>&1
status=$?
case $status in
0 | 124 | 137) fail "login com a chave: não saiu sozinho com erro ($status)" ;;
esac
grep -q 'ARVEN_PORTAL_SIGNING_KEY_FILE must not be set' "$WORK/withkey" ||
    fail "login com a chave: o erro não cita a recusa"

echo "tamanho da imagem: $(docker image inspect -f '{{.Size}}' "$IMAGE") bytes"
if [ "${#failures[@]}" -gt 0 ]; then
    echo "=== ${#failures[@]} falha(s) ==="
    printf 'FALHOU: %s\n' "${failures[@]}"
    exit 1
fi
echo "=== imagem aprovada ==="

#!/usr/bin/env bash
# Confere o realm que está no banco, que não muda quando o `arven-realm.json` muda (ADR 0016).
#
# Uso, no host, com o conjunto no ar e as mesmas variáveis do `docker compose`:
#   deploy/keycloak/conferir.sh       # com KC_ADMIN e KC_ADMIN_PASSWORD exportadas (ver README)
#   ... conferir.sh coletar <pasta>   # só grava o que o `julgar.py` lê
# A senha vai pelo ambiente, nunca como argumento. Não cria nem apaga administrador.
set -euo pipefail
# A coleta traz o segredo do cliente `portal`.
umask 077

here=$(cd "$(dirname "$0")" && pwd)
: "${KC_ADMIN:?defina KC_ADMIN}" "${KC_ADMIN_PASSWORD:?defina KC_ADMIN_PASSWORD}"
dc() { docker compose -f "$here/../compose.yml" "$@"; }
export KC_CLI_PASSWORD=$KC_ADMIN_PASSWORD
config=/tmp/conferir.config
kcadm() { dc exec -T -e KC_CLI_PASSWORD keycloak /opt/keycloak/bin/kcadm.sh "$@" --config "$config"; }
scratch=""
# O arquivo do `kcadm` guarda o token do administrador: sai também quando uma leitura falha.
# Só a pasta temporária daqui é apagada; a do `coletar` é de quem chamou.
cleanup() {
    dc exec -T keycloak rm -f "$config" >/dev/null 2>&1 || true
    [ -z "${folder:-$scratch}" ] || rm -rf "${folder:-$scratch}"
}
trap cleanup EXIT

collect() {
    local folder=$1
    kcadm config credentials --server http://localhost:8080 --realm master --user "$KC_ADMIN" \
        >/dev/null 2>&1 || {
        echo "conferir: o kcadm não entrou (usuário, senha ou Keycloak parado)"
        exit 2
    }
    # get <arquivo> <caminho>: uma falha do kcadm reprova, em vez de deixar um arquivo vazio.
    get() {
        kcadm get "$2" >"$folder/$1.json" 2>/dev/null || {
            echo "conferir: não deu para ler $2"
            exit 2
        }
    }
    get realm realms/arven
    get clients realms/arven/clients
    get events realms/arven/events/config
    get idps realms/arven/identity-provider/instances
    get actions realms/arven/authentication/required-actions
    get executions 'realms/arven/authentication/flows/arven%20first%20broker%20login/executions'
    get registration realms/arven/authentication/flows/registration/executions
    get policies realms/arven/client-policies/policies
    get profiles realms/arven/client-policies/profiles
}

if [ "${1:-}" = coletar ]; then
    collect "${2:?uso: conferir.sh coletar <pasta>}"
    exit 0
fi

scratch=$(mktemp -d)
collect "$scratch"
python3 -I "$here/julgar.py" "$scratch"

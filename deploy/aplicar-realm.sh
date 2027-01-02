#!/usr/bin/env bash
# Configura os realms do Keycloak e confere o resultado (ADR 0016, fatia 2c-2a). Com o conjunto
# no ar, e as mesmas variáveis do `compose.yml`: ARVEN_SECRETS=... ./aplicar-realm.sh
# Saída: 0 em ordem; 1 algo fora do esperado (as linhas `DERIVA`) ou falha; 2 falta preencher algo.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
dc() {
    if [ -n "${COMPOSE_FILE:-}" ]; then
        docker compose "$@"
    else
        docker compose -f "$HERE/compose.yml" "$@"
    fi
}

# Antes de criar qualquer coisa.
dc run --rm -T keycloak-realm preflight

# Uma conta de serviço que só existe durante esta execução: o `apply` a apaga no fim. O segredo
# vai pelo ambiente, nunca em argumento.
ARVEN_ADMIN_CLIENT_ID=aplicar-$(openssl rand -hex 6)
ARVEN_ADMIN_CLIENT_SECRET=$(openssl rand -hex 32)
export ARVEN_ADMIN_CLIENT_ID ARVEN_ADMIN_CLIENT_SECRET
# O comando sai 0 mesmo sem criar a conta: quem confere é o login, logo a seguir.
if ! created=$(dc run --rm -T -e ARVEN_ADMIN_CLIENT_SECRET keycloak-admin bootstrap-admin service \
    --optimized --client-id "$ARVEN_ADMIN_CLIENT_ID" \
    --client-secret:env ARVEN_ADMIN_CLIENT_SECRET --no-prompt 2>&1); then
    printf '%s\n' "$created" | tail -n 20 >&2
    exit 1
fi

dc run --rm -T keycloak-realm apply

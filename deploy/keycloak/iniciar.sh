#!/bin/bash
# Antes de o Keycloak subir: o import troca `${NOME}` por texto, sem escapar. Uma variável ausente
# ficaria literal no realm (o segredo do cliente viraria um texto público), e aspas ou barra
# mudariam o JSON. O realm só é importado uma vez, então o erro aqui não teria conserto pelo arquivo.
set -eu

if [ "${1:-}" = start ]; then
    for name in ARVEN_OIDC_CLIENT_SECRET ARVEN_SMTP_HOST ARVEN_SMTP_PORT ARVEN_SMTP_FROM \
        ARVEN_SMTP_USER ARVEN_SMTP_PASSWORD KC_DB_PASSWORD; do
        value=${!name:-}
        # O nome da variável, nunca o valor.
        [ -n "$value" ] || {
            echo "keycloak: $name está vazia; preencha keycloak.env" >&2
            exit 1
        }
        case $value in
        *'"'* | *\\* | *'${'* | *[[:cntrl:]]*)
            echo "keycloak: $name tem aspas, barra invertida, '\${' ou caractere de controle, que o import não aceita" >&2
            exit 1
            ;;
        esac
        [[ $value =~ [^[:space:]] ]] || {
            echo "keycloak: $name só tem espaços" >&2
            exit 1
        }
    done
fi

exec /opt/keycloak/bin/kc.sh "$@"

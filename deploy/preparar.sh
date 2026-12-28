#!/usr/bin/env bash
# Gera os segredos do deploy numa pasta nova. Uso: preparar.sh <pasta, fora do repositório>
# Recusa uma pasta que já exista: gerar de novo trocaria a chave de assinatura e as senhas que o
# banco já gravou. O certificado TLS vem de fora e vai em <pasta>/tls.
set -euo pipefail
umask 077

destination=${1:?uso: preparar.sh <pasta de segredos, fora do repositorio>}
if [ -e "$destination" ]; then
    echo "recusado: $destination já existe" >&2
    exit 1
fi
parent=$(dirname "$destination")
mkdir -p "$parent"
work=$(mktemp -d "$parent/.preparar.XXXXXX")
trap 'rm -rf "$work"' EXIT

random() { openssl rand -hex 32; }
secret_key=$(random)
owner_password=$(random)
app_password=$(random)

cat >"$work/db.env" <<EOF
POSTGRES_PASSWORD=$(random)
PORTAL_OWNER_PASSWORD=$owner_password
PORTAL_APP_PASSWORD=$app_password
EOF
# O `settings.py` exige o segredo OIDC em todo processo; só o do login o usa. Os outros levam um
# valor falso.
cat >"$work/migrate.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$(random)
ARVEN_PORTAL_DB_PASSWORD=$owner_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(random)
EOF
# O segredo OIDC do login é trocado pelo do emissor.
cat >"$work/portal-login.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$secret_key
ARVEN_PORTAL_DB_PASSWORD=$app_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(random)
ARVEN_PORTAL_EXTRA=$owner_password
EOF
# O `aud` tem de ser o mesmo configurado no gateway.
cat >"$work/portal-token.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$secret_key
ARVEN_PORTAL_DB_PASSWORD=$app_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(random)
ARVEN_PORTAL_KID=arven-$(date -u +%Y%m%d)-$(openssl rand -hex 3)
ARVEN_PORTAL_AUD=https://backup.arvenhub.com
EOF
# A extensão é o que faz o `.gitignore` e o `guard` a barrarem em qualquer pasta do repositório.
openssl genpkey -algorithm ed25519 -out "$work/chave.pem" 2>/dev/null
chmod 0400 "$work/chave.pem"
mkdir "$work/tls"

mv -T "$work" "$destination"
trap - EXIT

cat <<EOF
Segredos gerados em $destination. Falta:
  1. pôr o certificado em $destination/tls/fullchain.pem e a chave dele em $destination/tls/key.pem;
  2. dar os arquivos aos usuários dos contêineres:
       sudo chown 10001:10001 $destination/chave.pem
       sudo chmod 0644 $destination/tls/fullchain.pem
       sudo chown 101:101 $destination/tls/key.pem && sudo chmod 0400 $destination/tls/key.pem
EOF

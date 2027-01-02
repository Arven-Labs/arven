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
keycloak_password=$(random)
oidc_secret=$(random)

cat >"$work/db.env" <<EOF
POSTGRES_PASSWORD=$(random)
PORTAL_OWNER_PASSWORD=$owner_password
PORTAL_APP_PASSWORD=$app_password
KEYCLOAK_DB_PASSWORD=$keycloak_password
EOF
# Sem admin aqui: ele nasce pelo serviço avulso `keycloak-admin` (README.md).
cat >"$work/keycloak.env" <<EOF
KC_DB_PASSWORD=$keycloak_password
EOF
# O `settings.py` exige o segredo OIDC em todo processo; só o do login o usa. Os outros levam um
# valor falso.
cat >"$work/migrate.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$(random)
ARVEN_PORTAL_DB_PASSWORD=$owner_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(random)
EOF
# O segredo OIDC do login é o mesmo que o `aplicar-realm.sh` grava no cliente `portal`.
cat >"$work/portal-login.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$secret_key
ARVEN_PORTAL_DB_PASSWORD=$app_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$oidc_secret
EOF
# O SMTP sai vazio, para o operador preencher: o `aplicar-realm.sh` recusa sem ele.
cat >"$work/keycloak-realm.env" <<EOF
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$oidc_secret
ARVEN_SMTP_HOST=
ARVEN_SMTP_PORT=587
ARVEN_SMTP_FROM=
ARVEN_SMTP_USER=
ARVEN_SMTP_PASSWORD=
EOF
# O `kid` e o `aud` são os mesmos no portal, que assina, e no gateway, que confere.
kid=arven-$(date -u +%Y%m%d)-$(openssl rand -hex 3)
aud=https://backup.arvenhub.com
cat >"$work/portal-token.env" <<EOF
ARVEN_PORTAL_SECRET_KEY=$secret_key
ARVEN_PORTAL_DB_PASSWORD=$app_password
ARVEN_PORTAL_OIDC_CLIENT_SECRET=$(random)
ARVEN_PORTAL_KID=$kid
ARVEN_PORTAL_AUD=$aud
EOF
# A extensão é o que faz o `.gitignore` e o `guard` a barrarem em qualquer pasta do repositório.
openssl genpkey -algorithm ed25519 -out "$work/chave.pem" 2>/dev/null
# Os 32 bytes da chave pública, o fim da codificação DER, em base64url sem preenchimento.
public=$(openssl pkey -in "$work/chave.pem" -pubout -outform DER | tail -c 32 |
    basenc --base64url -w0 | tr -d '=')
chmod 0400 "$work/chave.pem"
mkdir "$work/tls"
# As variáveis do S3 saem vazias, para o operador preencher: o gateway não sobe sem elas.
cat >"$work/gateway.env" <<EOF
ARCA_GATEWAY_TOKEN_AUD=$aud
ARCA_GATEWAY_TOKEN_KEYS=[{"kid":"$kid","key":"$public"}]
ARCA_GATEWAY_S3_ENDPOINT=
ARCA_GATEWAY_S3_REGION=
ARCA_GATEWAY_S3_BUCKET=
ARCA_GATEWAY_S3_ACCESS_KEY_ID=
ARCA_GATEWAY_S3_SECRET_ACCESS_KEY=
EOF
# A credencial que apaga, que não é a do gateway.
cat >"$work/purge.env" <<EOF
ARCA_GATEWAY_PURGE_S3_ENDPOINT=
ARCA_GATEWAY_PURGE_S3_REGION=
ARCA_GATEWAY_PURGE_S3_BUCKET=
ARCA_GATEWAY_PURGE_S3_ACCESS_KEY_ID=
ARCA_GATEWAY_PURGE_S3_SECRET_ACCESS_KEY=
EOF

mv -T "$work" "$destination"
trap - EXIT

cat <<EOF
Segredos gerados em $destination. Falta:
  1. pôr o certificado (conta, backup e auth.arvenhub.com) em $destination/tls/fullchain.pem e a
     chave dele em $destination/tls/key.pem;
  2. dar os arquivos aos usuários dos contêineres:
       sudo chown 10001:10001 $destination/chave.pem
       sudo chmod 0644 $destination/tls/fullchain.pem
       sudo chown 101:101 $destination/tls/key.pem && sudo chmod 0400 $destination/tls/key.pem
  3. preencher o S3 em $destination/gateway.env, com uma credencial que não apaga, e em
     $destination/purge.env, com a que apaga;
  4. preencher o SMTP em $destination/keycloak-realm.env e, com o conjunto no ar, rodar
     ARVEN_SECRETS=$destination ./aplicar-realm.sh (README.md).
EOF

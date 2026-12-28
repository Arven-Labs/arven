# O Keycloak do deploy (ADR 0016, fatia 2c-1), já com o `kc.sh build` feito: o contêiner sobe sem
# escrever no próprio código. A tag do Keycloak é reconstruída no registro; o digest a fixa.
FROM quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165 AS build
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true \
    KC_FEATURES_DISABLED=admin,account,account-api,authorization,admin-fine-grained-authz,ciba,par,device-flow,token-exchange-standard,impersonation,web-authn,passkeys,recovery-codes,update-email,kerberos,organization,scim-api,workflows
RUN /opt/keycloak/bin/kc.sh build

FROM quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165
COPY --from=build /opt/keycloak/ /opt/keycloak/
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true \
    KC_CACHE=local \
    KC_FEATURES_DISABLED=admin,account,account-api,authorization,admin-fine-grained-authz,ciba,par,device-flow,token-exchange-standard,impersonation,web-authn,passkeys,recovery-codes,update-email,kerberos,organization,scim-api,workflows
# A lista de senhas comuns da política do realm (SecLists, licença MIT), fixada por commit e hash.
ADD --checksum=sha256:424a3e03a17df0a2bc2b3ca749d81b04e79d59cb7aeec8876a5a3f308d0caf51 \
    --chown=1000:0 --chmod=0444 \
    https://raw.githubusercontent.com/danielmiessler/SecLists/c205c36a445bff37f8e58a9ec829105cd4975c58/Passwords/Common-Credentials/xato-net-10-million-passwords-1000000.txt \
    /opt/keycloak/data/password-blacklists/senhas.txt

# O emissor do portal (ADR 0016). O `kc.sh build` fixa o banco e a sonda na imagem: assim o
# contêiner sobe sem reconstruir o Keycloak. Atualizar a versão migra o banco sem volta.
FROM quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165 AS base

FROM base AS build
# Sem as funções que o realm não usa; o console e a "minha conta" ficam.
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true \
    KC_FEATURES_DISABLED=authorization,admin-fine-grained-authz,ciba,par,device-flow,token-exchange-standard,impersonation,web-authn,passkeys,recovery-codes,update-email,kerberos,organization,scim-api,workflows
RUN ["/opt/keycloak/bin/kc.sh", "build"]

FROM base
COPY --from=build /opt/keycloak/ /opt/keycloak/
# A lista de senhas comuns da política do realm (SecLists, licença MIT), fixada por commit e hash.
# Fora de `data`, que o Compose cobre com um tmpfs.
ADD --checksum=sha256:424a3e03a17df0a2bc2b3ca749d81b04e79d59cb7aeec8876a5a3f308d0caf51 \
    --chown=1000:0 --chmod=0444 \
    https://raw.githubusercontent.com/danielmiessler/SecLists/c205c36a445bff37f8e58a9ec829105cd4975c58/Passwords/Common-Credentials/xato-net-10-million-passwords-1000000.txt \
    /opt/keycloak/password-blacklists/senhas.txt
# Por variável, e não no `CMD`: o `bootstrap-admin` também lê a política do realm `master`, e
# sem o caminho ele não sobe (nem o `aplicar-realm.sh`, nem a recuperação de acesso).
ENV KC_SPI_PASSWORD_POLICY__PASSWORD_BLACKLIST__BLACKLISTS_PATH=/opt/keycloak/password-blacklists
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
CMD ["start", "--optimized"]

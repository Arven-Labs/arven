# O emissor do portal (ADR 0016). O `kc.sh build` fixa o banco e a sonda na imagem: assim o
# contêiner sobe sem reconstruir o Keycloak. Atualizar a versão migra o banco sem volta.
FROM quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165 AS build
ENV KC_DB=postgres \
    KC_HEALTH_ENABLED=true
RUN ["/opt/keycloak/bin/kc.sh", "build"]

FROM quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165
COPY --from=build /opt/keycloak/ /opt/keycloak/
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
CMD ["start", "--optimized"]

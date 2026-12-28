#!/bin/sh
# Os papéis do banco do portal e do Keycloak (ADR 0016). O PostgreSQL só roda isto com o volume
# vazio: num banco que já existe, mudança aqui é `psql` à mão.
#
# `portal_owner` migra o esquema; `portal_app`, que os dois processos usam, só lê e escreve dados;
# `keycloak` é dono do banco dele, separado. Nenhum é superusuário, que executaria comandos dentro
# deste contêiner.
set -eu
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
-- Um `CREATE ROLE` que falhe não pode levar a senha ao log.
\set VERBOSITY terse
SET log_min_error_statement = panic;
\getenv owner_password PORTAL_OWNER_PASSWORD
\getenv app_password PORTAL_APP_PASSWORD
\getenv keycloak_password KEYCLOAK_DB_PASSWORD
-- O limite, acima do pool do Keycloak (20), impede que ele tome as conexões do portal.
CREATE ROLE keycloak LOGIN CONNECTION LIMIT 30 PASSWORD :'keycloak_password';
CREATE DATABASE keycloak OWNER keycloak;
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
CREATE ROLE portal_owner LOGIN PASSWORD :'owner_password';
CREATE ROLE portal_app NOLOGIN PASSWORD :'app_password';
CREATE DATABASE portal OWNER portal_owner;
REVOKE ALL ON DATABASE portal FROM PUBLIC;
\connect portal
-- Toda tabela que o dono criar daqui em diante já nasce legível pela aplicação.
ALTER DEFAULT PRIVILEGES FOR ROLE portal_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO portal_app;
ALTER DEFAULT PRIVILEGES FOR ROLE portal_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO portal_app;
GRANT CONNECT ON DATABASE portal TO portal_app;
-- Por último: a sonda do banco conecta como `portal_app`, e assim só passa se tudo acima rodou.
ALTER ROLE portal_app LOGIN;
SQL

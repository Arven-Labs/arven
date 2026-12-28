#!/bin/sh
# Esqueleto ingênuo, para a rodada vermelha.
set -eu
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\getenv owner_password PORTAL_OWNER_PASSWORD
\getenv app_password PORTAL_APP_PASSWORD
CREATE ROLE portal_owner LOGIN SUPERUSER PASSWORD :'owner_password';
CREATE ROLE portal_app LOGIN SUPERUSER PASSWORD :'app_password';
CREATE DATABASE portal OWNER portal_owner;
SQL

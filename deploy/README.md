# deploy

Proxy (`nginx`), os dois processos do portal e o PostgreSQL, num host, com Docker Compose ([ADR 0016](../project/adr/0016-deploy-em-um-host-com-docker-compose.md)).

**Não está pronto para abrir a ninguém:** falta o emissor (Keycloak), então não há login, e a tabela de bloqueios do ADR continua valendo. A imagem do portal ainda não é publicada: `ARVEN_PORTAL_IMAGE` aponta para uma construída de `portal/`.

## Subir

```bash
./preparar.sh /caminho/fora/do/repositorio/segredos
# siga o que ele imprime: certificado em segredos/tls/ e os comandos de dono e permissão
```

Antes de subir, grave em `deploy/.env` (o Compose o lê sozinho; o git o ignora; não leva segredo):

```
ARVEN_PORTAL_IMAGE=...
ARVEN_SECRETS=/caminho/fora/do/repositorio/segredos
ARVEN_HTTPS_ADDRESS=...
```

E então `docker compose up -d`.

**Não use `export` no lugar dele:** num terminal novo, sem `ARVEN_HTTPS_ADDRESS`, o `up -d` recria o proxy em `127.0.0.1` e o site sai do ar sem erro.

- `ARVEN_HTTPS_ADDRESS` é o endereço do host onde a 443 é publicada; o padrão é `127.0.0.1`. **Porta publicada pelo Docker passa por fora do `ufw`.**
- O certificado vem de fora e tem de cobrir `conta.arvenhub.com`.
- Trocar o certificado: grave os dois arquivos, repita os comandos de dono e permissão que o `preparar.sh` imprime para `tls/` e rode `docker compose restart proxy`. Um arquivo novo com o dono errado deixa o proxy sem subir.
- Mudança no `nginx/nginx.conf` também pede `docker compose restart proxy`: o `up -d` não a percebe.
- O `aud` em `portal-token.env` tem de ser o mesmo configurado no gateway.
- O host precisa do Docker Engine 25 ou mais novo, e de um clone com `nginx.conf` e `papeis.sh` legíveis por todos (um `umask 077` os fecha).

## Comandos

```bash
docker compose exec portal-login python manage.py purge_rate_windows
docker compose exec portal-login python manage.py purge_authorization_codes
docker compose exec portal-login python manage.py clearsessions
```

Nada os agenda ainda.

## O que saber antes de mexer

- **Volume:** o nome vem de `name: arven` no `compose.yml`. Mudá-lo sobe um banco vazio sem erro.
- **Papéis do banco:** `postgres/papeis.sh` só roda com o volume vazio. Senha ou papel novo num banco existente é `psql` à mão.
- **Diagnóstico:** o proxy não registra erro de pedido (a mensagem levaria IP, caminho com query e `Referer`). O que há é o status no log de acesso.
- **Teste:** `testar.sh <imagem>` roda no CI (workflow `Deploy`); precisa de `sudo` sem senha. Ele sobe o projeto `arven-teste` e apaga o volume **dele** ao fim; publica a 443, então não roda com o conjunto de verdade no ar.

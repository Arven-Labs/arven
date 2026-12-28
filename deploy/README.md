# deploy

Proxy (`nginx`), os dois processos do portal e o PostgreSQL, num host, com Docker Compose ([ADR 0016](../project/adr/0016-deploy-em-um-host-com-docker-compose.md)).

**Não está pronto para abrir a ninguém:** falta o emissor (Keycloak), então não há login, e a tabela de bloqueios do ADR continua valendo. A imagem do portal ainda não é publicada: `ARVEN_PORTAL_IMAGE` aponta para uma construída de `portal/`.

## Subir

```bash
./preparar.sh /caminho/fora/do/repositorio/segredos
# siga o que ele imprime: certificado em segredos/tls/ e os dois `chown`
export ARVEN_PORTAL_IMAGE=... ARVEN_SECRETS=/caminho/fora/do/repositorio/segredos
docker compose up -d
```

- `ARVEN_HTTPS_ADDRESS` é o endereço do host onde a 443 é publicada; o padrão é `127.0.0.1`. **Porta publicada pelo Docker passa por fora do `ufw`.**
- O certificado vem de fora e tem de cobrir `conta.arvenhub.com`.
- Trocar o certificado: `docker compose restart proxy`.
- O `aud` em `portal-token.env` tem de ser o mesmo configurado no gateway.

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

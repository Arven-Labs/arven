# deploy

Proxy (`nginx`), os dois processos do portal, o PostgreSQL e o `arca-gateway`, num host, com Docker Compose ([ADR 0016](../project/adr/0016-deploy-em-um-host-com-docker-compose.md)).

**Não está pronto para abrir a ninguém:** falta o emissor (Keycloak), então não há login, e a tabela de bloqueios do ADR continua valendo. As imagens ainda não são publicadas: `ARVEN_PORTAL_IMAGE` aponta para uma construída de `portal/`, e `ARCA_GATEWAY_IMAGE` para uma construída do repositório [arca](https://github.com/Arven-Labs/arca), no commit que `.github/workflows/deploy.yml` fixa.

## Subir

```bash
./preparar.sh /caminho/fora/do/repositorio/segredos
# siga o que ele imprime: certificado em segredos/tls/ e os comandos de dono e permissão
```

Antes de subir, grave em `deploy/.env` (o Compose o lê sozinho; o git o ignora; não leva segredo):

```
ARVEN_PORTAL_IMAGE=...
ARCA_GATEWAY_IMAGE=...
ARVEN_SECRETS=/caminho/fora/do/repositorio/segredos
ARVEN_HTTPS_ADDRESS=...
```

E então `docker compose up -d`.

**Não use `export` no lugar dele:** num terminal novo, sem `ARVEN_HTTPS_ADDRESS`, o `up -d` recria o proxy em `127.0.0.1` e o site sai do ar sem erro.

- `ARVEN_HTTPS_ADDRESS` é o endereço do host onde a 443 é publicada; o padrão é `127.0.0.1`. **Porta publicada pelo Docker passa por fora do `ufw`.**
- O certificado vem de fora e tem de cobrir `conta.arvenhub.com` e `backup.arvenhub.com`.
- Trocar o certificado: grave os dois arquivos, repita os comandos de dono e permissão que o `preparar.sh` imprime para `tls/` e rode `docker compose restart proxy`. Um arquivo novo com o dono errado deixa o proxy sem subir.
- Mudança no `nginx/nginx.conf` também pede `docker compose restart proxy`: o `up -d` não a percebe.
- O `aud` e a chave pública em `gateway.env` saem do `preparar.sh`, junto de `portal-token.env`. O `aud` muda nos dois ao mesmo tempo. A chave não: siga a rotação do [runbook do arca](https://github.com/Arven-Labs/arca/blob/main/project/runbook.md), com a pública nova e a antiga juntas no gateway (chave comprometida sai na hora). Para gerar a chave nova, rode o `preparar.sh` numa pasta temporária e copie dela a `chave.pem`, o `ARVEN_PORTAL_KID` e a entrada de `ARCA_GATEWAY_TOKEN_KEYS`.
- O proxy tem IP fixo (`172.30.255.2`) na rede `172.30.255.0/28`. Se o host já usar essa faixa, mude as quatro linhas do `compose.yml` juntas (`subnet`, `ip_range`, `ipv4_address` e `ARCA_GATEWAY_TRUSTED_PROXIES`).
- **A chave do S3 em `gateway.env` não pode apagar**, e não é a de `purge.env`. Os requisitos do bucket estão no runbook do arca. O Compose interpola `$` nesses arquivos: ponha entre aspas simples o valor que o tiver (só aqui, não no `docker run --env-file` do runbook).
- Mudança em `gateway.env` ou `portal-token.env` pede `docker compose up -d`, **não `restart`**, que mantém o ambiente antigo: uma chave retirada continuaria aceita. Trocar o conteúdo da `chave.pem` é o contrário, o `up -d` não percebe: `docker compose restart portal-token`.
- O gateway não tem `healthcheck`: com o S3 vazio ou malformado ele reinicia em laço e o `up -d` termina bem. Confira com `docker compose logs gateway` (tem de aparecer `listening on`). A linha não prova a credencial nem o endereço do S3: a prova é um envio e uma leitura.
- O gateway não tem limite de memória aqui; o pior caso está no runbook do arca.
- O host precisa do Docker Engine 25 ou mais novo, e de um clone com `nginx.conf` e `papeis.sh` legíveis por todos (um `umask 077` os fecha).

## Comandos

```bash
docker compose exec portal-login python manage.py purge_rate_windows
docker compose exec portal-login python manage.py purge_authorization_codes
docker compose exec portal-login python manage.py clearsessions
```

Nada os agenda ainda.

Excluir os objetos de uma conta no gateway, sem volta (leia antes "Excluir uma conta" no runbook do arca). Aqui o gateway fica no ar: o `testar.sh` mede a trava entre os dois contêineres, sobre o mesmo volume, que o runbook ainda dá como não medida.

```bash
docker compose run --rm purge <account_id>   # pede para digitar o account_id de novo
```

## O que saber antes de mexer

- **Volume:** o nome vem de `name: arven` no `compose.yml`. Mudá-lo sobe um banco vazio sem erro.
- **Papéis do banco:** `postgres/papeis.sh` só roda com o volume vazio. Senha ou papel novo num banco existente é `psql` à mão.
- **Diagnóstico:** o proxy não registra erro de pedido (a mensagem levaria IP, caminho com query e `Referer`). O que há é o status no log de acesso.
- **Teste:** `testar.sh <imagem do portal> <imagem do gateway>` roda no CI (workflow `Deploy`), com um Garage descartável no lugar do S3; precisa de `sudo` sem senha. Ele sobe o projeto `arven-teste` e apaga o volume **dele** ao fim; publica a 443, então não roda com o conjunto de verdade no ar.

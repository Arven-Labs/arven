# deploy

Proxy (`nginx`), os dois processos do portal, o PostgreSQL, o `arca-gateway` e o Keycloak, num host, com Docker Compose ([ADR 0016](../project/adr/0016-deploy-em-um-host-com-docker-compose.md)).

**Não está pronto para abrir a ninguém:** o login completo com o portal e o envio de e-mail ainda não foram exercitados, e a tabela de bloqueios do ADR continua valendo. As imagens ainda não são publicadas: `ARVEN_PORTAL_IMAGE` aponta para uma construída de `portal/`, `ARVEN_KEYCLOAK_IMAGE` para uma de `deploy/keycloak/`, e `ARCA_GATEWAY_IMAGE` para uma do repositório [arca](https://github.com/Arven-Labs/arca), no commit que `.github/workflows/deploy.yml` fixa.

## Subir

```bash
./preparar.sh /caminho/fora/do/repositorio/segredos
# siga o que ele imprime: certificado em segredos/tls/ e os comandos de dono e permissão
```

Antes de subir, grave em `deploy/.env` (o Compose o lê sozinho; o git o ignora; não leva segredo):

```
ARVEN_PORTAL_IMAGE=...
ARCA_GATEWAY_IMAGE=...
ARVEN_KEYCLOAK_IMAGE=...
ARVEN_SECRETS=/caminho/fora/do/repositorio/segredos
ARVEN_HTTPS_ADDRESS=...
```

E então `docker compose up -d`.

**Não use `export` no lugar dele:** num terminal novo, sem `ARVEN_HTTPS_ADDRESS`, o `up -d` recria o proxy em `127.0.0.1` e o site sai do ar sem erro.

- `ARVEN_HTTPS_ADDRESS` é o endereço do host onde a 443 é publicada; o padrão é `127.0.0.1`. **Porta publicada pelo Docker passa por fora do `ufw`.**
- O certificado vem de fora e tem de cobrir `conta.arvenhub.com`, `backup.arvenhub.com` e `auth.arvenhub.com`.
- Trocar o certificado: grave os dois arquivos, repita os comandos de dono e permissão que o `preparar.sh` imprime para `tls/` e rode `docker compose restart proxy`. Um arquivo novo com o dono errado deixa o proxy sem subir.
- Mudança no `nginx/nginx.conf` também pede `docker compose restart proxy`: o `up -d` não a percebe.
- O `aud` e a chave pública em `gateway.env` saem do `preparar.sh`, junto de `portal-token.env`. O `aud` muda nos dois ao mesmo tempo. A chave não: siga a rotação do [runbook do arca](https://github.com/Arven-Labs/arca/blob/main/project/runbook.md), com a pública nova e a antiga juntas no gateway (chave comprometida sai na hora). Para gerar a chave nova, rode o `preparar.sh` numa pasta temporária e copie dela a `chave.pem`, o `ARVEN_PORTAL_KID` e a entrada de `ARCA_GATEWAY_TOKEN_KEYS`.
- O proxy tem IP fixo em duas redes: `172.30.255.2` (`172.30.255.0/28`, com o gateway) e `172.30.254.2` (`172.30.254.0/28`, com o Keycloak). Se o host já usar uma faixa, mude as quatro linhas dela juntas no `compose.yml` (`subnet`, `ip_range`, `ipv4_address` e `ARCA_GATEWAY_TRUSTED_PROXIES` ou `KC_PROXY_TRUSTED_ADDRESSES`).
- **A chave do S3 em `gateway.env` não pode apagar**, e não é a de `purge.env`. Os requisitos do bucket estão no runbook do arca. O Compose interpola `$` nesses arquivos: ponha entre aspas simples o valor que o tiver (só aqui, não no `docker run --env-file` do runbook).
- Mudança em `gateway.env` ou `portal-token.env` pede `docker compose up -d`, **não `restart`**, que mantém o ambiente antigo: uma chave retirada continuaria aceita. Trocar o conteúdo da `chave.pem` é o contrário, o `up -d` não percebe: `docker compose restart portal-token`.
- O gateway não tem `healthcheck`: com o S3 vazio ou malformado ele reinicia em laço e o `up -d` termina bem. Confira com `docker compose logs gateway` (tem de aparecer `listening on`). A linha não prova a credencial nem o endereço do S3: a prova é um envio e uma leitura.
- O gateway não tem limite de memória aqui; o pior caso está no runbook do arca.
- O host precisa do Docker Engine 25 ou mais novo, e de um clone com `nginx.conf` e `papeis.sh` legíveis por todos (um `umask 077` os fecha).

## Keycloak

**Antes da primeira subida**, preencha o SMTP em `keycloak.env` (host, porta, remetente, usuário e senha; o envio exige autenticação e STARTTLS). **Valor com `$` vai entre aspas simples** (`ARVEN_SMTP_PASSWORD='ab$cd'`): sem elas o Compose troca o `$` e a senha errada fica gravada no realm. O valor em si não pode ter aspas duplas, barra invertida, `${` nem só espaços, e variável vazia impede a subida: o Keycloak reinicia em laço e o `up -d` termina bem, então confira com `docker compose logs keycloak`. O `umask 077` no clone também o impede de ler `keycloak/iniciar.sh` e `keycloak/arven-realm.json`.

O realm é importado **uma vez**: depois, mudar `keycloak.env` ou `keycloak/arven-realm.json` não muda nada, e **um segredo "trocado" só no arquivo continua valendo no Keycloak**. Para trocar o SMTP, mude no Keycloak (`kcadm`) e em `keycloak.env`. Para o segredo do cliente `portal`, mude no Keycloak, em `keycloak.env` **e em `portal-login.env`** (senão todo login falha), e rode `docker compose up -d`.

Não há console web (o proxy também não publica a API de administração). Nos blocos com `read`, rode uma linha de cada vez: colado de uma vez, o `read` pode engolir a linha seguinte. Primeiro administrador, uma vez:

```bash
docker compose stop keycloak
read -rs KC_NOVA_SENHA && export KC_NOVA_SENHA
KC_NOVO=temporario docker compose run --rm -e KC_NOVO -e KC_NOVA_SENHA keycloak \
  bootstrap-admin user --optimized --no-prompt --username:env KC_NOVO --password:env KC_NOVA_SENHA
docker compose up -d keycloak
unset KC_NOVA_SENHA
```

Essa conta é marcada como temporária e **não expira sozinha**: com o Keycloak saudável, crie o administrador definitivo e apague a temporária. A senha vai pela entrada padrão, não pela linha de comando; gere-a (`openssl rand -hex 24`), porque o realm `master` não tem a política de senha do `arven`. A raiz do contêiner é só leitura, daí o `--config`.

```bash
kcadm() { docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
docker compose exec keycloak /opt/keycloak/bin/kcadm.sh config credentials \
  --server http://localhost:8080 --realm master --user temporario --config /tmp/kcadm.config   # pede a senha
read -rs SENHA    # a do definitivo, sem aspas nem barra invertida
printf '{"username":"<nome>","enabled":true,"credentials":[{"type":"password","value":"%s"}]}' "$SENHA" |
  kcadm create users -r master -f -
unset SENHA
kcadm add-roles -r master --uusername <nome> --rolename admin
# entre de novo como <nome> (o `config credentials` acima) e então:
kcadm get users -r master -q username=temporario -q exact=true --fields id
kcadm delete users/<id> -r master
docker compose exec -T keycloak rm /tmp/kcadm.config
```

Conferir o realm que está no banco (depois de subir e depois de qualquer mudança nele):

```bash
read -r KC_ADMIN && read -rs KC_ADMIN_PASSWORD && export KC_ADMIN KC_ADMIN_PASSWORD
keycloak/conferir.sh
unset KC_ADMIN KC_ADMIN_PASSWORD
```

Ele confere uma lista fixa de itens de segurança, não o arquivo inteiro: não olha o realm `master` (um administrador temporário esquecido não é acusado), a federação de usuários, os papéis padrão, os mapeadores dos escopos, o host do SMTP nem os endereços de retorno dos clientes internos. Precisa de `python3` no host.

Trocar a versão do Keycloak migra o esquema do banco dele na subida: voltar de versão exige restaurar uma cópia do banco.

## Comandos

```bash
docker compose exec portal-login python manage.py purge_rate_windows
docker compose exec portal-login python manage.py purge_authorization_codes
docker compose exec portal-login python manage.py clearsessions
```

Nada os agenda ainda.

Excluir os objetos de uma conta no gateway, sem volta (leia antes "Excluir uma conta" no runbook do arca). Aqui o gateway fica no ar: o `testar.sh` mede a trava entre os dois contêineres, sobre o mesmo volume local, no mesmo host.

```bash
docker compose run --rm purge <account_id>   # pede para digitar o account_id de novo
```

## O que saber antes de mexer

- **Volume:** o nome vem de `name: arven` no `compose.yml`. Mudá-lo sobe um banco vazio sem erro.
- **Papéis do banco:** `postgres/papeis.sh` só roda com o volume vazio. Senha ou papel novo num banco existente é `psql` à mão.
- **Diagnóstico:** o proxy não registra erro de pedido (a mensagem levaria IP, caminho com query e `Referer`). O que há é o status no log de acesso.
- **Teste:** `testar.sh <imagem do portal> <imagem do gateway> <imagem do Keycloak>` roda no CI (workflow `Deploy`), com um Garage descartável no lugar do S3; precisa de `sudo` sem senha. Ele sobe o projeto `arven-teste` e apaga o volume **dele** ao fim; publica a 443, então não roda com o conjunto de verdade no ar.

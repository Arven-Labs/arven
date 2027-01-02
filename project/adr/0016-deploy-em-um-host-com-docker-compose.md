# 0016: Deploy em um host, com Docker Compose, ensaiado antes

**Data:** 2026-12-27. **Status:** decidido pelo dono (plano aprovado). **Implementadas a fatia 1** (a imagem do portal, construída e testada no CI, Sessão 46) **a 2a** (os dois processos do portal, Sessão 48), **a 2b** (Compose com proxy, portal e banco, testado no CI, Sessão 52), **a 3** (gateway e Garage, Sessão 55) **e a 2c-1** (o Keycloak no conjunto, Sessão 57). A fatia 2 foi dividida pelo dono em 2a, 2b e 2c (Keycloak), e a 2c em 2c-1 e 2c-2. Nada foi publicado, e não há DNS nem gasto. O que está marcado "doc" foi lido na documentação oficial em 2026-12-27; "não medido" é o que ninguém rodou.

## Contexto
O caminho anchor → portal → credencial → gateway existe no código e nada está no ar. O app do anchor fixa `https://conta.arvenhub.com` (`desktop/src-tauri/src/backup_arca/portal.rs:25`) e `https://backup.arvenhub.com` (`destination.rs:16`). O portal não tem servidor WSGI nem imagem; o gateway não tem imagem (`project/runbook.md` do arca). O dono vai hospedar em outro computador de casa ou outra VM, ainda não decidido, e quer ensaiar antes de pagar.

## Decisão
1. **Um host, Docker Compose:** proxy, portal, Keycloak, PostgreSQL 17 ou mais novo (bancos e usuários separados para portal e Keycloak) e `arca-gateway`. **Uma instância só do gateway**, sem sobreposição na atualização (o ledger e as travas são locais).
2. **O pacote mora em `deploy/`, neste repositório.** Um arquivo de segredos por serviço, fora do git; a chave de assinatura só no processo do portal que assina (o do login não a recebe); redes separadas, com o banco fora do alcance do proxy e do gateway. **Na imagem (Sessão 48):** `config.wsgi_login` é o comando padrão e serve tudo menos `/oauth/token` e `/oauth/revoke`; `config.wsgi_token` serve só essas duas e carrega a chave. O login recusa subir com `ARVEN_PORTAL_SIGNING_KEY_FILE` no ambiente, mas **não vê** um arquivo montado sem a variável, e os serviços de `manage.py` não têm a recusa. **O que isso protege:** quem invadir o login não **leva** a chave. O efeito ainda é alcançável sem ela: os dois processos usam o mesmo usuário do banco, então dá para alterar uma assinatura ou criar uma credencial de aparelho e pedir o token ao `/oauth/token` público, e a credencial vale até ser revogada ou ficar 90 dias parada.
3. **Nomes:** `conta.`, `backup.` e `auth.arvenhub.com`; **emissor `https://auth.arvenhub.com/realms/arven`**. É a escolha praticamente sem volta: o portal identifica a pessoa pelo par emissor e `sub` ([ADR 0015](0015-o-portal-e-cliente-oidc-com-joserfc.md)), então outro emissor dá conta nova a todos, e perder o banco do Keycloak é perder as contas. `conta.` e `backup.` estão fixos no app.
4. **O TLS termina no nosso proxy.** Um túnel que abra o TLS está fora: veria senha, `code` e tokens. Sem porta aberta no host, só repasse TCP sem abrir o TLS, com o IP do cliente preservado.
5. **Proxy: `nginx`**, confirmado na fatia 2b (imagem `nginx/nginx-unprivileged`, sem comparação com a imagem oficial `nginx`, que roda como root). O contrato está abaixo.
6. **Imagens construídas no CI, nada compilado no host.** A do portal no CI deste repositório; o gateway ganha um `Dockerfile` no arca, e o CI daqui o constrói a partir de um commit fixado. Publicação no GHCR só quando houver host. Imagens de terceiros fixadas por digest.
7. **Keycloak:** versão exata fixada; nunca `start-dev`; o realm configurado por um script versionado que usa a API de admin, sem segredo nem usuário no repositório (decisão do dono, 2026-12-28; substitui o import de realm); só você cria contas; só os caminhos públicos necessários, sem `/admin/` nem `/realms/master/`; o console só por túnel SSH; `proxy-trusted-addresses` definido (por padrão todo endereço é aceito, doc) e sem administrador por variável de ambiente.
8. **Ensaio no CI** (login → consentimento → token → `PUT` e `GET`, com um objeto grande), com Garage e Mailpit locais; chaves, `aud` e segredos gerados a cada rodada e fora do log, que é público. Para testar o app na VM, uma CA própria, curta, restrita a `arvenhub.com` e removida depois junto das linhas do `/etc/hosts`, sem mexer no DNS. Os contêineres precisam resolver `auth.arvenhub.com` até o proxy e confiar na CA; não se afrouxa a validação de URL do portal para isso.

## Contrato do proxy
- **Logs de acesso e de erro** sem query, `Referer`, corpo, `Authorization` nem IP ligado a conta, com rotação. Desligar o log de acesso não basta: o de erro do `nginx` inclui a linha do pedido e o `Referer` (lido na fonte, ramo `master`). Prova: um valor-marca no `code` procurado em todos os logs.
- **Corpo:** o padrão do `nginx` é 1 MiB e, com o buffer de pedido ligado (padrão), ele lê o corpo inteiro antes de repassar (doc). No gateway: teto de 256 MiB + 1 KiB e buffer desligado; no portal, poucos KiB. Se 401, 410 e 429 do gateway chegam ao cliente (P-53 (b) do arca) foi medido na fatia 3.
- **Cabeçalhos:** sobrescrever `X-Forwarded-For` e `X-Forwarded-Proto`, um salto só; descartar os com sublinhado (padrão do `nginx`, doc); recusar `Host` desconhecido e `http`; HSTS.
- **Retentativa e volume:** nunca ligar `non_idempotent` (por padrão o `nginx` não repete `POST` já enviado, doc); não retirar o portal por 5xx em `/oauth/token` e `/oauth/revoke`; limitar o volume do `revoke`; limitar conexões abaixo do teto de 64 do gateway.
- **IP real do cliente.** Com a porta publicada pelo Docker, um cliente IPv6 pode chegar ao proxy pelo IPv4 da rede (o mapeamento é da doc; o endereço que o contêiner vê, **não medido**). Se todos chegarem com o mesmo IP, 20 falhas de um estranho bloqueiam o gateway para todos. A preferência é IPv6 na rede do Compose. A alternativa, o proxy na rede do host, custa o isolamento: o host alcança o banco, o apelido de rede do ensaio deixa de servir e o gateway passaria a confiar no endereço da ponte, isto é, em qualquer processo do host (comportamento conhecido do Docker, **não medido**); se ela vencer, o item 2 muda. A prova pede dois clientes de redes diferentes, em IPv4 e IPv6, um `X-Forwarded-For` forjado que não mude o balde e a conferência de linhas repetidas do cabeçalho no servidor WSGI. O gateway confia só no endereço do proxy, não na sub-rede inteira.
- Porta publicada pelo Docker passa por fora do `ufw` (doc): só o proxy publica porta, e a conferência é uma varredura de fora.

## Como a 2b ficou (Sessão 52)
- **Quatro redes:** `web` (proxy e login), e três internas: `token` (proxy e token), `db-login` e `db-token`. Com uma rede de banco só, o login alcançaria o processo do token sem passar pelo proxy.
- **Dois papéis no banco** (decisão do dono): `portal_owner` migra; `portal_app`, que os dois processos usam, só lê e escreve dados, e não escreve em `django_migrations`. O efeito descrito no item 2 continua: um login invadido ainda altera assinatura e credencial.
- **Limite no proxy** (decisão do dono): `/`, `/login/callback` e `/oauth/revoke`, por IP, 60/min com rajada de 30, uma zona por rota.
- **Log:** o de acesso tem hora, método conhecido, rota conhecida, status e duração. O de erro de pedido é desligado (`emerg` dentro de `http`): para diagnosticar um pedido há só o status. O PostgreSQL não grava o comando nem o `DETAIL` de um erro.
- **Limites conhecidos:** uma rede `internal` do Docker ainda alcança o host pelo endereço da ponte (comportamento conhecido, **não medido**); o limite do proxy conta o IPv6 por endereço, e o do portal por /64.
- **Fatias seguintes (proposta do `arquiteto`, a decidir no plano de cada uma):** cada serviço novo que sai para a internet ganha uma rede interna com o proxy e outra de saída só dele, sem entrar na `web`; na 2c, repetir o `REVOKE ... FROM PUBLIC` no banco do Keycloak.

## Como a 3 ficou (Sessão 55)
- **Gateway e purge no Compose**, a imagem construída no CI de um commit fixado do arca (item 6). O Garage existe só no `testar.sh`.
- **Seis redes:** às quatro da 2b somam-se `backup` (interna: só proxy e gateway, com o proxy em IP fixo, o único de que o gateway aceita `X-Forwarded-For`) e `s3` (saída: gateway e purge).
- **Chaves:** o `preparar.sh` deriva a pública de `chave.pem` e grava o mesmo `kid` e `aud` em `gateway.env`. As credenciais do S3 saem vazias; o purge tem arquivo próprio.
- **Proxy:** `backup.arvenhub.com`, teto de 268436480 bytes, envio sem buffer, 60 conexões no total e log sem o hash do objeto.
- **Medido no CI:** o purge espera a trava de um `PUT` em voo feito por outro contêiner, sobre o mesmo volume, e o envio novo recebe 410. Com corpo de 32 MiB, chegam ao cliente o `410`, o `507`, o `429` do limite da conta (o do bloqueio por IP não foi medido), o `403` do token só de leitura e o `401`, que o gateway não descarta e que depende de tempo.
- ~~**Limite conhecido (decisão do dono, 2026-12-28):** o `403` com corpo grande chega como `502`, porque o gateway fecha sem descartar o corpo.~~ **Corrigido no arca (arca#944, commit `643425b`, Sessão 58):** o gateway passa a descartar o corpo para o token só de leitura válido (dentro do teto do objeto; exceções no ADR 0019 do arca), e o `testar.sh` espera `403`. **O que isso amplia:** uma conta cancelada, na retenção, pode prender conexões do gateway por até 30 s cada (risco aceito no arca). A contenção que o arca pressupõe, limite de conexões por cliente no proxy, não existe aqui: o limite de 60 é um só para todos e o por cliente depende do IP real (fatia 4). Não medido através do proxy, assim como o `429` do token de leitura.
- **Outros limites:** as 60 conexões do proxy não garantem ficar abaixo das 64 do gateway (quem desiste segue ocupando a vaga até o S3 responder); o gateway escuta também na rede `s3`; sem limite de memória; o `proxy_read_timeout` de 200 s pode não cobrir o S3 muito lento (não medido).

## Como a 2c-1 ficou (Sessão 57)
A 2c foi dividida pelo dono em **2c-1** (o Keycloak sobe) e **2c-2** (o realm e o login de ponta a ponta).

- **Imagem própria** (`deploy/keycloak/`), Keycloak 26.8.4 por digest, com `kc.sh build`. Banco próprio (`keycloak`), com limite de 30 conexões no papel e pool de 20. Sem cluster (`KC_CACHE=local`, no serviço: posto só no build não desligou). `data` em memória: sem ela cada subida levava ~30 s a mais (medido na VM).
- **Duas redes internas:** `auth` (proxy e Keycloak, em IPs fixos) e `db-auth`. Sem porta publicada e sem saída à internet.
- **Público em `auth.arvenhub.com`:** lista positiva em `/realms/arven/` (discovery, `auth`, `token`, `certs`, `logout`, `login-actions/`, a "minha conta" e as duas rotas dela) e `/resources/`, menos `/resources/master/`; o resto é 404 do próprio `nginx`. Caminho com `%` ou `;` é recusado, e cada `proxy_pass` leva o caminho.
- **O Keycloak não recebe o IP do cliente** (decisão do dono): o proxy envia `192.0.2.1`. O `org.keycloak.events` fica fora do log.
- **Console:** `ssh -L 8081:<IP do Keycloak>:8080`, com `KC_HOSTNAME_ADMIN=http://localhost:8081` e o `frontendUrl` do `master` igual, posto à mão (README). Admin criado por um serviço avulso, com o Keycloak parado.
- **Medido na VM, num Chromium:** a "minha conta" entra, troca a senha e sai pelo proxy; o console loga por `localhost:8081`.

**Para a 2c-2** (o que a 2c-2a fez está em "Como a 2c-2a ficou"; o comando de eventos fica para a 2c-2b):
- O comando de eventos exige `https` e recusa loopback, e o proxy responde 404 em `/admin`: ele precisa de um `listen 8443 ssl` interno no proxy, só numa rede que o processo do comando alcance. **Não medido**, inclusive com `KC_HOSTNAME_ADMIN` apontando para outro endereço. Não publicar `/admin` nem afrouxar o https.
- Desligar o login direto do `admin-cli` (todo realm novo nasce com ele ligado) e ligar a proteção de força bruta em `arven` e `master`, com teste que exija a recusa: o `token` não tem limite de taxa no proxy. **Impede abrir.**
- O script do realm grava também o `frontendUrl` do `master`, e o passo manual sai do README. Admin permanente com segundo fator, e o temporário apagado.
- `broker/` está fora da lista e o Keycloak não tem saída: o login pelo Google pede as duas mudanças.
- Reconferir na 26.8.4 os formatos de evento medidos na 26.8.3.

## Como a 2c-2a ficou (Sessão 59)
A 2c-2 foi dividida em **2c-2a** (realms, admin e login de ponta a ponta) e **2c-2b** (eventos, conta leitora, listener `8443` interno no proxy e `revoke_on_account_events`).

- **Decisões do dono:** só ele cria contas, e a primeira senha vai por e-mail com link; realm por script pela API de admin; console só por túnel; Google depois; senha de 12 ou mais, diferente do usuário e do e-mail, fora da lista das comuns; telas e e-mails em pt-BR; a checagem de deriva roda só junto do `apply`.
- **Sem segundo fator para as pessoas na v1:** um invasor plantaria um fator que o reset não remove. O `master` exige OTP, com o subfluxo **e** o formulário de código em `REQUIRED`.
- **`aplicar-realm.sh`:** valida as entradas e espera o Keycloak, cria uma conta de serviço temporária, aplica, confere e a apaga. Não apaga realm nem usuário. O que desfaz de uma mudança à mão sai como `CORRIGIDO <ajuste>` (ou `ESTAVA FORA <ajuste>`, se a execução falha no meio), e um realm `arven` desligado depois de já ter sido ligado **continua desligado** (decisões do dono). A marca é o atributo `arvenConfigured` do realm, gravada assim que ele é visto ligado.
- **Volta de imagem:** a política gravada no banco cita a lista de senhas. Sem ela o `bootstrap-admin` não sobe; para voltar a imagem ou renomear a lista, tire antes `passwordBlacklist` da política dos dois realms.
- **Saída à internet:** o Keycloak ganha a rede `mail`, que não é interna, para o SMTP. **Muda o "sem saída à internet" da 2c-1**, e a saída é geral, não só para o servidor de e-mail (risco aceito pelo dono).
- **Medido no CI:** o `bootstrap-admin` também lê a política de senha do `master` e não sobe sem o caminho da lista, que por isso vai por variável na imagem. Desde o Keycloak 26 a API de admin só aceita token com o escopo `kc-admin-api`, que um cliente criado por ela não ganha.
- **Limite:** "Usar outra conta" no portal não encerra a sessão do Keycloak, que continua pedindo a senha do mesmo e-mail. **Impede abrir** (PR próprio no portal).

## Bloqueios antes de abrir para alguém
O ensaio não dispensa nenhum. A fonte é o P-13 e o P-14 do [PENDING](../PENDING.md), o [ADR 0011](0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md) e o runbook do arca. Fatias: **1** imagem do portal; **2** proxy, portal, Keycloak e banco; **3** gateway e Garage; **4** host escolhido.

| Bloqueio | Quem fecha | Como se prova |
|---|---|---|
| PostgreSQL 17 ou mais novo | 2 | imagem fixada |
| Servidor WSGI, `ALLOWED_HOSTS`, `BEHIND_TLS_PROXY`, proxies confiáveis, formato de log | 1 e 2 | ensaio |
| Processos separados para `token`/`revoke` e para o login | 2 | dois serviços no Compose |
| Contrato do proxy (seção acima), inclusive não logar a query de `/login/callback` e `/oauth/authorize` | 2 e 3 | valor-marca nos logs |
| Pasta da chave de assinatura: dono e permissão | 2 | ensaio |
| `SECRET_KEY` forte e igual em todas as instâncias; migrar antes de subir o código | 2 | ensaio |
| Realm: fluxo de primeiro login (`firstBrokerLoginFlow` do realm na cópia), checagem de deriva (`idp-email-verification` em `DISABLED`, `bruteForceProtected`, `ALWAYS_SET_PASSWORD_ON_REGISTER_FORM` ausente ou `false`), cliente confidencial, `RS256`, `auth_time`, `verifyEmail`, `email` e `email_verified` no `id_token`, escopo `email` | 2 | medição no Keycloak |
| "Usar outra conta" troca mesmo de usuário; prazo de login do emissor contra os 15 min do portal | 2 | medição no Keycloak |
| Limite de taxa em `/login` e `authorize` anônimo | arven#324 (Sessão 44) | testes |
| Limite de taxa em `/login/callback` e `/` (o #324 não os cobre) | feito no proxy (2b) | `deploy/testar.sh` |
| Base de fusos na imagem do portal (`ZoneInfo("America/Sao_Paulo")` no comando de assinatura, P-14, e em `/devices`: sem ela **o processo do login inteiro** falha no primeiro pedido, porque as rotas dele importam a página) | 1 | o comando carrega na imagem e uma página abre |
| Prazos do banco também no `migrate` (migração longa é cortada); queda de rede sem limite no cliente (`tcp_user_timeout`, `connect_timeout` por endereço) | 4 (movido da 2 no plano da 2b, porque pede código no `settings.py`; não é dispensa); o `tcp_user_timeout` pode ser dispensado pelo dono, com data | ensaio |
| Bucket sem versionamento nem Object Lock; chave do gateway que não apaga nem muda política, ciclo de vida ou versionamento | 4 | `DELETE` e mudança de política recusados com a chave real |
| Trava do purge entre dois contêineres | feito na Sessão 55 (mesmo volume, um só kernel) | `deploy/testar.sh` |
| `arca-gateway-purge` não confere os 30 dias nem consulta o portal (P-14) | 4 | runbook de exclusão |
| Provedor, proxy e hospedagem sem log que ligue IP a conta | 4 | conferência no provedor |
| Serviço de e-mail (`verifyEmail` e o aviso dependem dele) | 4 | e-mail real recebido |
| IP real e balde de taxa por cliente | 4 | dois clientes externos |
| Sem o IP real, todos podem dividir o balde do `revoke` no proxy: um estranho faz o "desconectar" do app falhar, e a credencial fica viva até 90 dias | 4; **impede abrir** | dois clientes externos |
| Proxy sem limite de conexões nem prazo curto para cabeçalho e corpo: um cliente só pode ocupar as 512 conexões (lido na fonte, **não medido**) | 4 (o limite por IP pede o IP real); **impede abrir** | um cliente lento não derruba os outros |
| Sem o IP real, o limite dos formulários do emissor é um balde só: um estranho pode barrar o login de todos | 4; **impede abrir** | dois clientes externos |
| Login direto do `admin-cli` desligado e força bruta ligada em `arven` e `master` | **feito na 2c-2a** | pedido direto ao `token` recusado (`testar.sh`) |
| `purge_rate_windows`, `purge_authorization_codes` e `clearsessions` agendados, com alerta; NTP nos hosts | 4 | runbook |
| Cópia e restauração (abaixo) | 4 | runbook e ensaio de restauração |
| E-mail de aviso a cada credencial emitida (ADR 0011, 8 e 12) | código feito na Sessão 54 (`send_notices`); **nada sai até a linha de baixo** | testes, sem SMTP real |
| `send_notices` agendado, com `config.settings_notices`, a senha do SMTP só nele e uma rede de saída; um e-mail real de teste **antes** de agendar; alerta pelo código de saída e pela idade do aviso mais antigo; `oauth_issuenotice` na rotina de exclusão de conta | 4; **impede abrir** | e-mail real recebido |
| Limite por conta nas conexões: reconectar o mesmo aparelho enfileira um aviso a cada vez, e a fila é uma só (hoje só há o limite por IP) | **sem dono; impede abrir** | teste |
| Lista de credenciais e "revogar todas" (ADR 0011, 8) | feito na Sessão 47 (`/devices`) | testes |
| Rótulo do aparelho na lista (ADR 0011, 12) | feito na Sessão 50 (digitado ao conectar) | testes; não medido em navegador real |
| Trocar ou recuperar a senha, recuperar a conta e desativá-la revogam as credenciais (ADR 0011, 8) | código feito na Sessão 56; falta o realm guardar os eventos e ter o leitor (2c) e agendar `revoke_on_account_events` a cada minuto, com caminho até a API de admin fora do proxy público e alerta (4); **impede abrir** | reset no Keycloak do host desconecta o computador |
| Saída para manifest forjado (ADR 0011, 12) | backend (anchor#1422) e tela (anchor#1439) mesclados; os restos (k2) a (k9) estão no P44 do anchor; **impede usuário pagante** enquanto não for visto com um arquivo forjado real | do anchor |
| Apagar codes vencidos | comando feito na Sessão 49 (`purge_authorization_codes`); falta agendar (fatia 4) | testes e runbook |
| TLS entre portal e banco (`sslmode`) | **dispensado pelo dono em 2026-12-28**, só enquanto o banco for um contêiner no mesmo host, nas redes `internal` do `deploy/compose.yml`: o tráfego não sai da máquina, e quem tem root nela já lê o banco. Banco em outra máquina ou publicado fora dessas redes reabre o bloqueio | nada a provar; `sslmode` segue não definido |
| Páginas de erro do Django sem os nossos cabeçalhos | feito na Sessão 51 (um middleware, o primeiro da lista); os 400 do `gunicorn` (pedido que o Django nem chega a ler) e as páginas de erro do proxy seguem sem eles | testes (400, 403, 404 e 500) |

## Cópia, restauração e exclusão
- Restaurar o banco do portal **ressuscita credencial e sessão revogadas**: depois de restaurar, revogar credenciais, sessões e codes pendentes (**o comando ainda não existe** e não tem dono; o "Desconectar todos" de `/devices` é por conta e não o substitui). A restauração também desfaz encerramentos de assinatura e perde as contas criadas depois da cópia, que ganhariam outro `account_id` e perderiam o acesso aos próprios backups: exige reconciliação manual. As cópias dos bancos do portal e do Keycloak andam juntas.
- O ledger do gateway guarda cota e tombstones; copiá-lo só consistente (`.backup` ou gateway parado). Depois de restaurar um ledger, repetir o purge das contas excluídas desde a cópia, senão elas voltam a poder gravar.
- **O bucket não tem cópia** (ADR 0019 do arca, item 10). Perder o armazenamento é perder os backups remotos; o risco fica escrito, e só redundância viva o reduz.
- `arca-gateway-purge` roda como serviço avulso, com a credencial que apaga fora do gateway e o mesmo volume e caminho do ledger. A trava de arquivo entre os dois contêineres é medida pelo `testar.sh` (Sessão 54).
- Cada ambiente tem chave de assinatura e `aud` próprios ([ADR 0009](0009-formato-do-token-de-entitlement-do-backup.md)).

## O que o ensaio não prova
IP real, TLS público, o app de desktop (teste manual do dono) e o S3 de produção, inclusive a credencial sem apagar: o Garage não tem política de bucket (doc), só permissões de leitura, escrita e dono por chave.

## Em aberto
- **Qual host:** memória (o pior caso teórico do gateway é ~8 GiB, runbook do arca; limitar `PUT` simultâneos e memória por serviço), disco cifrado, rede separada, banda de envio (~2,2 MB/s até o S3, runbook do arca, pesa num host em casa) e como é alcançado de fora.
- **Do ADR 0007, ainda aberto:** a memória do Keycloak no servidor definitivo e o Google real.
- **Certificado em produção** e renovação (só a porta 443 exclui a validação HTTP-01).
- **S3 de produção.** Precisa de bucket sem versionamento nem Object Lock e de chave que grava sem apagar (arca). O Hetzner Object Storage documenta política de bucket por chave (~€6,49/mês em 2026-12-27; a regra de negar só o apagar não está nos exemplos da doc, **não medida**). O B2 guarda todas as versões por padrão (doc); o rclone diz que não dá para desligar (terceiro, não conferido).
- **Serviço de e-mail**, monitoramento, quem atualiza os digests e com que prazo para falha de segurança.

## Alternativas descartadas
- **Kubernetes ou PaaS:** operação e custo sem necessidade para um host.
- **Processos soltos com systemd:** não se reproduz em outra máquina nem no CI.
- **Repositório novo para o deploy:** mais um lugar para um Compose.
- **Publicar imagens já:** mexe em dois CIs e nas permissões sem host que as baixe.
- **Compilar no host ou na VM:** o workspace compila no CI.
- **Caddy:** direção descartada porque, pelo que se sabe, limite de conexões e de taxa pedem plugin (**não conferido**).
- **Let's Encrypt por DNS no ensaio** (sugestão do `arquiteto`): depende de mexer no DNS; a CA própria restrita não.

## Consequências
- O ensaio vira teste repetível, e um PR que quebre o conjunto fica vermelho.
- Este repositório passa a conhecer as variáveis e a versão do gateway, e cada atualização do arca vira um PR aqui.
- Um host só é ponto único de falha, e a atualização tem interrupção.

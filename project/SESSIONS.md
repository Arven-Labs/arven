# arven: Log de sessões

Mais recente no topo.

### 2027-01-02 — Sessão 59 (deploy: realms e login de ponta a ponta, 2c-2a)

- **Pedido:** planejar e implementar a 2c-2; plano lido pelo `security-auditor` e pelo `arquiteto` antes do código. Decisões do dono no [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md).
- **Feito (arven#586):** `aplicar-realm.sh` e `keycloak/realm.py`, lista de senhas e funções desligadas na imagem, rede de saída `mail`, e o `testar.sh` com o ensaio (`ensaio/ensaio.py`) de realm, deriva, senha, e-mail, login, consentimento, envio ao gateway e recuperação.
- **Rodada vermelha** (`bc2266d`, scripts vazios): 112 falhas, mas a maior parte vinha de um defeito do ensaio (o admin dele recebia 401). **Valem como prova** só as que não dependiam dele: `apply` sem SMTP sai 0, conjunto de nomes vazio, realm ausente.
- **Achados do CI:** o `bootstrap-admin` não subia depois que o `master` ganhava a política de senha (impedia o 2º `apply` e a recuperação); o admin criado pela API precisa do escopo `kc-admin-api`; mudar um passo do fluxo mandando só `id` e `requirement` muda a ordem dele (medido na VM).
- **Fora do plano:** o `apply` roda com o Keycloak no ar (medido: a conta temporária é criada assim).
- **Fica:** P-16 e P-17.

### 2026-12-28 — Sessão 58 (deploy: gateway do arca com o P-58)

- **Feito:** o commit fixado do arca no `deploy.yml` passa de `19d5cd6` para `643425b` (arca#944); o `testar.sh` espera `403`, e não `502`, no envio grande com token só de leitura. ADR 0016 e P-15 atualizados.
- **O que o commit novo traz:** em código, só o P-58 (`arca-gateway/src/host.rs` e um comentário do `Cargo.toml`; `Cargo.lock` igual).
- **Medido antes:** no arven#582 (descartável, fechado; run 52404792813), com o gateway de `39e73d3`, 5 de 5 envios de 32 MiB receberam `403`.
- **Sem rodada vermelha determinística:** com o commit antigo o mesmo envio dava `502` na maior parte das vezes, mas `403` em 4 de 10 runs (Sessão 57); por isso o envio é repetido 5 vezes. O teste do descarte em si está no arca. A medição vale para `643425b`: `crates/` é igual ao de `39e73d3`.
- **Revisões:** `security-auditor` e `adversarial-reviewer`, sem crítico nem importante; aplicados os ajustes de texto e a repetição do envio.
- **Em aberto:** limite de conexões por cliente no proxy (ADR 0016); o `429` do token de leitura atrás do proxy não foi medido.
- **Produto da vez (anchor):** nada.

### 2026-12-28 — Sessão 57 (deploy, fatia 2c-1: Keycloak no conjunto)

- **Feito (arven#559):** o Keycloak 26.8.4 sobe no Compose, com banco próprio, sem realm; o proxy publica só o que o login usa e o console fica por túnel SSH. Como ficou no [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md). **Ainda não há login.**
- **Decisões do dono:** dois PRs; realm por script; só o dono cria contas; console só por túnel; "minha conta" pública; o Keycloak não recebe o IP real.
- **Rodada vermelha:** `d6ddbce`, run 52337698229; as falhas são das checagens novas, e a rodada parou na preparação depois delas. As checagens acrescentadas pelas revisões não tiveram rodada vermelha.
- **Revisões:** `security-auditor` e `arquiteto` no plano; `security-auditor`, `adversarial-reviewer` e revisão de arquitetura no diff, sem achado crítico. Aplicado em `d2f1bff`: o `kcadm` do README falhava no contêiner só de leitura; a subida levava ~30 s a mais.
- **CI no `c7ad799`:** conjunto aprovado (run 52348600688).
- **Mutações:** 10 sobre o `c7ad799`, PRs #561 a #570 (fechados). Nove caíram na checagem prevista (em `/admin`, as variantes `/admin/...` caíram; o `/admin` sem barra seguiu recusado). Publicar a porta do Keycloak sobreviveu (confirmado no run 52351370732) e é equivalente: numa rede interna o Docker não publica porta (medido na VM).
- **Teste dependente de tempo:** `só leitura, com corpo grande: esperava 502, veio 403` (da fatia 3, já anotado no ADR) caiu em 4 dos 10 runs de mutação. Pode deixar o `Deploy` vermelho num PR sem relação com ele.
- **Fora do plano, reversível:** `userinfo` e `/resources/master/` passaram a responder 404 (a "minha conta" não os pediu num Chromium, e o portal não os lê).
- **Não verificado:** memória no host real; o console por um túnel SSH de verdade; o admin criado pelo comando interativo dentro do conjunto final do CI.
- **Próximo (fonte: ADR 0016, "Como a 2c-1 ficou"):** a 2c-2 (realm, conta leitora, login de ponta a ponta).
- **Produto da vez (anchor):** um passo até o portal ter login; nada foi publicado.

### 2026-12-28 — Sessão 56 (portal: senha trocada ou conta caída desconecta os computadores)

- **Feito (arven#512):** `manage.py revoke_on_account_events` pergunta ao Keycloak pelos eventos das contas e corta o computador, a sessão e o code que vieram de um login anterior. Três colunas opcionais (`accounts/0004`, `oauth/0007`); sem dependência nova. Contrato e limites no [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md). **Nada é desconectado até o realm guardar os eventos e o comando ser agendado.**
- **Decisões do dono:** o portal pergunta a cada 1 min, com 7 dias de guarda; só o login anterior ao evento cai; bloqueio e segundo fator não desconectam; o login parado fica como limite.
- **Fora da decisão, reversível:** o envio de avisos (`settings_notices`) também recusa o segredo do leitor.
- **Rodadas vermelhas:** 52 dos 52 testes novos do leitor falharam no esqueleto (`05fe8df`); os das correções das revisões falharam em `eef47e6` (10), `cffe527` (2) e `2959224` (1). Os testes de corrida, de sessão sem a hora, de credencial já revogada, de outro emissor e de code antigo são de caracterização, provados pelas mutações.
- **Revisões:** `security-auditor` e `arquiteto` no plano; `security-auditor` e `adversarial-reviewer` no diff e em dois deltas, sem achado aberto no código em `b16ceda`.
- **CI no `b16ceda`:** 846 testes passaram (run 52320962134).
- **Mutações:** 37 sobre o `b16ceda`, PRs #522 a #558 (fechados). Todas caíram nos testes previstos; a de ordem das listas (#529) derrubou também `test_a_newer_event_still_cuts_after_an_older_one`, fora da previsão.
- **Keycloak real:** conferido no 26.8.3 só o código anterior às correções das revisões; o leitor final não.
- **Não verificado:** a versão final contra um Keycloak real, o `adminEventsExpiration`, o agendamento, o alerta e o caminho com TLS até a API de admin.
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** o realm (2c) e o agendamento (4) para este comando; limite por conta nas conexões.
- **Produto da vez (anchor):** um impedimento a menos no código para o portal abrir; nada foi publicado.

### 2026-12-28 — Sessão 55 (deploy, fatia 3: `arca-gateway` no conjunto)

- **Feito (arven#479):** `gateway` e `purge` no `deploy/compose.yml`, `backup.arvenhub.com` no proxy, `gateway.env` e `purge.env` no `preparar.sh`, e o ensaio com um Garage descartável. O CI constrói o gateway do commit `19d5cd6` do arca. **Nada foi publicado.** Detalhes em "Como a 3 ficou" do [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md).
- **Decisão do dono:** o `403` com corpo grande chega como `502`; fica registrado como limite, com item a abrir no arca.
- **Fora do plano:** `ARCA_GATEWAY_TRUSTED_PROXIES` fica no `compose.yml`, ao lado do IP fixo do proxy, e não no arquivo que o `preparar.sh` gera; o Garage é um `docker run` do próprio teste, ligado à rede `s3`, sem arquivo de override.
- **Rodada vermelha (`3229791`, só testes):** 65 falhas, todas por asserção. **O teste mudou depois dela** (a checagem da trava, as recusas com corpo grande, a soma da cota, as redes, os nomes do `preparar.sh`, os logs do primeiro gateway e o `410`): a versão final não teve rodada vermelha medida.
- **Revisões:** `security-auditor` e `adversarial-reviewer` sobre o `70de739`, sem crítico. Os importantes corrigidos: a cota depois de recriar passava com o ledger vazio; os logs do primeiro contêiner do gateway não eram conferidos; nenhum teste fixava as redes do gateway; o README errava as linhas da faixa e a rotação da chave.
- **2ª leitura (delta `70de739..359806a`):** sem crítico. O auditor achou que `docker compose restart` mantém o ambiente antigo, e uma chave retirada seguiria aceita; corrigido no README, com outras ressalvas dos dois. Esse último texto não foi relido.
- **CI no `359806a`:** `deploy` verde (run 52312074501).
- **Mutações:** 9 sobre o `359806a`, arven#513 a #521 (fechados), todas caíram no `Deploy` pelas falhas previstas. A do buffer de envio ligado só derrubou a linha de configuração: nenhum teste vê o efeito. A do gateway na rede `web` também derrubou o balde por cliente. A soma da cota antes da recriação não tem mutação própria.
- **Não aplicado:** IP fixo para o gateway escutar só na rede `backup`; teto de conexões abaixo de 60; aceitar `403` ou `502`; a trava comparada também pelo dispositivo.
- **Não verificado:** S3 de produção (inclusive a chave que não apaga e um segredo com `$`); `docker compose run --rm purge` num terminal, como o README manda; host real; TLS público; IP real; envio lento e carga.
- **Próximo:** no arca, registrar as medições no P-57 (2), no P-53 (b) e no runbook, e abrir o item do `403`; aqui, a fatia 2c (Keycloak, fonte: P-15).
- **Produto da vez (anchor):** o ensaio do CI envia e lê objetos no formato do arca por `backup.arvenhub.com`, com token do portal (nenhum backup é feito nem restaurado); falta o login e o host para um usuário pagar.

### 2026-12-28 — Sessão 54 (portal: e-mail de aviso a cada computador conectado)

- **Feito (arven#432):** a troca do `code` grava o aviso na mesma transação da credencial, e `manage.py send_notices` envia por SMTP com STARTTLS, com configuração própria (`config.settings_notices`). Migração `oauth/0006`; sem dependência nova. Contrato e limites no [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md). **Nada é enviado até o comando ser agendado.**
- **Decisões do dono:** fila e comando; o nome do aparelho não vai; remetente "Arven"; o texto manda trocar a senha e depois "Desconectar todos"; tentar até 24 h; só apagar sem enviar por recusa definitiva ou queda no envio; sem servidor, parar e não apagar; conta sem e-mail não recebe credencial.
- **Fora da decisão, reversível:** apagar também exige uma tentativa anterior.
- **Rodada vermelha:** 22 falharam e 672 passaram (run 52219733570, `584703b`). **Só a primeira versão dos testes teve rodada vermelha;** os testes que entraram com as correções das revisões são provados pelas mutações.
- **Revisões:** `arquiteto` no plano; `security-auditor` e `adversarial-reviewer` no diff e em quatro deltas. No `051a916`, os dois sem mudança de código de produção a pedir.
- **CI no `051a916`:** 774 testes passaram (run 52308560887).
- **Mutações:** 31 sobre o `051a916`, PRs #480 a #511 (fechados). Uma (#486) parou no lint e foi refeita (#511). As 31 válidas caíram nos testes previstos.
- **Não verificado:** um servidor SMTP real, TLS, entrega e spam, o agendamento, duas execuções ao mesmo tempo num PostgreSQL real.
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** revogar as credenciais ao trocar ou recuperar a senha e ao desativar a conta (não li o caminho); limite por conta nas conexões; agendar o envio na fatia 4.
- **Produto da vez (anchor):** um impedimento a menos para o portal abrir; nada foi publicado.

### 2026-12-28 — Sessão 53 (registro: TLS entre portal e banco dispensado)

- **Decisão do dono:** dispensado o TLS entre o portal e o PostgreSQL, só enquanto o banco for um contêiner no mesmo host, nas redes `internal` do `deploy/compose.yml`. Se o banco sair da máquina ou dessas redes, o bloqueio volta. Atualizados o [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md) e o P-13.
- **Só registro:** nenhum código, configuração ou deploy mudou.
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** revogar as credenciais ao trocar ou recuperar a senha e ao desativar a conta (não li o caminho). O e-mail de aviso está no arven#432, de outra sessão.
- **Produto da vez (anchor):** um impedimento a menos para o portal abrir; nada foi publicado.

### 2026-12-28 — Sessão 52 (deploy, fatia 2b: Compose com proxy, portal e banco)

- **Feito (arven#426):** pasta `deploy/` com o Compose (`nginx`, os dois processos do portal, `migrate`, PostgreSQL), o gerador de segredos e o teste do conjunto, e o workflow `Deploy`. Sem mudança no Python do portal. **Nada foi publicado.**
- **Decisões do dono:** um papel de banco que migra e outro que só usa dados; limite no proxy em `/`, `/login/callback` e `/oauth/revoke`, por IP, 60/min com rajada de 30.
- **Fora do plano:** a imagem é `nginx/nginx-unprivileged` (o plano dizia `nginxinc/`, o endereço antigo); `resolver_timeout 5s` (sem ele o proxy esperava 30 s depois de um erro de DNS, achado pelo CI no run 52217169134); `//oauth/token` responde 404 do Django, e não o JSON; o teste sobe num projeto próprio, `arven-teste`, para o `down -v` não apagar o volume real; a chave se chama `chave.pem`.
- **Rodada vermelha, sobre um esqueleto ingênuo:** 64 falhas (run 52216557007), depois de corrigir dois defeitos do teste vistos na primeira (run 52215727843). **O teste mudou depois dela:** a versão final não teve rodada vermelha medida; a prova das asserções novas são as mutações.
- **Revisões:** `arquiteto`, `security-auditor` e `adversarial-reviewer` leram o plano e o diff. No plano, o auditor achou 1 alto (o log do PostgreSQL gravaria a chave de sessão), aplicado; no diff, nada crítico ou alto. Corrigidos antes das mutações: a chave sem extensão passava pelo `.gitignore` e pelo `guard`; o teste deixava passar troca de taxa, segredo no serviço errado e o padrão da porta; a sonda do banco passava com o `papeis.sh` pela metade.
- **CI no `fdc3480`:** `guard`, `deploy` (run 52219542193), `portal` e `portal-image` verdes.
- **Mutações:** 34 sobre o `fdc3480`, PRs #436, #438, #440, #442, #444, #446 a #452 e #454 a #475 (fechados). Todas caíram no `Deploy`, pelas falhas previstas; a do método no lugar de `$request` e a do `error_log` derrubaram também outras checagens de log. Nenhuma sobreviveu.
- **Não aplicado, do auditor:** o teste procura nos logs o endereço do gateway e o dos dois clientes, não qualquer IPv4, e não os relê depois da recriação e da parada.
- **Sobrevivem, sem asserção:** `init`, `stop_grace_period`, `GRANT ... ON SEQUENCES` (provável equivalente, não medido), a sonda do banco com `pg_isready` e um `papeis.sh` que falhe no meio.
- **Não verificado:** o login completo (falta o Keycloak); o IP real atrás do Docker; certificado público; host real; atualização com dados; carga; o Dependabot no ecossistema `docker-compose`.
- **Próximo (fonte: P-15):** a fatia 2c, Keycloak.
- **Produto da vez (anchor):** pré-requisito do deploy; nada foi publicado.

### 2026-12-28 — Sessão 51 (portal: cabeçalhos de segurança nas páginas de erro)

- **Feito (arven#431):** um middleware, o primeiro da lista, põe nas respostas que não passam por `page` (400, 403, 404, 500, token e revogação) os cabeçalhos das nossas páginas, sem trocar o que a resposta já escolheu. A recusa de formulário fora do `authorize` virou uma página em português com "Voltar ao início". Fecha um item "impede abrir" do [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md).
- **Decisões do dono:** só a recusa muda de texto (400, 404 e 500 seguem as do Django, em inglês); o link para o início, depois de o revisor achar que recarregar a recusa reenviava o mesmo formulário.
- **Rodada vermelha:** 7 falharam e 630 passaram, sobre os testes da 1ª versão. O link, o 200 da revogação e a CSP do `authorize` entraram depois, com o código pronto; quem os prova são as mutações.
- **Mutações (#433 a #435, #437, #439, #441, #443, #445 e #453, fechados):** 9 de 9 caíram nos testes previstos: sem o middleware; em 2º na lista; sobrescrevendo; só de 400 para cima; sem o `nosniff`; recusa do Django; recusa com 200; sem o link; `authorize` sem a política dele.
- **Revisão:** `security-auditor` e `adversarial-reviewer` sem achado crítico, alto ou médio de segurança, e releram o delta.
- **Não verificado:** as páginas num navegador; os cabeçalhos na imagem atrás do `gunicorn`; um `Content-Type` que o Django não lê vira um 500 do `gunicorn`, sem os cabeçalhos (lido na fonte, não reproduzido).

### 2026-12-28 — Sessão 50 (portal: nome do aparelho na conexão e na lista)

- **Feito (arven#409):** nome opcional digitado na tela de consentimento, guardado no `code`, copiado para a credencial e mostrado em `/devices`. Migração `oauth/0005` (duas colunas, com padrão no banco); sem dependência nova. [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md), atualização da Sessão 50.
- **Decisões do dono:** digitar ao conectar, opcional; textos do campo e da recusa.
- **Achados das revisões, corrigidos:** as colunas não tinham padrão no banco (o código anterior quebraria em "Conectar" num banco já migrado), e um par substituto, que só um pedido montado à mão traz, dava 500.
- **Rodadas vermelhas, por asserção:** `3205f16`, 30 falharam (29 novos e o que lista as colunas da credencial) e 623 passaram (run 52209603324); `9b8ca51`, 3 falharam (os dois `INSERT` e o par substituto) e 666 passaram (run 52212334589). Nas duas rodadas antes dela o teste do par substituto caiu por defeito do próprio teste (o cliente de teste recodificava o corpo). Passaram de primeira os casos de nome vazio, conectar sem nome, cancelar, "Usar outra conta", as quebras na ponta, o não atribuído e o nome no relatório de erro.
- **Revisões:** `security-auditor` e `adversarial-reviewer` leram `07b16f1..ea43116` e o delta até `48caf6c`. Nada crítico ou alto. Depois disso só mudaram uma docstring e uma asserção de teste (`6bfd183`).
- **Mutações:** 16, PRs #410 a #425 e #427 a #430 (fechados); todas as 16 válidas caíram. 15 derrubaram exatamente os testes previstos; a do preenchimento derrubou um a mais, o do par substituto. Quatro tentativas (#415, #416, #417 e #429) pararam na checagem de formato, sem rodar teste, e foram refeitas. As primeiras rodaram sobre o `6bfd183` e as refeitas sobre o `7fd03c6`, que só acrescenta a `main` e o registro.
- **Não verificado:** navegador real; a migração num banco com dados; o código anterior de verdade contra o banco migrado; o log do PostgreSQL quando um `INSERT` falha.
- **Limites:** o nome fica nas credenciais revogadas e não volta ao campo depois de desconectar (ADR 0011).
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** páginas de erro; e-mail de aviso; TLS com o banco.
- **Produto da vez (anchor):** menos um impedimento para o portal abrir; nada foi publicado.

### 2026-12-27 — Sessão 48 (deploy, fatia 2a: o login sem a chave de assinatura)

Correu em paralelo com a 49, que foi mesclada antes.

- **Feito (arven#384):** duas entradas WSGI, `config/wsgi_login.py` (comando padrão da imagem) e `config/wsgi_token.py`, com rotas e configuração próprias; `config/wsgi.py` apagado. Sem migração, dependência nem mudança de workflow. [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md), item 2; P-15.
- **Decisões do dono:** dividir a fatia 2 em 2a, 2b e 2c; duas entradas, e não uma variável de papel. O plano foi aprovado depois de lido pelo `arquiteto`, que achou que o `CMD` sozinho não protegia: daí o login recusar subir com a variável da chave.
- **Fora do plano:** o login ficou com 7 rotas, e não 5 (as de aparelhos vieram da arven#343).
- **Rodada vermelha (`be7e81b`), por asserção:** 6 testes no portal (run 52202885856) e 19 falhas na imagem (52202885846), 17 delas por uma causa só, o contêiner do login morto. **Os testes mudaram depois dela** (commit `31ddc7d`, a pedido das revisões): a versão final não teve rodada vermelha própria, e quem a prova são as mutações. Final `31ddc7d`: 628 passaram (run 52206215511) e imagem aprovada (run 52206215487).
- **Revisões:** `security-auditor` (nenhum crítico, alto ou médio; 4 baixos) e `adversarial-reviewer` (nenhum crítico; 2 importantes: o teste da recusa passaria com a recusa olhando a variável errada, e o registro). Os dois leram o `1245d29`; o código de produção não mudou depois.
- **Mutações:** 15 sobre o `31ddc7d`, PRs #394 a #408 (fechados). Todas caíram; nenhuma sobreviveu. Duas previsões erraram: a recusa pela variável `KID` só cai no pytest (na imagem ela vem junto da chave), e o `settings_login` apontando para `config.urls` caiu também no teste que compara as configurações.
- **Não verificado:** o login completo atravessando os dois processos; o roteamento e a montagem dos segredos (2b); parada com pedido em voo.
- **Próximo (fonte: P-15):** a fatia 2b, Compose com `nginx`, portal e PostgreSQL.
- **Produto da vez (anchor):** pré-requisito do deploy; nada foi publicado.

### 2026-12-27 — Sessão 49 (portal: comando que apaga os codes de login vencidos)

A 48 é de outra sessão, que corria em paralelo (fatia 2a do deploy).

- **Feito (arven#383):** `manage.py purge_authorization_codes` apaga os codes com mais de 24 h. Sem migração nem dependência nova. [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md), atualização da Sessão 49.
- **Decisão do dono:** apagar todos depois de 24 h, usados ou não, sabendo que o reuso de um code apagado deixa de revogar a credencial.
- **Fora do plano (achado dos dois revisores, só reduz risco):** o expurgo pula o code travado (`SKIP LOCKED`), para não esperar nem entrar em deadlock com "Desconectar todos". O deadlock é hipótese, não reproduzido; a espera até o `lock_timeout` foi.
- **Rodadas vermelhas:** `fe85ba0`, 8 falharam (7 por asserção, 1 por `DoesNotExist`) e 610 passaram (run 52202750607); `fbbec35`, 1 falhou por `LockNotAvailable` e 618 passaram (run 52203328431). Passaram de primeira: nada a apagar, o reuso dentro das 24 h, e o teste dos lotes reescrito depois da revisão (só as mutações o provam). Final `124a059`: 619 passaram (run 52203811301).
- **Revisões:** `security-auditor` e `adversarial-reviewer` leram o diff e o delta; nada crítico, alto ou médio de segurança. O "importante" do delta era a formatação, que derrubou o CI antes dos testes.
- **Mutações:** 9 sobre o `124a059`, PRs #385 a #393 (fechados), todas derrubaram exatamente os testes previstos. O valor `BATCH = 1000` não é coberto.
- **Não verificado:** o comando contra um banco com volume; a disputa real entre o expurgo, a troca e "Desconectar todos".
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** agendar o comando (fatia 4); páginas de erro; e-mail de aviso; rótulo.
- **Produto da vez (anchor):** menos um impedimento para o portal abrir; nada foi publicado.

### 2026-12-27 — Sessão 47 (portal: aparelhos conectados e "Desconectar todos")

A 46 é de outra sessão, que corria em paralelo (imagem do portal, arven#342).

- **Feito (arven#343):** `/devices` lista os aparelhos conectados, desconecta um ou todos. Sem migração nem dependência nova. [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md), atualização da Sessão 47, com o que ela não faz.
- **Decisões do dono:** sem rótulo nesta fatia; "todos" encerra as outras sessões e mantém a atual, com confirmação; os textos das telas. Depois da revisão: o botão "Desconectar todos" aparece também com a lista vazia (o plano dizia o contrário).
- **Rodadas vermelhas, por asserção:** `0f83f83` 26 falharam e 569 passaram (run 52185992811); `212f603` 3 e 598 (run 52198681864); `1d0f72f` 1 e 601 (run 52199802898). Passaram de primeira, e só as mutações os provam: a recusa sem CSRF, o formulário com CSRF, o corte à frente do relógio e o corte gravado durante a espera pela trava. Final `d507aea`: 602 passaram (run 52200010171).
- **Revisões:** `security-auditor` leu o plano (1 médio, corrigido antes do código) e o diff até o `d507aea` (1 médio na minha própria correção, fechado); `adversarial-reviewer`, o diff até o `d507aea` (nenhum crítico; os importantes fechados). Nada crítico, alto ou médio em aberto.
- **Mutações:** 20 sobre o `d507aea`, PRs #354 a #378 (fechados), todas derrubaram algum teste. Em 18 caíram exatamente os previstos. Na d13 caiu um a mais (a mesma sessão derrubada, na lista depois de "todos"). A d20 saiu montada ao contrário (botão só com a lista vazia) e caiu no teste da lista cheia; o caso que ela devia provar (botão escondido com a lista vazia) é a rodada vermelha do `212f603`.
- **Não verificado:** navegador real, Keycloak real, o que o Anchor mostra depois da revogação, clique duplo.
- **Próximo (fonte: ADR 0016, tabela de bloqueios):** e-mail de aviso, rótulo, apagar codes vencidos, TLS com o banco, páginas de erro.

### 2026-12-27 — Sessão 46 (deploy, fatia 1: a imagem do portal no CI)

- **Feito (arven#342):** `portal/Dockerfile`, `gunicorn.conf.py`, `.dockerignore`, o teste `portal/imagem/testar.sh`, o workflow `portal-image` (`contents: read`, não publica nada) e o Dependabot de `docker`. Dependência nova: `gunicorn` 27.0.1. [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md), P-15.
- **Decisões do dono:** `gunicorn`; corrigir neste PR o `Referer` que o CSRF do Django gravava no log. Essa correção (`config/settings.py` e `apps/oauth/authorize.py`) está fora do plano da fatia.
- **Rodadas vermelhas, por asserção:** `09d0e7a`, esqueleto, 22 falhas na imagem (run 52185687348); `529030b`, 3 testes no portal e 3 falhas na imagem (runs 52199076626 e 52199076637). Os três casos dos avisos do `gunicorn` em `test_server_log.py` passaram de primeira (o filtro já existia), e as buscas por IP e por pedido malformado na imagem não caíram no vermelho: são as mutações que os provam. Final `d97cbf7`: 575 passaram (run 52199452101) e imagem aprovada (run 52199452126), 175100795 bytes, `docker stop` em 0 s com código 0.
- **Revisões:** `security-auditor` (0 críticos, 0 altos, 2 médios e 5 baixos) e `adversarial-reviewer` (0 críticos, 5 importantes: os 3 de teste corrigidos, os 2 de prazo no P-15). Os dois releram até o `d97cbf7`, sem crítico nem importante. A auditoria e a checagem nova acharam dois defeitos reais: o `Referer` no log e o `/venv/.lock` gravável pelo processo.
- **Mutações:** 15 sobre o `d97cbf7`, PRs #344 a #353, #355, #357, #359, #361 e #363 (fechados). Todas derrubaram o previsto; nenhuma sobreviveu. A do conteúdo de `/app` é impura (o `COPY . .` sozinho a derrubaria); na do socket em `/tmp`, o `Portal` caiu no lint (S108), e a prova é a imagem.
- **Não verificado:** TLS e proxy reais; parada com pedido em voo; login de ponta a ponta; as exclusões de `.env`, `.pem` e `.key` do `.dockerignore` (o checkout do CI não tem esses arquivos); pacotes Debian da imagem base.
- **Próximo (fonte: P-15):** a fatia 2, proxy, portal, Keycloak e banco.
- **Produto da vez (anchor):** o portal agora sobe como contêiner testado; nada foi publicado.

### 2026-12-27 — Sessão 44 (portal: limite de taxa no começo do login)

Número reservado para esta sessão enquanto a 45 corria em paralelo, e a 45 foi mesclada antes.

- **Feito (arven#324):** app `portal/apps/throttle` (o limitador saiu de `apps.oauth`) e limite no começo do login. Duas migrações: `throttle/0001` cria a tabela, `oauth/0004` apaga a antiga. Sem dependência nova. [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md), atualização da Sessão 44.
- **Decisões do dono:** app novo; 60 logins por endereço a cada 10 min; texto do 429; não contar `/` nem a volta do emissor. Depois da auditoria: recusar no mesmo PR o pedido que não é uma página.
- **Fora do plano:** o 403 (`Sec-Fetch-Dest`, decidido pelo dono) e a recusa da pré-carga (`Sec-Purpose`), que eu apliquei a partir do achado baixo do `security-auditor`: só recusa mais pedidos, é reversível.
- **Rodadas vermelhas, por asserção:** `07d17da` 11 falharam e 551 passaram (run 52162983625); `4472235` 4 e 563 (run 52171111809); `fa0760d` 2 e 567 (run 52171703682). O controle do balde do `token` e a navegação normal passaram de primeira, e os reforços pedidos pela revisão também: são as mutações que os provam. Final `4612ec7`: 569 passaram (run 52171894143).
- **Revisões:** `security-auditor` (nenhum crítico nem alto; 1 médio e 1 baixo corrigidos, os outros no P-13) e `adversarial-reviewer` (nenhum crítico; 2 importantes de prova, um fechado por teste e o outro pelas mutações), os dois até o `4612ec7`. Revisão de arquitetura, feita por mim sobre o `5d9545d`: sem ciclo, nada crítico nem importante.
- **Mutações:** 16 sobre o `4612ec7` (569 testes), PRs #326 a #341 (fechados). Todas derrubaram os testes previstos; no #328 e no #329 caiu um teste além dos previstos.
- **Não verificado:** navegador real, inclusive a abertura pelo Anchor; dois clientes atrás de um proxy real; volta da migração em banco com linhas; Keycloak real.
- **Próximo (fonte: P-13 e P-15):** o e-mail de aviso, o realm e a fatia 1 do deploy.
- **Produto da vez (anchor):** fecha um bloqueio de deploy do portal; nada subiu.

### 2026-12-27 — Sessão 45 (deploy: ADR 0016, só documento)

- **Feito:** [ADR 0016](adr/0016-deploy-em-um-host-com-docker-compose.md) e P-15. Nenhum código, CI, contêiner, DNS ou gasto.
- **Decisões do dono:** hospedar em outro computador de casa ou outra VM, ainda por decidir; ensaiar antes de pagar; o plano do ADR aprovado.
- **Revisões do plano:** `arquiteto` (sem crítico, 9 importantes) e `security-auditor` (0 críticos, 4 altos, 9 médios), incorporados. Divergência: certificado do ensaio por CA própria, não por Let's Encrypt via DNS.
- **Conferido na doc oficial:** padrões do `nginx`, Docker com `ufw`, caminhos do Keycloak, ausência de política de bucket no Garage. **Nada foi executado.**
- **Próximo (fonte: ADR 0016 e P-15):** a fatia 1, imagem do portal no CI.
- **Produto da vez (anchor):** o caminho até o ar agora está escrito; nada subiu.

### 2026-12-27 — Sessão 43 (portal: `/oauth/authorize` com consentimento)

- **Feito (arven#298):** `GET` e `POST /oauth/authorize`, o login voltando ao pedido, e a criação do `code` sob a trava da conta. Sem migração e sem dependência nova. [ADR 0011](adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md), atualização da Sessão 43.
- **Decisões do dono:** textos das telas; consentimento sempre; página com o motivo e botões para quem não pode conectar.
- **Depois das revisões, decisão do dono:** o login pendente passou de 10 para 15 min, o que o anchor espera. Rodada vermelha `605d733`: 2 falharam e 548 passaram (run 52146800615).
- **Desvio do plano:** a CSP do consentimento não tem `form-action`, sem tentar no portal a variante com as origens; os revisores mediram no Chromium e aceitaram.
- **Achados corrigidos:** o relatório de erro mostrava `state` e `code_challenge` pelo `Referer`; a primeira correção apagava `RAW_URI`, que o log de acesso do gunicorn lê; dois testes não provavam a trava nem a hora da sessão.
- **Rodadas vermelhas, por asserção ou pela exceção provocada:** `3f40fd4` 102 falharam e 443 passaram (run 52141269497); `38816c8` 2 e 546 (run 52143267917); `1d526eb` 1 e 547, `KeyError: 'RAW_URI'` (run 52144309859). Passaram de primeira os testes da trava, da hora da sessão, do texto do limite, do `POST` com `redirect_uri` hostil, do id da conta no relatório e do `state` com espaço: são as mutações que os provam.
- **Revisões:** `security-auditor`, `adversarial-reviewer` e `arquiteto`; nenhum achado crítico nem alto. Os "importantes" (o arquiteto, 1; o revisor, 4 na primeira leitura e 1 na releitura) foram corrigidos, menos a medição de "Usar outra conta" no Keycloak e os limites de recarregar ou usar duas abas no login, que estão no P-13. `security-auditor` e `adversarial-reviewer` releram até o `e84894c`, já com o prazo novo; depois dele só mudou o registro.
- **Mutações:** 25 sobre o `64011db` (549 testes), PRs #299 a #323 (fechados). Todas derrubaram os testes previstos. São de antes da troca do prazo, que não foi mutada: quem a prova é a rodada vermelha `605d733`.
- **Não verificado:** Keycloak real, Firefox, Safari, gunicorn em execução.
- **Próximo (fonte: P-13):** o e-mail de aviso, o realm e o limite de taxa do login, que bloqueiam o deploy.
- **Produto da vez (anchor):** o caminho anchor → portal → credencial fecha no código; falta o deploy.

### 2026-12-27 — Sessão 42 (portal: guardar o e-mail confirmado)

- **Decisão:** o dono escolheu guardar o e-mail no portal, para a tela de consentimento do `authorize` e o aviso futuro. O `authorize` virou dois PRs; este é o primeiro.
- **Feito (arven#283):** escopo `openid email`, `Account.email` (migração `0003`, com padrão no banco). ADR 0015, item 4, atualizado.
- **Depois das revisões, decisão do dono:** no lugar do "ASCII visível, um `@`" do plano, aceitar só o `atext` da RFC 5322 antes do `@` e letras, números, ponto e hífen no domínio (recusa, entre outros, `, ; < > "`).
- **Em paralelo:** outra sessão planejou o mesmo `authorize`, com respostas diferentes (e-mail só na sessão). O dono confirmou as desta; ela parou sem escrever código.
- **Rodadas vermelhas:** `a9e0c33` 28 falharam e 387 passaram, por asserção (run 52132783339; os casos de "apaga o anterior" caíram na premissa, antes da recusa); `e2734d9` 11 falharam e 425 passaram, 10 por asserção e 1 por `IntegrityError`, o do padrão da coluna (run 52134182203). Passaram de primeira os demais casos novos dessa segunda rodada, inclusive o de duas contas: para eles a prova são as mutações.
- **Revisões:** `security-auditor` sem crítico, alto nem médio; `adversarial-reviewer` com 3 importantes (duas contas, caracteres no domínio, vírgula), aplicados; `arquiteto` sem pedido de código. Releituras do delta em `24fb1a3`: os dois aprovaram o código; depois dela só mudaram testes e registro.
- **Mutações:** 14 sobre o `32bc044`, PRs #284 a #297 (fechados). Todas derrubaram os testes previstos.
- **Não verificado:** Keycloak real; volta de versão num banco real.
- **Próximo (fonte: plano aprovado e P-13):** o `authorize` com consentimento.
- **Produto da vez (anchor):** um passo do `authorize`, que ainda falta.

### 2026-12-27 — Sessão 41 (portal: comando que libera a assinatura do backup)

- **Problema:** só os testes criavam `BackupSubscription`; quem pagasse não poderia ser liberado sem o shell do Django.
- **Feito (arven#254):** `manage.py backup_subscription grant|end|show`. Sem migração e sem dependência nova. Errata no ADR 0011 (reassinar grava data nova) e atualização do ADR 0007 (comando no lugar do admin).
- **Decisões do dono:** toda liberação tem data, a no máximo 400 dias; reduzir fim ou cota exige `--reduce`; a saída diz "próximo token" e avisa do token já emitido.
- **Desvio meu:** o aviso sai também ao baixar a cota, e não só no `end`.
- **Rodadas vermelhas, por asserção:** `36bbf8c` 35 falharam e 165 passaram (run 52125137938); `929be2d` 10 falharam e 375 passaram (run 52127239450). Sem rodada vermelha: os 3 casos do aviso ao baixar a cota e o reforço da ordem trava, leitura e relógio, provados pelas mutações m21 a m23.
- **CI:** verde no `93d4420`, 388 testes.
- **Revisões:** `security-auditor` e `adversarial-reviewer` no `05b087e`, sem crítico nem alto; releituras no `4c6f2c0` e no `8e798d0`, sem achado aberto. Depois do `8e798d0` só mudaram testes e registro.
- **Mutações:** 27 sobre o `8e798d0`, PRs #255 a #282 (fechados). A m08 (cota 0 aceita) passou, porque a recusa de redução também diz "cota"; com o teste conferindo o texto inteiro, caiu sobre o `93d4420` (#282). A m21 não rodou na 1ª tentativa (503 ao instalar o `uv`) e caiu no rerun.
- **Em paralelo:** o arven#194 entrou na `main` durante a sessão, sem conflito.
- **Não verificado:** o comando num servidor real; a espera pela trava com duas conexões.
- **Próximo (fonte: P-13 e P-14):** o `authorize`, que precisa antes da decisão sobre o e-mail da conta.
- **Produto da vez (anchor):** dá para liberar à mão quem pagar; faltam o `authorize`, o e-mail de aviso, o cadastro no Asaas e o deploy.

### 2026-12-27 — Sessão 40 (portal: login por emissor OIDC)

- **Decisão:** o plano aprovado pelo dono. `joserfc` e biblioteca padrão, sessão de 12 h fixas, todo login pede a senha, textos curtos. Na revisão, o dono decidiu também o link "Entrar" na página de falha e manter o "Sair" levando ao emissor. [ADR 0015](adr/0015-o-portal-e-cliente-oidc-com-joserfc.md).
- **Feito (arven#194):** `GET /login`, `GET /login/callback`, `GET /`, `POST /logout`; tabela `Identity` e `Account.sessions_valid_after` (migração `0002`); quatro variáveis `ARVEN_PORTAL_*` novas, com valores de teste no `portal.yml`.
- **Desvio do plano:** a sessão guarda também o hash do `state` que entrou. Sem ele, quem falhava ao entrar e recarregava caía na conta já aberta. Um retorno velho de outro login, mesmo da mesma pessoa, agora mostra a falha.
- **Rodadas vermelhas, sem erro de compilação nem de coleta** (por asserção ou pela exceção que o teste provoca no código ainda por fazer)**:** `1fc88fc` 137 falharam e 133 passaram; `9d79804` 6 e 280; `66fb5f8` 2 e 286; `74ac96e` 3 e 329; `799666d` 2 e 330. O teste do "voltar" de sessão derrubada (`7895b4d`) entrou sem rodada vermelha; a mutação m34 o prova.
- **Revisões:** `security-auditor` no primeiro diff sem crítico nem alto, 1 médio (o "Sair" bloqueado pela CSP no Chromium); `adversarial-reviewer` achou o mesmo como crítico, mais 4 importantes; `arquiteto` sem crítico, 3 importantes (registrados no P-13). Nas releituras, nenhum crítico, alto, médio ou importante; os achados baixos viraram correção.
- **Mutações:** 34 sobre o `7895b4d` (333 testes), PRs #220 a #253, fechados. Todas derrubaram testes. Em 33 caíram os previstos; na que não apaga o login pendente (m02), o `test_a_state_works_once` não caiu (ele limpa os cookies antes de repetir, e o consumo é provado por outros 5 testes).
- **Em paralelo:** o arven#193 entrou na `main` durante a sessão; `merge` sem conflito resolvido à mão.
- **Não verificado:** Keycloak real; Firefox e Safari; o Chromium só foi usado pelos revisores, sem HTTPS real; proxy e servidor WSGI reais.
- **Próximo (fonte: P-13):** o `authorize`, que precisa antes da decisão sobre o e-mail da conta; e o e-mail de aviso.
- **Produto da vez (anchor):** o login existe no portal; faltam o `authorize`, o e-mail de aviso, a cobrança e o deploy.

### 2026-12-27 — Sessão 39 (portal: limite de taxa no `POST /oauth/token`)

- **Decisão:** o plano aprovado pelo dono. Contador no Postgres, sem dependência nova; IP só em HMAC; janela de 10 min, 30 por credencial e 300 por endereço (**hipótese, sem uso medido**); `/oauth/revoke` **sem** limite (um 429 ali deixaria viva uma credencial roubada); comando de expurgo; sem balde por /48.
- **Feito (arven#193):** tabela `RateWindow` (migração `0003`), `apps/oauth/throttle.py`, `manage.py purge_rate_windows`, 429 `rate_limited` + `Retry-After`, 503 sem endereço de cliente. Registro no ADR 0011, na tabela do ADR 0014 e no P-13.
- **Desvio do plano:** o 429 registra qual balde encheu (`ip` ou `credential`, nunca o valor), contra o "sem log próprio". Custa uma linha de log a mais por recusa.
- **Rodada vermelha** (`e5f3dff`, run 52063391830): 27 falharam e 130 passaram, por asserção; 4 dos casos de IP passaram já sobre o esqueleto. Cinco testes caíram na premissa ("o balde não encheu"), não na asserção final. **A versão final dos testes não teve rodada vermelha medida:** as revisões acrescentaram e mudaram testes (forma da credencial, prazos, limpeza, limite de idade, logs); quem os prova são as mutações.
- **CI:** verde no `6296046`, no `696763a` e no `7bce05b` (run 52065301362, 165 testes).
- **Revisões do plano:** `security-auditor` e `arquiteto`, nenhum crítico; aplicados ou registrados.
- **Revisões do código:** no `6296046`, `security-auditor` 0 críticos, 0 altos, 1 médio (dois saltos de proxy), 5 baixos; `adversarial-reviewer` 0 críticos, 3 importantes. No delta até `696763a`, os dois sem crítico: a conta do pior caso da troca estava errada no docstring (19,5 s; são 29,5 s) e um teste não provava o prazo do contador. O delta seguinte (`7bce05b`) é só docstring e testes, e não voltou aos revisores.
- **Revisão de arquitetura** (`arquiteto`, sobre o `e91cedf`, pedida depois do 1º gate, que bloqueou por ela faltar; o certo era antes das mutações): 0 críticos, 0 importantes, 7 sugestões, registradas no P-13 e não aplicadas.
- **Mutações:** 25 sobre o `7bce05b`, PRs #195 a #219 (fechados), todas derrubaram testes. Em 24 caíram os testes previstos; na do limite do IP em 301 caíram 4 dos 5 (o outro já gasta 2 pedidos do IP antes de encher o balde, erro da previsão).
- **Não verificado:** proxy e servidor WSGI reais (e o que o gunicorn faz sem `ARVEN_PORTAL_BEHIND_TLS_PROXY`, lido e não executado); várias instâncias; carga e os tempos do pior caso (tetos somados); o `SKIP LOCKED` da limpeza.
- **Em paralelo:** o arven#194 (login OIDC, rascunho, outra sessão) também mexe em `config/settings.py`; quem entrar depois resolve o conflito.
- **Próximo (fonte: P-13):** e-mail de aviso, que bloqueia deploy, e o `authorize`, que depende do login.
- **Produto da vez (anchor):** cai um dos bloqueios de deploy do portal; faltam o `authorize` com login, o e-mail de aviso, a cobrança e o deploy.

### 2026-12-26 — Sessão 38 (portal: troca do `code` pela credencial)

- **Decisão:** o plano aprovado pelo dono. **Correção da Sessão 37:** a troca do code não dependia do protótipo do Keycloak; quem depende do login é o `authorize`, que emite o code.
- **Feito (arven#171):** tabela `AuthorizationCode` (migração `0002`), `apps/oauth/exchange.py` (consumo, reuso, limite de 5 aparelhos, emissão) e o `AuthorizationCodeGrant` do Authlib com PKCE só `S256`. Respostas no [ADR 0014](adr/0014-token-com-authlib-e-chave-em-arquivo.md) e no ADR 0011.
- **Rodada vermelha** (`244f636`, run 51980214636): 24 falharam e 101 passaram, todos por asserção; 23 nos testes novos e 1 num teste antigo, pela relação reversa do modelo novo. **A versão final dos testes não teve rodada vermelha:** as revisões acrescentaram o teste da hora lida depois da trava e mudaram os do prazo estourado, do relatório de erro, do log, do reuso sem prova, do `device_id`, do `scope` e das restrições.
- **CI:** verde no `9626595` (125 testes) e no `9141ecd` (126, run 51981305942).
- **Revisões do plano:** `security-auditor`, nenhum crítico ou alto, 4 médios e 9 baixos; `arquiteto`, nenhum crítico, 4 importantes. Aplicados ou registrados no P-13.
- **Revisões do código** (`9626595`): `security-auditor`, nenhum crítico, alto ou médio, 3 baixos; `adversarial-reviewer`, 0 críticos, **2 importantes** (o teste do 503 passaria com a troca quebrada em duas transações; nada provava a hora lida depois da trava); `arquiteto`, sem importante. O delta `9141ecd` foi relido pelo auditor e pelo revisor, sem achado importante.
- **Mutações:** 20 válidas sobre o `9141ecd`, PRs #172 a #192 (fechados), todas derrubaram os testes previstos; na do consumo em transação separada caíram também os dois de concorrência, como anotado antes. A #191 não conta (mudou só a migração e o CI parou em `makemigrations --check`); a #192 a refez.
- **Não verificado:** o `anchor` real contra este portal; TLS, proxy e servidor WSGI reais; carga. Nada cria um code ainda.
- **Próximo (fonte: P-13):** o `authorize` depende do login (Keycloak); o e-mail de aviso e o limite de taxa bloqueiam deploy.
- **Produto da vez (anchor):** o portal passa a emitir a credencial que o anchor pede; faltam o `authorize` com login, a cobrança e o deploy.

### 2026-12-26 — Sessão 37 (portal: `POST /oauth/revoke`)

- **Decisão do dono:** um JWT mandado ao `revoke` responde 400 `unsupported_token_type`. O resto é o plano aprovado.
- **Feito (arven#151):** rota `revoke` com o `RevocationEndpoint` do Authlib; as conferências antes dele, comuns ao `token`, em `_serve`; revogação em um `UPDATE` (`renewal.revoke`). Respostas no [ADR 0014](adr/0014-token-com-authlib-e-chave-em-arquivo.md) e no ADR 0011.
- **Rodada vermelha** (`f6f2ba3`, run 51961395489): 12 falharam e 90 passaram, os 12 por asserção. **A versão final dos testes não teve rodada vermelha** (mudaram o corpo exato, os cabeçalhos iguais, os casos com ponto e o teste de concorrência).
- **CI:** verde no `6c147f8` e no `1e20a36` (102 testes, run 51962123086).
- **Revisões do plano:** `security-auditor`, nenhum crítico ou alto, 1 médio (dica de tipo desconhecida deixaria a credencial viva) e 7 baixos, aplicados.
- **Revisões do código** (`6c147f8`): `security-auditor`, nenhum crítico, alto ou médio, 2 baixos de documentação; `adversarial-reviewer`, 0 críticos, **1 importante** (os testes aceitavam um 200 com qualquer texto) e sugestões, aplicados. O delta `1e20a36` foi relido pelos dois, sem achado novo.
- **Mutações:** 19, sobre o `1e20a36`, PRs #152 a #170, todas derrubaram testes. 17 bateram com os nomes previstos; na do `UPDATE` sem alcance caiu 1 a mais (sem linha, não há trava para estourar o prazo); na do `InternalError` caíram 2 a mais, por cascata da conexão que a primeira falha deixa fechada.
- **Não verificado:** o `anchor` real contra este portal; TLS, proxy e servidor WSGI reais; carga; o `lock_timeout` de produção no `revoke`.
- **Próximo (fonte: P-13 e P-05):** limite de taxa antes de deploy; login e troca do code dependem do protótipo do Keycloak (Google real e servidor definitivo).
- **Produto da vez (anchor):** o logout do anchor passa a revogar a credencial no portal; faltam o login, a emissão da credencial, a cobrança e o deploy.

### 2026-12-26 — Sessão 36 (portal, fatia 2: `POST /oauth/token` de renovação e a chave)

- **Decisões do dono:** as da Sessão 35 (Authlib, PostgreSQL no CI, chave em arquivo apontado por env, fim da assinatura = fim do acesso); o plano aprovado cobre os dois PRs.
- **Feito (arven#124):** `apps/oauth/views.py` (validação antes do Authlib), `server.py` (único que importa o Authlib), `apps/entitlements/keys.py` (carga e recusas da chave, inclusive as duas de teste), `ALLOWED_HOSTS`, cabeçalho de proxy só por configuração, log. Authlib 1.9.12 e joserfc 1.8.0. [ADR 0014](adr/0014-token-com-authlib-e-chave-em-arquivo.md); erratas nos ADR 0002, 0011 e 0013 e no `SPEC.md`.
- **Rodada vermelha** (`f761b03`, run 51954689248): 21 falharam e 65 passaram, as 21 por asserção. **Os testes acrescentados ou mudados depois das revisões não tiveram rodada vermelha** (503 para host e HTTPS, limites de tamanho e de campos, `ALLOWED_HOSTS`, escopo menor, relatório de erro, corpo exato do erro, SQLSTATE).
- **CI:** verde no `c5f6ceb` (86 testes, run 51954862435), no `d769ce6` (90, run 51955618548) e no `573c787`.
- **Mutações:** 26, sobre o `573c787`, PRs #125 a #150, todas derrubaram testes. Os nomes bateram com a previsão em 25; na do corpo com `error_description` caíram 4 testes e não 5 (o `UnsupportedGrantTypeError` do Authlib não tem descrição). Não mutado: "escopo vindo do pedido" (o Authlib já recusa escopo diferente do concedido), a checagem de arquivo regular da chave, `no-store`, `csrf_exempt` e `mail_admins`.
- **Revisões do plano:** as da Sessão 35.
- **Revisões do código** (`c5f6ceb`): `security-auditor`, 0 críticos ou altos, 1 médio (sem HTTPS respondia 400, e o anchor diria que a conta foi recusada), 7 baixos; `adversarial-reviewer`, 0 críticos, 1 importante (o teste do relatório de erro passava sem `@sensitive_variables`), 8 sugestões; `arquiteto`, 0 críticos, 2 importantes (`error_description` e docs). O médio e os importantes foram corrigidos. Os dois deltas foram relidos (`d769ce6` e `573c787`), sem crítico, alto, médio ou importante.
- **Mudança minha, fora do plano, reversível:** o corpo de erro leva só `error` (o plano previa errata aceitando `error_description`), e sem HTTPS ou com `Host` fora da lista responde 503, não 400 (o plano dizia só "recusa, nada emitido").
- **Não verificado:** TLS, proxy e servidor WSGI reais; o `anchor` real contra este portal; carga. O check `portal` segue fora do ruleset. O #105 (Dependabot) também mexe no `portal.yml`.
- **Próximo (fonte: P-13 e ADR 0011):** login (`authorize` com PKCE) e a troca do code, que dependem do protótipo do Keycloak (P-05; aqui estava "P-04", errado); `revoke` e limite de taxa antes de qualquer deploy.
- **Produto da vez (anchor):** o portal responde à renovação do token que o anchor já pede; faltam o login, a emissão da credencial, a cobrança e o deploy até um assinante pagante.

### 2026-12-26 — Sessão 35 (portal, fatia 2: renovação pela credencial do dispositivo)

- **Decisões do dono (chat):** Authlib para o endpoint (fatia seguinte); PostgreSQL no CI; chave privada em arquivo apontado por variável de ambiente; **a data de fim da assinatura é quando o acesso acaba**. O plano foi dividido em dois PRs: base e regra (este) e `POST /oauth/token` com a chave.
- **Feito (arven#106):** projeto Django, `Account`, `BackupSubscription`, `DeviceCredential`, regra de assinatura, `renew`, PostgreSQL 17.11 no workflow `Portal`. Sem HTTP. Django 6.1.4, psycopg 3.3.10, pytest-django 4.14.0.
- **Rodada vermelha** (`4afbe82`, run 51889199301): 11 falharam e 53 passaram. Os testes de renovação pararam antes da recusa (na premissa positiva, ou no `assert blocked` do de concorrência), então **as recusas da renovação não foram vistas em vermelho**; as de restrição do banco foram. Testes mudados ou acrescentados depois das revisões não tiveram rodada vermelha.
- **CI:** verde no `0091c6c` (66 testes, run 51891324631) e no `e4b8062` (run 51894199567).
- **Mutações:** 17, sobre o `e4b8062`, PRs #107 a #123, todas derrubaram os testes previstos, pelo nome. Tirar o `transaction.atomic()` de `renew` não foi mutado: nenhum teste depende dele.
- **Revisões do plano:** `arquiteto` (0 críticos) e `security-auditor` (0 críticos ou altos, 6 médios), aplicados.
- **Revisões do código** (`9341490`): `security-auditor`, 3 baixos; `adversarial-reviewer`, 0 críticos, 3 importantes e 10 sugestões; `arquiteto`, 0 críticos, 1 importante. O importante comum: o comentário dos prazos era falso (por comando, pior caso 35 s); entrou `transaction_timeout`.
- **Próximo (fonte: plano aprovado desta sessão):** `POST /oauth/token` com Authlib e o carregamento da chave (recusando as duas chaves de teste, P-11).
- **Produto da vez (anchor):** a regra que decide se um assinante renova o token do backup existe e tem teste; ainda falta o endpoint, a chave, o login, a cobrança e o deploy.

### 2026-12-22 — Sessão 34 (portal, fatia 1: o emissor do token do backup)

- **Decisões do dono (chat):** começar o portal pela emissão do token; o token vale **3540 s**, não 3600 (errata no ADR 0009: com 3600, o gateway com o relógio 1 s atrás recusaria todo token novo); **dispensado** o bloqueio do P-08 por P-04/P-05, que seguem abertos.
- **Feito:** `portal/` (Python 3.14, `uv`, PyJWT 2.15.1), `apps/entitlements/issuer.py`, testes com dois vetores gerados pelo `openssl` (`project/vetores/entitlement_token.py`), workflow `Portal`, Dependabot de `uv`, ADR 0013 e P-11.
- **Prova contra o gateway:** o `Verifier` real aceita os dois vetores de `now-60` a `exp-1` e recusa em `now-61` e em `exp` (arca#734, CI verde no `d2a3e71`, run 51215288248).
- **Rodada vermelha** (`c35f0ac`, run 51214490137): 45 falharam e 1 passou (o da imutabilidade, que o esqueleto já cumpria). 13 casos de "aceita" caíram no desempacotamento do helper (`ValueError`), não na asserção. Os testes acrescentados depois pelas revisões (conta diferente, conjunto de escopos, cota do `backup:ro`, UUID v6 e v8) **não tiveram rodada vermelha**; a prova deles são as mutações.
- **CI:** verde no `9800997` (51 testes, run 51216304272).
- **Mutações:** 32, sobre o `9800997`, PRs #72 a #103, todas derrubaram testes, com os nomes previstos; na que remove `algorithm=` caíram 19 (a previsão dizia 18, erro de contagem).
- **Revisões do plano:** `arquiteto`, 0 críticos, 5 importantes e 7 sugestões; `security-auditor`, nenhum crítico ou alto, 4 médios (o dos 3540 s entre eles). Os importantes e os médios foram aplicados.
- **Revisões do código** (`0f53606`): `security-auditor`, nenhum crítico, alto ou médio, 5 baixos; `adversarial-reviewer`, 0 críticos, **2 importantes** (errata e registro ainda ausentes; aceitação pelo gateway sem prova), resolvidos neste PR e no arca#734, e 6 sugestões. Ficaram para depois a S5 (mypy e `concurrency`) e o D4 (`pygments`).
- **Retomada (2026-12-23; a sessão anterior parou antes do fechamento):** o arca#734 foi mesclado (`01f479f`) e os dois literais de `tests/token.rs` na `main` dele são iguais aos de `test_issuer.py` (comparados por script). Corrigidos o docstring do teste, que dizia que o teste do arca "muda junto" (nada liga as cópias), o P-11 e o ADR 0013 (são duas chaves de teste públicas, não uma; achado B3 do `security-auditor` no arca#734). A recusa delas no código fica para a fatia que carregar a chave: o plano deixa isso fora. P-12 aberto (regra do `device_id` mudou com o anchor#1275). Só docstring e docs depois das releituras de `0f53606..33816ef`.
- **Não feito:** o check `portal` não é obrigatório no ruleset (só o `guard`), então um Portal vermelho não bloqueia merge; `mypy` e `concurrency` no workflow ficaram para a fatia 2; o `pygments` 2.21.1 (dependência do `pytest`, só teste) era muito recente quando foi travado.
- **Não verificado:** diferença de relógio entre hosts reais; se o Dependabot de `uv` atualiza o `pyjwt[crypto]` com o lock.
- **Próximo (fonte: ADR 0011 e P-08):** Django com conta, credencial de dispositivo e `/oauth/token` de renovação.
- **Produto da vez (anchor):** existe o código que emite o token do backup pago, aceito pelo gateway em teste. Ainda falta conta, renovação, login, cobrança e deploy.

### 2026-12-22 — Sessão 33 (ADR 0011: o que o login do anchor fixou; só docs)

- **Feito:** atualização no ADR 0011 com o host do gateway (`backup.arvenhub.com`), o caminho `/callback`, os parâmetros do `authorize`, a regra do `device_id` no cliente e o pedido de um identificador legível da conta (anchor#1198).
- **Não feito:** nenhum código no arven; o portal não existe.
- **Aberto, do dono:** o identificador de exibição da conta.

### 2026-12-21 — Sessão 32 (ADR 0011: caminhos do portal e `client_id`; só docs)

- **Feito:** o item 1 do ADR 0011 passa a fixar `/oauth/authorize`, `/oauth/token`, `/oauth/revoke` e `client_id` `anchor-desktop` (escolha do dono ao planejar a renovação do token no anchor, anchor#1172).
- **Não feito:** nenhum código no arven; o portal não existe.

### 2026-12-21 — Sessão 31 (ADR 0011 aceito pelo dono; P-09 resolvido; só docs)

- **Pedido:** sessão aberta no anchor (produto da vez): o contrato de login e token travava a config remota do backup. O dono recebeu um resumo do ADR 0011 com sugestões para os pontos em aberto e aprovou ("manda bala").
- **Feito:** ADR 0011 passa a **aceito**, com o item 12 (e-mail de aviso, rótulo digitado sem IP, reset por e-mail aceito na v1, sem prazo absoluto, regra de vínculo no mesmo ADR); seção "Consequências" atualizada quanto ao anchor; P-09 marcado resolvido.
- **Ressalva dita depois do resumo, escrita no item 12 (c):** a sugestão sobre o reset só falava do conteúdo cifrado; quem toma a conta também pode pedir token `backup:rw` e gravar (não apaga nem troca objeto; um manifest forjado trava backup, lista e restauração).
- **Revisão:** `security-auditor` sobre o delta (head `f5da1a2`): 0 críticos, 2 médios, 5 baixos; relatório no scratchpad da sessão (`arven0011/`, não versionado). Aplicados os de texto. **Decidido pelo dono depois do relatório:** manter o reset de senha por e-mail na v1, já sabendo da trava por manifest forjado; mandar o e-mail de aviso também quando uma credencial nova substitui a do mesmo `device_id`.
- **Não feito:** nenhum código; nada executado; as correções depois do relatório não voltaram ao auditor.
- **Próximo (fonte: ADR 0011, "Consequências"):** no anchor, a config remota e o provedor de token contra provedor falso; o portal depende do P-05.

### 2026-12-21 — Sessão 30 (ADR 0012 proposto: o login de pessoas nos produtos web vive no arven; só docs)

- **Pedido:** o dono quer o MixRoom (organizador de partidas de CS2, repo novo) e o bahazar sem login próprio: toda autenticação aqui. Produto da vez (anchor): nada.
- **Feito:** `project/adr/0012-login-de-pessoas-nos-produtos-vive-no-arven.md` (proposto; nome trocado de "todo-login-do-ecossistema" depois da 2ª leitura), linha em `SPEC.md` (Identidade), seção em `OVERVIEW.md` e o item P-10 no `PENDING.md` (contrato de login para produtos web).
- **Revisão:** `security-auditor` (7 importantes) e `arquiteto` (6 importantes) leram o ADR em `85fe0da`; relatórios literais no scratchpad da sessão (`adr0012/relatorio-*.md`, não versionados). Aplicados nesta versão: escopo reduzido a login de pessoa (fora: credenciais de máquina, P2P, TruthID, senhas de cifra no cliente, contas externas, operador do polis); inventário corrigido (polis, trellis, truthid/site); "não há contrato" trocado por "há direção"; provedor falso como outro processo com recusa em produção; seção de riscos aceitos; origem do `account_id` só por `id_token`. **2ª leitura (delta `85fe0da..431863a`): sem crítico; 6 importantes de cada.** Aplicados na versão seguinte: emissor em dois tempos (subida e cada login) e fixo em `conta.arvenhub.com` na Arven Labs; chave (`iss`, `sub`); exclusão "apaga ou desvincula" (**mudança minha, fora do pedido literal, reversível**: apagar é impossível no bahazar, FK `PROTECT` e ledger append-only); sessões encerradas pelos eventos de segurança; Back-Channel Logout não serve para exclusão; operador do polis sem ser exceção genérica; Warden no inventário; arquivo renomeado. **Decidido pelo dono depois (2026-12-21, perguntas de opção, ambas "Recomendada"):** staff dos produtos web só por OIDC, sem senha local; o hub do Warden fica fora por enquanto. **3ª leitura (delta `431863a..7f366f3`): nenhum crítico; 2 importantes do arquiteto (checagem de discovery na subida contradizia a disponibilidade; staff não registrado no bahazar) e 1 do auditor (a regra do staff nomeava só o `ModelBackend`, e o backend do allauth herda dele e autentica por senha), mais um resíduo médio (igualdade com o emissor fixo só em teste, não na subida) e redação. Todos aplicados no commit seguinte. Critério de parada: o delta desse commit é só texto de regra já decidida e NÃO voltou aos revisores ("não relido", dito em destaque).**
- **Decisões do dono (2026-12-21, perguntas de opção, ambas "Recomendada"):** (1) self-host: cliente OIDC com emissor configurável; (2) `account_id` global entre produtos, com risco de correlação aceito e exclusão propagada no P-10 (alternativa descartada: id por produto).
- **Registros irmãos (PRs em rascunho):** ADR 0025 do bahazar (bahazar#1692); repo MixRoom com ADR 0001 (mixroom#1).

### 2026-12-21 — Sessão 29 (ADR 0011 proposto: contrato de login, emissão e renovação do token do backup, P-09; só docs)

- **Pedido:** o dono seguiu a recomendação da abertura (escrever o ADR do contrato do P-09, que destrava a fatia (ii) do ADR 0013 do anchor). Produto da vez (anchor): destrava o backup remoto, não entrega nada ao usuário sozinho.
- **Dispensa de bloqueio registrada (2026-12-21, resposta à pergunta de opção, escolha "Dispensar e escrever agora (Recomendada)"):** o ADR 0007 e a Sessão 28 mandavam o ADR do P-09 só depois das validações de P-04/P-05 (4ª rodada do Keycloak). **Continua pendente:** Google real e 4ª rodada do Keycloak; cadastro PF no Asaas (P-04); reset de senha por e-mail aceito ou não.
- **Decisões do dono (2026-12-21, perguntas de opção, todas "Recomendada"):** credencial de renovação **fixa e revogável**, **90 dias** sem uso, **5** credenciais por conta, host **`conta.arvenhub.com`**.
- **Feito:** `project/adr/0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md` (status **proposto**): OAuth 2.0 com código, PKCE e loopback (RFC 6749, 7636, 8252); regras da `redirect_uri`; consentimento; `device_id`; credencial opaca com hash; erros; revogação; obrigações do servidor e do cliente; pré-condição do portal (fluxo próprio de vínculo). `PENDING.md` (P-09) atualizado. **Correção de fato em 4 lugares do arven** (`PENDING.md`, ADR 0007 em 3 pontos, `SESSIONS.md` Sessões 26): a frase "a separação 401/403 do `HubStore` é pedido ao arca, P-50" é falsa (conferido em `origin/main` do arca `a134271`); a cópia do ADR 0013 do anchor ficou como pendência dele.
- **Revisão:** `security-auditor` (2 leituras) e `arquiteto` (1 leitura) sobre o ADR, relatórios literais no scratchpad da sessão (`adr0011/relatorio-*.md`, não versionados). A **2ª rodada de correções (N1, N2, N3 e sugestões) não voltou aos revisores**. **Não aplicado:** mover a "Pré-condição do portal" para ADR próprio (o `arquiteto` pediu); **o dono ainda não decidiu isso** (eu disse ao auditor, por engano, que já estava decidido; o ADR registra corretamente como pergunta aberta).
- **Divergências assumidas, do dono:** credencial fixa não cumpre o RFC 9700 §2.2.2 (os dois revisores discordaram; registrado no ADR item 7) e diverge do "rotável" do ADR 0007.
- **Não verificado:** nada executado; RFC 7009 e 7636 não lidos; reuso do `reqwest` do anchor com `form` não conferido.
- **Próximo (fonte: o ADR 0011 e o P-09, lidos nesta sessão):** o dono lê o ADR e decide (a) aceitar como está, (b) a Pré-condição em ADR próprio, (c) rótulo e IP na lista de credenciais, (d) reset por e-mail; depois, abrir item no anchor (obrigações do cliente, item 4a) e no arca se a separação 401/403 for necessária.

### 2026-12-20 — Sessão 28 (3ª medição do Keycloak, P-05/P-09: fluxo próprio de vínculo; só docs)

- **Pedido:** o dono escolheu "Fluxo próprio (Recomendada)" para o vínculo por e-mail; esta sessão mediu se ele cumpre o ADR 0003. Produto da vez (anchor): nada direto; destrava o ADR do P-09.
- **Feito:** medição descartável na VM (Keycloak 26.8.3, PostgreSQL 17.12, Mailpit v1.35.1, mock 8.0.0; `down -v` e conferido sem sobras). Relatório no repo do workspace: `docs/pesquisa/arven/2026-12-20-prototipo-keycloak-3.md` (#542). Nenhum código nem ADR mudou; o `PENDING.md` (P-05) foi atualizado.
- **Resultado:** o fluxo próprio pede a senha para vincular e não manda e-mail de vínculo (R1, R2a); no fluxo padrão com SMTP, o link confirmado pela vítima em outro navegador deixou o atacante vinculado e uma sessão nova dele foi redirecionada ao app sem senha (R3/R3b); com `verifyEmail=true` o registro não guarda a senha de quem registrou (R2b), mas o `UPDATE_PASSWORD` fica pendente sem dono; força bruta bloqueou depois de 40 falhas rápidas, causa não separada (R5).
- **Revisão:** `adversarial-reviewer` e `security-auditor` leram o relatório; achados aplicados (a afirmação "cumpre o ADR 0003" ficou restrita à regra de vínculo; R3b ficou "redirecionada ao app", sem "entrou como a vítima"). **O delta posterior aos revisores não voltou a eles; os relatórios literais não foram salvos em arquivo.** O diff do compose do `kc3` (2 linhas) não foi reenviado ao auditor.
- **Não medido:** Google real, reset de senha por e-mail, troca de e-mail no "Review profile", `kc_action=idp_link` com 2 IdPs, IdP novo herdando o fluxo, a 26.8.2, `code` e titular do R3b.
- **Aberto, seu:** cliente OAuth do Google; P-04 (cadastro PF no Asaas); decidir se o reset por e-mail é aceito.
- **Próximo (fonte: o relatório da 3ª medição e a linha do P-05, lidos nesta sessão):** 4ª rodada curta (itens do relatório); depois o ADR do P-09.

### 2026-12-20 — Sessão 27 (2º protótipo do Keycloak, P-05: o vínculo por e-mail com SMTP dispensa a senha; só docs)

- **Pedido:** o dono seguiu a recomendação da abertura (2º protótipo do Keycloak, P-05) depois de a fatia (ii) do ADR 0013 do anchor ficar bloqueada em P-04/P-05/P-09. Escopo decidido por ele: sem Google real agora, memória medida na VM com limite de 2 GiB. Produto da vez (anchor): nada direto; o arven não é o produto da vez, e a medição destrava o contrato do P-09.
- **Feito:** medição descartável na VM (Keycloak 26.8.2 em modo `start` + PostgreSQL 17.12, Mailpit v1.35.1, mock-oauth2-server 8.0.0, só `127.0.0.1`, `down -v` e conferido sem sobras; scripts só no scratchpad). Relatório no repo do workspace: `docs/pesquisa/arven/2026-12-20-prototipo-keycloak-2b.md` (#540). `PENDING.md` (P-05) e o "Não verificado" do ADR 0007 atualizados; o texto do ADR não foi mudado.
- **Resultado:** K1 registro por formulário passou (conta com `emailVerified=false`, 0 e-mails); **K2/K3: com SMTP, o vínculo por e-mail igual se completa pelo link do e-mail, sem pedir a senha** (o 1º protótipo, sem SMTP, pedia); K4 recuperação de senha passou no que foi medido; K5 só o caso do vínculo sem senha prova o anti-lockout (a senha nunca é removível pelo usuário); K6 `S256` por cliente recusa sem challenge e `plain`, com controle; K7 ~750 MiB com 3000 logins de 1 usuário (não é o servidor definitivo).
- **Revisão:** `security-auditor` leu o compose antes de subir (0 crítico/alto/médio, 2 baixos aplicados) e o relatório; `adversarial-reviewer` leu o relatório e os scripts. Achados aplicados: o relatório não usa "aprovado", K2 passa a dizer "sem senha" e "contraria o ADR 0003", K5 (a) sem valor de prova, contagem de e-mails (6 informados, 5 explicados), K7 com amostras de ~4 s e 1 usuário.
- **Não medido:** Google real, `verifyEmail=true`, força bruta, link aberto em outro navegador, "Try Another Way", ataque de registro prévio com dois atores, servidor definitivo, CVE da 26.8.2/26.8.3.
- **Decidido pelo dono em 2026-12-20 (resposta à pergunta de opção, escolha "Fluxo próprio (Recomendada)"):** vínculo por e-mail por fluxo próprio sem "Verify Existing Account By Email"; sem errata no ADR 0003. Falta medir (3ª medição na 26.8.3).
- **Aberto, seu:** cliente OAuth do Google para a medição com Google real; P-04 (cadastro PF no Asaas).
- **Próximo (fonte: o relatório do protótipo e a linha do P-05 no `PENDING.md`, lidos nesta sessão):** decidir o vínculo; 3ª medição curta (`verifyEmail=true`, força bruta, outro navegador, senha antiga depois do vínculo); depois o ADR do contrato do P-09.

### 2026-12-18 — Sessão 26 (revisão do ADR 0007: P-04 Asaas hospedado/manual, P-05 Keycloak condicional + Django, contorno do P-09; só docs)

- **Pedido:** o dono saiu da abertura do anchor ("seguir a recomendação" levou à fatia (ii) do ADR 0013 bloqueada em P-04/P-05/P-09) e escolheu a sessão de revisão do ADR 0007 no arven; respondeu às três opções apresentadas na Sessão 26: Asaas + checkout hospedado + liberação manual do entitlement no 1º pagante, Keycloak condicionado ao 2º protótipo, Python/Django. Produto da vez (anchor): nada (o arven não é o produto da vez); a decisão destrava a direção do contrato que libera o backup remoto pago.
- **Feito:** `project/adr/0007-cobranca-e-login-decisoes-preliminares.md` revisado (título, contexto, decisões 1–5, alternativas, consequências, não verificado, revisão): (1) P-04 — direção Asaas com **checkout/link hospedado + liberação manual do entitlement** no 1º pagante, condicionada a cadastro real de PF aprovado, leitura direta do checkout/PCI/Termos de Uso e tarifa pós-3-meses (o cartão não pode passar pelo backend; se só houver API com cartão pelo backend, reavaliar PCI antes de código); Stripe BR não escolhida agora (reabre só com resposta escrita ou CNPJ/MEI); Efí só como plano B; assinatura/webhook automáticos do Asaas depois do 1º pagante (quando entrarem, webhook é só gatilho: reconferir estado na API autenticada, allowlist de IP oficial, token em tempo constante, dedupe por id, reconciliação; a fila para após 15 falhas). (2) P-05 IdP — direção **Keycloak 26.8.2** condicionada a um 2º protótipo curto (SMTP + Google real + recuperação/anti-lockout + formulário público de registro + recusa de PKCE sem `S256` + memória no servidor definitivo); se reprovar, Kratos + Hydra exigiria protótipo próprio, sem troca automática. (3) P-05 stack — **Python/Django** com PostgreSQL próprio (banco/usuário separados do Keycloak), sem compartilhar SQLite/ledger do `arca-gateway`, Django admin como admin inicial e liberação manual do 1º pagante, emissor JWT/EdDSA do ADR 0009 com vetores de teste compartilhados com o verificador do `arca-gateway`; `site/` segue Next com export estático. (4) P-09 — contorno registrado para virar ADR do contrato: login desktop por navegador do sistema + loopback `127.0.0.1` + authorization code + PKCE `S256` (RFC 8252); o anchor não fala com o Keycloak direto; o portal autentica no Keycloak (cookies host-only) e entrega ao anchor um code de uso único curto vinculado ao PKCE, trocado no endpoint HTTPS fixo por ambiente (constante no código do anchor, sem redirect/proxy, prazos e tetos) por credencial de renovação opaca de alta entropia (hash no backend, rotável, revogável no logout e por dispositivo) + `account_id` canônico (UUID v7 minúsculo com hífens) vindo da troca/renovação e nunca decodificado do JWT; múltiplos dispositivos, limite de taxa na renovação, erros distintos (credencial inválida/revogada × conta sem entitlement, lembrando `backup:ro` pelos 30 dias após cancelar); a separação `401`/`403` no `HubStore` é ajuste do arca (P-50), não bloqueio do contrato do arven **[errado quanto ao P-50, conferido na Sessão 29: o P-50 do arca não tem esse pedido]**. (5) Mantidos das preliminares: Pix Automático fora da v1, gateway contratado por PF, gateway + tabela própria sem motor. `PENDING.md` (P-04, P-05, P-09), `OVERVIEW.md` (stack/status) e esta entrada atualizados.
- **Decisões do dono (2026-12-18, respostas às opções da Sessão 26):** Asaas + checkout/link hospedado + liberação manual no 1º pagante (recomendada); Keycloak condicionado ao 2º protótipo (recomendada); Python/Django (recomendada); o contorno do P-09 (loopback + PKCE + credencial opaca) foi proposto junto e não foi contestado. Preço e `cota` continuam em aberto.
- **Lido:** `project/adr/0003, 0004, 0007, 0008, 0009, 0010`, `project/PENDING.md`, `project/SPEC.md`, `project/OVERVIEW.md`; `docs/produto-da-vez.md`; relatórios `docs/pesquisa/arven/2026-12-07-cobranca-identidade-e-stack.md`, `2026-12-08-gateway-asaas-vs-stripe-br.md` e `2026-12-08-prototipo-vinculo-de-contas.md`; ADRs 0010/0013 do anchor (incl. `backup_arca/swap.rs` para conferir que a fatia de troca do banco já estava entregue) e 0019 do arca. **Não lido:** código do site; páginas oficiais dos gateways/Keycloak diretamente (fontes dos relatórios, não reconferidas).
- **Revisão:** `arquiteto` (somente leitura, 2026-12-18) leu as opções; achados aplicados no ADR 0007: separar a automação da cobrança (P-04) do serviço de conta/emissão (P-05/P-09), porque mesmo com cobrança manual o token de 1 h exige emissor e credencial; o webhook do Asaas não é fronteira de autorização suficiente (reconferir estado na API + allowlist + reconciliação + fila parada); cartão pelo backend conflita com o SPEC (ler checkout/PCI antes de código); escolher IdP agora com o 1º protótipo incompleto é prematuro (2º protótipo com SMTP/Google/recuperação/registro/PKCE); a Stripe não pode ser escolhida hoje; Rust não junta runtime/banco com o gateway e o ganho de lib de token é pequeno; o contorno do P-09 precisa fechar login loopback+PKCE, credencial opaca com hash/rotação/revogação, múltiplos dispositivos, limite de taxa, `account_id` entregue na troca e erros distintos (401/403 é do arca, P-50 **[errado quanto ao P-50, conferido na Sessão 29: o P-50 do arca não tem esse pedido]**); custo de reverter por decisão; Efí só plano B; preço/`cota` e validação com pagante externo seguem abertos.
- **Prova/CI:** só docs; nada executado; nenhum teste de código se aplica. `guard` no CI do PR (este registro escrito antes da leitura do CI).
- **Não verificado:** páginas oficiais do Asaas (checkout hospedado, PCI, Termos de Uso, tarifa pós-3-meses) e resposta da Stripe BR não lidas/obtidas; 2º protótipo do Keycloak não feito (SMTP, Google real, recuperação/anti-lockout, registro, recusa de PKCE, memória no servidor definitivo); CVE das versões não consultados; o `security-auditor` não leu esta revisão (só docs; o primeiro código de autenticação/cobrança exigirá leitura antes de o PR sair de rascunho, §4); o contorno do P-09 não é ADR nem contrato fechado.
- **Aberto, seu:** P-04 — cadastro real de PF no Asaas e leitura do checkout/PCI/Termos/tarifa pós-3 meses (e pergunta escrita à Stripe se quiser reabrir); preço/`cota`. Próximo passo do projeto: 2º protótipo do Keycloak; depois ADR do P-09, emissor Django (P-08) e fatia (ii) do ADR 0013 no anchor.
- **Produto da vez (anchor):** nada direto (o arven não é o produto da vez); destrava a direção de P-04/P-05/P-09 que libera o backup remoto pago.

### 2026-12-17 — Sessão 25 (ADR 0010: gatilho do ADR 0004 disparado; o anchor/backup cifrado é o 1º produto pago; só docs)

- **Pedido:** registrado neste repo o gatilho do ADR 0004 e substituí-lo pelo ADR 0010, depois de o dono responder "bora seguir" à recomendação de disparar o gatilho (o ADR 0010 do anchor, de 2026-12-13, já avisava que um ADR do anchor não dispara sozinho o gatilho aqui).
- **Feito:** novo `project/adr/0010-o-anchor-backup-cifrado-e-o-primeiro-produto-pago.md` (substitui o ADR 0004): primeiro produto pago = **anchor**, 1º serviço = backup cifrado no cliente (banco e anexos; servidor não decifra), assinatura, canal site próprio + release do GitHub; entitlement mínimo = o do ADR 0009; P-04/P-05/P-08/P-09 deixam de esperar o gatilho. `PENDING.md` (P-04, P-05, P-08, P-09 e linha do P-02), `SPEC.md`, `OVERVIEW.md` atualizados; ADR 0004 marcado como substituído; ADR 0007 anotado para revisão (não herdado).
- **Lido:** ADRs 0004, 0007, 0008 e 0009; `SPEC.md`, `OVERVIEW.md`, `PENDING.md`; ADR 0010 e 0013 do anchor e `docs/produto-da-vez.md` do workspace. **Não lido:** código (não há backend).
- **Não verificado:** só docs; nada executado; o `security-auditor` não leu; preço/`cota`, gateway (P-04), IdP/stack (P-05) e contrato do P-09 seguem abertos; o ADR 0007 precisa ser revisto.
- **Aberto, seu:** P-04 (cadastro real de PF no Asaas e resposta da Stripe), P-05 (escolher IdP/stack depois do protótipo), preço/`cota`; P-09 fecha quando P-04/P-05 fecharem; P-08 (implementação) deixa de esperar o gatilho, mas depende de P-04/P-05/P-09.
- **Produto da vez (anchor):** nada (o arven não é o produto da vez); registra o gatilho do 1º pagante que libera P-04/P-05/P-08/P-09.

### 2026-12-17 — Sessão 24 (P-09: contrato de endpoint/credencial de renovação/login; só docs)

- **Pedido:** abrir no PENDING do arven o item que o ADR 0013 do anchor (§5 e §9) manda para o contrato ausente (endpoint, credencial de renovação, login e `account_id`), depois de a abertura do anchor apontar que a fatia (ii) está parada aqui. O dono respondeu "segue a recomendação" (2026-12-17).
- **Feito:** nova linha P-09 em `PENDING.md` (Aberto desde 2026-12-17): o que o ADR 0009 deixou explicitamente de fora (endpoint de emissão/renovação, stack, gateway) e as decisões do contrato que o anchor consome — endpoint fixo por ambiente no código, HTTPS sem redirect/proxy, credencial de renovação e custo no keyring, `account_id` entregue pelo login (nunca lido do `sub`), vínculo de identidade/login e separação `401`/`403`. Não mexe em P-04/P-05/P-08 nem cria ADR.
- **Lido:** `project/PENDING.md` (P-04, P-05, P-07, P-08), `project/adr/0009-formato-do-token-de-entitlement-do-backup.md`, `project/adr/0004-nenhum-produto-cobra-ainda.md` e o `anchor/project/adr/0013-cliente-remoto-do-backup.md` (`origin/main` do anchor: linhas 20, 33 e 62). **Não lido:** o código do site; nada executado.
- **Não verificado:** só docs; o `security-auditor` não leu; o contrato em si continua indefinido (é o que o P-09 registra); `guard` no CI do PR.
- **Aberto, seu:** disparar o gatilho do ADR 0004 (registrar o anchor/backup como primeiro produto pago; o ADR 0004 manda substituí-lo) e fechar o contrato do P-09 quando P-04/P-05 fecharem; o P-08 segue esperando o mesmo gatilho para a implementação.
- **Produto da vez (anchor):** nada (o arven não é o produto da vez); é o registro da fronteira que bloqueia a fatia (ii) do ADR 0013.

### 2026-12-17 — Sessão 23 (P-08: ADR 0009 fixa o formato do token de entitlement do backup; só docs)

- **Pedido:** destravar o P-08 do arca (gateway do backup do anchor) atualizando o P-08 do arven e registrando o formato do token, depois das decisões do dono de 2026-12-16 no ADR 0019 do arca (Sessões 195 a 198: C1, I1, I2, I3, S1 a S6 e releitura do `security-auditor`).
- **Feito:** [ADR 0009](adr/0009-formato-do-token-de-entitlement-do-backup.md) e P-08 atualizado. Decisões: JWT/EdDSA só; `typ` = `arca-entitlement+jwt` como cabeçalho (não claim); `kid` obrigatório sem chave padrão; `aud` e chave distintos por ambiente, chave dedicada só a `arca-entitlement`; `sub` = `account_id` em UUID v7 minúsculo com hífens, imutável e nunca reutilizado; `exp` 1 h estrito e tolerância de 60 s só para `nbf`/`iat`; `scope` (`backup:rw`/`backup:ro`) e `cota`; rotação com sobreposição de 1 h + 60 s; `backup:ro` por 30 dias após cancelar; pior caso de corte ~2 h 08; token fora de log e de erro. Nenhum código de produto; nenhuma mudança em P-04/P-05 (gatilho do ADR 0004).
- **Não verificado:** nada executado; a forma canônica do `account_id` (UUID v7) foi escolha minha proposta e aprovada pelo dono ("manda bala"), sem medir geração/validação; o `security-auditor` não releu o ADR 0009; biblioteca de JWT e armazenamento da chave privada ficam para a implementação.
- **Aberto, seu:** nada do formato; a implementação (emissão/verificação) espera o gatilho do ADR 0004 (P-04/P-05). No arca, o P-50 pode começar o código depois deste ADR.
- **Produto da vez (anchor):** nada (o arven não é o produto da vez).

### 2026-12-09 — Sessão 22 (ADR 0008: o arven é o único dono de conta e cobrança; só docs)

- **Pedido**: revisão entre projetos (sessão do workspace, ponto 3 da 1ª mensagem do dono). Levantamento de 3 agentes de leitura (confiança média) achou 3 donos para "site mãe": este repo, `warden/site` (HOSPEDAGEM.md decisão 2, Sessão 272 do Warden, 2026-10) e `truthid/site` (esqueleto Rails com `Customer` e `Identity`). Plan mode aprovado; o dono escolheu "arven é o único dono".
- **Feito**: ADR 0008, nota no `SPEC.md` ("Sites de projeto") e este registro. Em PRs próprios nos outros dois repos: `warden` (decisão 2 e P137 riscadas com data) e `truthid` (`site/README.md` e ROADMAP: esqueleto congelado).
- **Não decide**: stack, IdP e gateway (P-04 e P-05 seguem abertos, gatilho do ADR 0004). Nada de código mudou.
- **Lido por mim**: `SPEC.md`, ADR 0004, 0006, 0007, `OVERVIEW.md`, `PENDING.md` deste repo; `warden/project/HOSPEDAGEM.md` (linha 27 inteira, seções B e A), `PENDING.md` P137 e P138 e `truthid/site/README.md`. **Não lido**: o código de `truthid/site/backend` além do tamanho dos modelos (`customer.rb` 5 linhas, `identity.rb` 24) e o `ROADMAP.md` do TruthID fora das linhas citadas.
- **Fica**: os outros achados da revisão (ECIES compartilhado, P144 do Warden, harness de E2E, Vault do TruthID, gateway do Warden como produto, rotas do hub do arca) não foram tratados aqui.

### 2026-12-08 — Sessão 21 (P-07: PKCE no Ory Hydra, só leitura)

- **Pedido**: "vamos de 1", a frente do P-07 que sobrava (conferir se o IdP deixa exigir PKCE S256). Plano aprovado em plan mode.
- **Lido** (repo `ory/hydra`, tag v26.2.0, por `gh api`; nada executado): `spec/config.json` (`oauth2.pkce` só tem `enforced` e `enforced_for_public_clients`, sem atributo por cliente); `driver/config/provider.go:106-107,678-683`; `fosite/handler/pkce/handler.go:105-117` (`validateNoPKCE`) e `:88-100` (`plain` recusado); `fositex/config.go:160-162` (`GetEnablePKCEPlainChallengeMethod` devolve `false` fixo).
- **Resultado**: no Hydra a exigência é global (`oauth2.pkce.enforced: true`), o que atende "todo cliente" do ADR 0003; o que se perde é a exceção por cliente. Registrado no ADR 0003 e no P-07 (a frase "resta conferir" foi riscada). Nenhuma decisão do dono mudou.
- **Mudança de redação minha, para o dono ver**: a cláusula "a decisão volta ao dono" falava em exigir "por cliente"; passou a dizer "em todo cliente (por cliente ou global)", porque a global cumpre a regra. Reversível; se preferir manter "por cliente", o Hydra deixa de servir.
- **Não verificado**: o Hydra não foi subido, então a recusa sem `code_challenge` é leitura e não teste (o teste por cliente do ADR continua valendo); doc publicada e outras versões não lidas; Authentik, Zitadel e Logto não lidos; a leitura do código não foi revisada por outro agente.
- **Fica**: P-07 só com a ponte do TruthID (depende do dono do truthid); P-03, P-04.

### 2026-12-08 — Sessão 20 (P-06: preparo da fatia 2, PR #49)

- **Pedido**: "pode ser fatia 2". Eu avisei que o gatilho (consulta de marca, P-03) é do dono e segue aberto; o dono escolheu "testes por variável": preparar sem virar a chave. Plano aprovado em plan mode.
- **Feito**: `layout.js` só tira o `noindex` com `SITE_INDEXABLE=1` (padrão `noindex`); os testes leem `SITE_BASE_PATH` e `SITE_INDEXABLE`; `ehLocal(valor, base)` em `helpers.mjs` recusa `//host` e `/\host`, com controle nos prefixos `/arven` e vazio. `site.yml` não mudou: o site no ar continua `/arven/` e `noindex`.
- **Prova**: caracterização, sem rodada vermelha por asserção (os testes do modo atual passam sobre o código antigo). O modo vazio e indexável foi medido no PR #50 (`mut/medicao-fatia2-vazio`, NÃO MESCLAR, fechado): `site.yml` com `SITE_BASE_PATH: ""` e `SITE_INDEXABLE: "1"`, 18 de 18 testes verdes (log lido: as duas variáveis no passo Tests).
- **Mutações pelo CI** (previsão por nome escrita antes; cada uma caiu só no teste previsto, 5 de 5): M1 `ehLocal` sem `//` (#51) e M2 sem `/\` (#52) derrubaram "controle: ehLocal recusa ..."; M3 `noindex` invertido (#53) e M4 layout que ignora a variável (#54, sobre a base de medição) derrubaram "a página só deixa de pedir noindex ..."; M5 `BASE` que cai em `/arven` (#55, base de medição) derrubou "o prefixo do site aparece ..." e "todo recurso local começa ...". Todas fechadas.
- **Não verificado**: M1 e M2 só têm prova no controle de `ehLocal` (no modo `/arven` do CI, `//host` já não casa com o prefixo); o HTML do site no ar não foi comparado byte a byte, só os testes; configuração do Pages, DNS e e-mail não foram lidos.
- **Fica para a virada** (depois do P-03): no `site.yml`, `SITE_BASE_PATH` vazio e `SITE_INDEXABLE: "1"` (mudança de CI, §4, com confirmação do dono); DNS na Hostinger e domínio no Pages (do dono); atualizar ADR 0005/0006 e o texto do `site.yml`.

### 2026-12-08 — Sessão 19 (P-07: errata no ADR 0003)

- **README e comunidade (fim da sessão)**: o `README.md` ainda dizia "só o documento de design existe" e "domínio em aberto"; o status foi reescrito com o texto que o dono aprovou. Medido: 0 alertas do Dependabot; saúde da comunidade 75% (faltam `CODE_OF_CONDUCT`, `CONTRIBUTING` e modelos de issue). Decisão do dono: não fazer `CONTRIBUTING` nem modelos de issue agora (projeto de uma pessoa, sem contribuidor externo; truthid e warden também não têm). Ideia anotada, não pedida: repo `Arven-Labs/.github` com os padrões da organização. `CODE_OF_CONDUCT` não foi perguntado (pede e-mail de contato do dono).
- **Docs dos projetos (fim da sessão, só leitura)**: o `SPEC.md` previa "subdomínios de docs dos projetos". Medido por `curl` e `gh api .../pages`: truthid publica site em `/truthid/` e docs em `/truthid/docs/intro` (Fumadocs, `deploy-docs.yml`); warden, site em `/warden/` e docs em `/warden/docs/overview/` (`site-pages.yml`); todos 200. Conclusão do dono ("pode sim"): o arven não hospeda docs, e a linha do SPEC foi riscada. Sem link de docs no hub (recomendação minha, o dono não contrariou). Nota: `/truthid/docs/intro/` com barra final dá 404 (problema do site do truthid, não do arven). Não li o `deploy-docs.yml` inteiro.

- **Pedido**: "segue a recomendação" sobre o P-07, lido como aceitar (1) e (3) da Sessão 18.
- **Feito**: errata no ADR 0003 (regra (b) fora da v1; ponte do TruthID do lado do arven como direção) e marca no P-07. Só docs.
- **PKCE (2)**: recomendei exigir S256 em todo cliente (SPEC.md:78, S7 do protótipo); o dono aprovou com "pode ser", registrado na mesma errata.
- **Não decidido**: ponte do TruthID não confirmada pelo dono do truthid. Nada medido de novo; regra (b) segue reversível após teste com Google real e SMTP.
- **P-04 (mesma sessão)**: plano aprovado em plan mode; um leitor por gateway (páginas oficiais, sem cadastro nem API), revisão adversarial do texto (2 críticos e 8 importantes, aplicados), relatório mesclado no workspace (#327). Resultado: Asaas afirma admitir PF; Stripe BR não confirma; sem custo total comparável. Nada decidido.
- **Não verificado (P-04)**: nenhum trecho conferido por mim contra a página; Termos de Uso e FAQ do Asaas, tabela completa de preços do Asaas, disputas, SetupIntent e Checkout da Stripe não lidos.
- **Fatia 1b do site (mesma sessão, PR #36)**: o dono disse que cada projeto tem site e o arven é hub. Medido: só truthid e warden têm Pages no ar (200); `usebolsai.com` é API do anchor. Decisões do dono: só projetos com site; lista direta em `page.js`; texto aprovado (frases dos sites). Plano em plan mode; testes primeiro (CI vermelho em 4: "cada projeto é um item de lista ...", o controle do detector, "os links da página são, em ordem, ...", "o texto visível é exatamente o aprovado ..."); a implementação deixou **1 teste de fora da previsão** ("em qualquer página, todo link é o do GitHub da organização ou local", em `recursos.test.mjs`, que fixava o prefixo do GitHub; achado pelo CI, `grep` só do nome da constante). Revisão adversarial do diff: **I-1** (o detector por prefixo aceitaria `import("https://arven-labs.github.io/truthid/a.js")`; virou igualdade exata, com controle) e S-1 e S-4 aplicados; S-2 (predicado de links sem fixtures) e S-3 não aplicados. Mutações pelo CI sobre `fd3dfd1` (#37 a #41, fechadas): M1 (href do TruthID trocado), M2 (sem `noopener`), M4 (sem Warden), M5 (ordem trocada) e M3 (detector por `startsWith`), cada uma caiu nos testes previstos por nome e só neles (M3 só no controle do detector).
- **Não verificado (fatia 1b)**: nenhum teste prova que os links respondem (200 só por `curl` em 2026-12-08); a fidelidade das frases é manual; `404.html` e páginas futuras dependem só do teste de links do `out/`.
- **S-2 aplicada (PR #42)**: o predicado de links virou `linksForaDaLista`, com teste de controle (9 recusados, 4 aceitos). Caracterização, sem rodada vermelha por asserção; a 1ª rodada (`5aa5ab7`) caiu por fixture minha errada (`<a>` sem atributo não casa `/<a\s/`), corrigida em `de99602`, que passou. Mutações sobre `de99602` (#43 a #46, fechadas): M1 (aceita `https://`), M2 (lista por prefixo), M3 (href vazio aceito) e M4 (local por `/`), cada uma derrubou só o teste de controle, como previsto. Sem revisor adversarial: só teste, sem produção. Limite: o detector só vê `href="..."` com aspas duplas (as outras formas são recusadas).
- **Fica**: P-07 (ponte do TruthID), P-03, P-04 (cadastro real de PF no Asaas e pergunta ao suporte da Stripe, do dono). Projetos sem site (anchor, kin, arca, nodus, trellis, polis, bahazar) entram no hub quando ganharem um.

### 2026-12-08 — Sessão 18 (P-05: protótipo do vínculo de contas)

- **Pedido**: seguir com o P-05. Plano aprovado em plan mode: Keycloak e Kratos (escolha do dono), provedor OIDC de mentira no lugar do Google e do TruthID.
- **Feito**: sete cenários (S1 a S7) nos dois, descartáveis na VM, só em `127.0.0.1`; `security-auditor` leu os composes e configs antes de subir (sem achado crítico ou médio); contêineres e redes removidos no fim. Relatório mesclado no workspace (#319, `e7825ff`), depois de uma revisão adversária que corrigiu o texto (SMTP, regra (b), mapper do Kratos, estado inicial das contas).
- **Resultado em uma linha**: sem SMTP e com o mapper usado, os dois recusaram o vínculo por e-mail igual sem sessão e vincularam com sessão aberta; **nenhum realiza a regra (b) do ADR 0003 por padrão**, o PKCE do portal do Keycloak é configuração por cliente, e o TruthID não expõe OIDC documentado. Nada foi decidido.
- **Não verificado**: cada cenário rodou uma vez; S1 do Keycloak foi pela API admin; nenhum teste com SMTP, Google real, MFA, Hydra; CVEs das versões; o texto corrigido do relatório não voltou ao revisor; o CI deste PR.
- **Fica**: P-07 (decisões do dono sobre o ADR 0003 e o TruthID); P-03 (marca); escolher Stripe ou Asaas (PF, tarifas).
- **Depois do merge do #32 (mesma sessão)**: as 4 imagens Docker da medição foram apagadas com o OK do dono (`docker rmi`, 4 de 4; disco em 10%). O dono respondeu "não sei" às decisões (1) e (3) do P-07 e pediu a minha recomendação; ela foi registrada no P-07 como recomendação, não decisão. Li `truthid/project/AUTH_FLOW.md` e `truthid/sdk/README.md` só para isso (leitura, nada alterado no truthid).

### 2026-12-08 — Sessão 17 (P-04 e P-05: decisões preliminares, ADR 0007)

- **Pedido**: "vamos de p04 e 05". O dono disse que o gatilho do ADR 0004 **não** disparou e escolheu decidir as 4 perguntas do relatório do workspace.
- **Decidido (preliminar, ADR 0007)**: cartão basta na v1; gateway contratado por pessoa física; IdP só depois de prototipar o vínculo (ADR 0003); gateway mais tabela própria, sem motor. Recomendação minha na decisão 4 (confiança média-baixa), aceita pelo dono; na 3 eu não recomendei.
- **Não decidido**: Stripe ou Asaas (PF aceita só em snippet; tarifas sem data).
- **Não verificado**: nada foi testado em instância real; li só as seções B e C do relatório (A, só pelos vereditos); o CI deste PR.
- **Fica**: P-03 (marca); escolher o gateway; tarefa de protótipo do vínculo (P-05).

### 2026-12-07 — Sessão 16 (P-06: registro defasado)

- **Pedido**: abrir o projeto e seguir a sugestão de corrigir o P-06.
- **Feito (docs)**: o P-06 dizia "falta o PR #25"; `gh pr view 25` mostra `MERGED` (2026-12-07 19:03 UTC, `dc92172`). Texto corrigido. Nada mais mudou.
- **Não verificado**: o CI deste commit; as outras linhas do `PENDING.md` (só li P-03 a P-06).
- **Fica**: P-03 (marca, do dono), que destrava a fatia 2; P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 15 (triagem do PR #25 do Dependabot e fechamento)

- **Pedido**: "triar o pr25" (`next` 16.4.6 para 16.5.0 em `/site`, grupo `site-npm`). Registro feito depois, junto do fechamento das Sessões 12 a 14.
- **Triagem**: o `package-lock.json` foi comparado antes e depois por script: 12 pacotes novos (66 no total), entre eles `@next/safe-image-optimization@0.0.5` e 11 variantes opcionais de plataforma, todos MIT, publicados pelos mantenedores da Vercel. O site usa `images.unoptimized`, então o pacote novo não é usado no export. Conferidos também scripts de instalação, URLs `resolved`, `integrity` e `npm audit`.
- **Decisão do dono**: mesclar. Mesclado como `dc92172`.
- **Verificação**: deploy do `Site` verde para `dc92172` e página no ar em `arven-labs.github.io/arven/` (Sessão 14 já cita o deploy verificado).
- **CI das sessões 12 a 14**: #26 e #27 mesclados com `guard` verde (#26: `32a7ec9`). O #28 ficou `BLOCKED`: o run do `guard` terminou em `startup_failure` (47900855680, não reexecutável) e o reabrir/commit vazio não disparou outro. Depois que o GitHub se recuperou, o `guard` rodou no `35e6075` (run 47902815815, sucesso) e o #28 foi mesclado (`d774a13`). Causa do `startup_failure` desconhecida; não usei `--admin`.
- **Não verificado**: causa do `startup_failure`; o ajuste do relatório depois da revisão adversária (commit `3be0d61` do workspace) não voltou ao revisor; o pacote `@next/safe-image-optimization` não foi lido além dos metadados do registro.
- **Fica**: P-03 (INPI e TMview, do dono), que destrava a fatia 2 e o domínio; e-mail por encaminhamento; as 4 decisões do relatório de P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 14 (P-04 e P-05: só pesquisa)

- **Pedido**: "p04 e p05"; o dono escolheu **só pesquisar, sem decidir nada**, e "nenhum produto cobra ainda". O gatilho do ADR 0004 **não** disparou.
- **Feito**: PR #27 (ADR 0006) e #25 (`next` 16.5.0) já mesclados antes, com o deploy verificado. Relatório de pesquisa no repo do workspace (PR masterlxz/workspace#308): IdP, gateways BR e motores de cobrança, com a medição por `gh api` e a revisão adversária aplicada. Este PR só põe o ponteiro em P-04 e P-05.
- **Resultado em uma linha**: os três vereditos são "não sei", com confiança baixa; não achei entitlement assinado e verificável offline em nenhum motor, nem integração pronta com Asaas ou Pagar.me; as 4 decisões que são suas estão no fim do relatório.
- **Não verificado**: nenhum fluxo foi testado em instância real; tarifas, PF/PJ e Pix Automático de Pagar.me e Mercado Pago vêm de resumo de página; o Lago, se entitlements é só Premium, ficou sem prova.
- **Fica**: o PR do workspace (dono mescla); P-03 (INPI e TMview); e-mail por encaminhamento; fatia 2 do site.

### 2026-12-07 — Sessão 13 (ADR 0006: o site mãe)

- **Pedido**: o dono mandou registrar o merge do site e, depois, o ADR (PR #26 mesclado em `b44c7c5`).
- **Feito (docs)**: ADR 0006 (`adr/0006-site-mae-nextjs-estatico-em-site.md`): Next.js com export estático em `site/`, Pages por Actions, alternativas descartadas e limites dos testes. Complementa o ADR 0004; a fatia 2 (domínio) continua no P-06 e no ADR 0005.
- **Não verificado**: o PR #25 do Dependabot (`next` 16.5.0) não foi lido; as alternativas Astro, Eleventy e VitePress não foram avaliadas a fundo; o CI deste commit.
- **Fica**: P-03 (INPI e TMview, do dono), que destrava a fatia 2; PR #25; e-mail por encaminhamento quando o dono quiser.

### 2026-12-07 — Sessão 12 (site mãe estático, fatia 1)

- **Pedido**: o dono escolheu a frente "site". Plano aprovado em plan mode: Next.js com export estático em `site/` neste repo, deploy por Actions, inglês, fatia 1 na URL do github.io (sem `arvenhub.com` até a consulta de marca), `noindex`, texto aprovado pelo dono.
- **Etapa 0 (medida)**: `next@16.4.6`, `react@19.3.1`, `react-dom@19.3.1` MIT; `npm audit` 0 vulnerabilidades; 54 pacotes no lock, nenhum com script de instalação, todos de `registry.npmjs.org`; SHAs das 4 actions lidos da API. O `latest` do Next é 16.5.1 (ficou o 16.4.6 do polis).
- **Rodada vermelha** (`bf32a1b`, run 47888251898): `build` passou e `Tests` falhou por asserção (6 de 12 caíram; 6 passaram sobre o esqueleto, entre eles os de recurso externo e prefixo, só provados por mutação).
- **Verde**: `eb8497f` (run 47888766592, 12 de 12) e, depois da auditoria, `74bd1e8` (run 47892989485, 15 de 15).
- **security-auditor**: sem achado crítico. I-1 (testes de recurso externo com pontos cegos) aplicado: controles com fixtures, `.css` exigido, scripts e estilos inline, `srcset`, `base`, `form`, `meta refresh`, link de todas as páginas. **Mudanças minhas, fora do plano, reversíveis:** `timeout-minutes: 10` nos jobs (um build acima disso passaria a falhar; hoje leva uns 2 min), deploy também por `workflow_dispatch` a partir da `main`, e major fora do grupo do Dependabot. I-2 (Pages desligado e ambiente sem restrição de branch) e S-6 (`sha_pinning_required` falso) são configurações do GitHub, ficaram para o dono.
- **Mutações** (base `74bd1e8`, `scripts/mutacao.sh`, PRs #15 a #24, todas fechadas): 10 de 10 caíram no passo `build / Tests`, e os nomes bateram com a tabela: M1 `noindex` → `index` (1 teste); M2 script de CDN externo (2); M3 href errado (3: os 2 previstos e `nenhuma página carrega ... de fora`, porque o href também aparece no payload do Next e o filtro de URL inline o recusa); M4 `basePath` vazio (2); M5 `h1` duplicado (2); M6 404 genérica (1); M7 texto alterado (1); M8 sem `rel noopener` (1); M9 detector sem a flag `i` (só o controle de HTML); M10 filtro inline desligado (só o controle de HTML).
- **Configurações do GitHub (feitas pela IA com o OK do dono, lidas de volta pela API)**: Pages ativado (`build_type: workflow`, HTTPS forçado); ambiente `github-pages` já aceitava deploy só da `main` (1 política, criada ao ativar o Pages; o "sem restrição" do auditor era de antes de o Pages existir); `sha_pinning_required: true` (os 5 `uses:` do repo já estavam fixados por SHA). O CI do #14 foi repetido com a regra ligada e passou (runs 47894249956 e 47894249949).
- **Merge e deploy**: o dono mesclou o #14 por squash (`11ccc66`, 2026-12-07 18:53 UTC). Na `main`, `Site` (run 47895919499: `build` e `deploy` em `success`) e `CI Private Files` (47895919610) verdes. No ar: `https://arven-labs.github.io/arven/` devolveu 200; CSS e JS de `/arven/_next/static/chunks/` devolveram 200; uma URL inexistente devolveu 404; o HTML trazia `<title>Arven</title>`, `<meta name="robots" content="noindex"/>` e `<h1>Arven</h1>`.
- **Não verificado**: o JS do framework não é varrido pelos testes de recurso externo (limite escrito no teste); o CI deste commit de registro; o PR #25 do Dependabot (`next` 16.5.0 em `/site`) não foi lido.
- **Fica**: ADR do site (próximo PR, com o OK do dono); PR #25 do Dependabot (decidir se o `next` do site acompanha o do polis, 16.4.6); P-03 (INPI e TMview, do dono), que destrava a fatia 2: domínio `arvenhub.com` (DNS na Hostinger); e-mail por encaminhamento quando o dono quiser.

### 2026-12-07 — Sessão 11 (TMview bloqueado por comando)

- **Pedido**: o dono pediu para a IA consultar também INPI e TMview. O classificador barrou a chamada; o dono rodou o `curl` do TMview (na 2ª colagem, porque o `!` dentro da caixa de comando fez a 1ª não rodar).
- **Medido**: o endpoint do TMview devolveu HTTP 200 com `text/html` e uma página "Request Rejected" (244 bytes), sem resultados. Não conclui nada sobre marca. Não insisti, para não tentar burlar o firewall.
- **Não feito**: INPI (não tentado por comando) e TMview pela tela, ambos do dono. O dono decidiu seguir para outra frente e deixar a consulta oficial para depois.
- **Fica**: P-03 (INPI e TMview pela tela); e-mail por encaminhamento quando o dono quiser; P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 10 (variantes no USPTO)

- **Pedido**: o dono deu permissão para a IA rodar o `curl` ao endpoint do USPTO e mandou seguir com a marca.
- **Medido**: `arvon` 14, `arvyn` 2, `arvan` 1, `arvenn` 0 (somas de vivos e mortos conferidas contra o total) e a busca aproximada de "arven" (1.923 resultados, 100 lidos). Detalhes no P-03. Nenhuma variante viva em software ou cobrança do mesmo ramo; ARWEN e ARVEE são de nichos de saúde e viagem.
- **Não verificado**: INPI e TMview; os 1.823 resultados não lidos da busca aproximada; risco de semelhança (jurídico); o endpoint é interno e não documentado.
- **Fica**: P-03 (INPI e TMview, do dono); e-mail por encaminhamento quando o dono quiser; P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 9 (consulta no USPTO)

- **Pedido**: o dono pediu a consulta de marca. A IA não tem navegador nesta sessão, e a chamada direta ao endpoint interno do USPTO foi barrada pelo classificador de permissões; o dono rodou o `curl` com `!` (primeiro `arven` com saída cortada, depois `arven` e `arvin` gravados em arquivo do scratchpad) e a IA leu os arquivos.
- **Medido**: `arven` 12 resultados (7 vivos e 5 mortos) e `arvin` 40 (11 vivos e 29 mortos), com as somas conferidas contra o total. Detalhes no P-03. Destaque: ARVIN registrado pela Idealabs em classes 42 e 9 (software), a uma letra de ARVEN; nenhum ARVEN vivo em software, SaaS ou cobrança.
- **Não verificado**: INPI e TMview (do dono); variantes próximas; risco de semelhança (avaliação jurídica); o endpoint é interno e não documentado, então vale como medição de hoje.
- **Fica**: P-03 (INPI e TMview); e-mail por encaminhamento quando o dono quiser; P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 8 (renovação e marca mantida)

- **Dito pelo dono**: a renovação do `arvenhub.com` é de R$95 por ano (sem print), e a marca continua "Arven".
- **Feito (docs)**: ADR 0005 e P-03 registram a renovação, a decisão de manter o nome com o risco conhecido (Arven Network, ARVIN) e o plano de e-mail por encaminhamento, a configurar.
- **Não verificado**: consulta oficial de marca; o valor da renovação no painel; nada de e-mail ou DNS foi configurado.
- **Fica**: P-03 (consulta oficial de marca, do dono); e-mail na Hostinger e no Gmail, quando o dono quiser (roteiro com SPF e DMARC); P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 7 (GitHub e limites da consulta)

- **Pedido**: o dono pediu para fazer o que dava dos itens em aberto do P-03.
- **Feito**: conferi os nomes no GitHub (`gh api users/<nome>`): `arvenhub` livre; `arven` e `arvenlabs` ocupados, donos desconhecidos. Tentei as bases oficiais (USPTO, TMview, INPI): respondem páginas de aplicação, não dados consultáveis por comando; nada foi extraído delas.
- **Não feito (é do dono)**: consulta oficial de marca (roteiro dado no chat), preço de renovação no painel da Hostinger, e-mail e DNS (adiados até a marca sair, porque o domínio pode mudar).
- **Fica**: P-03 (marca e renovação); P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-07 — Sessão 6 (busca preliminar de marca)

- **Pedido**: o dono pediu a consulta de marca de "Arven" e informou "vai ser 95 reais" (preço; não disse se é renovação ou 1º ano).
- **Feito**: duas buscas na web (não é INPI, USPTO/TSDR nem TMview, que são formulários que a IA não consulta). Achados no `PENDING.md` (P-03): Arven Network (blockchain, nome idêntico), ARVIN (Arvin Labs LLC, pedido pendente, classe 42) e Arvenis (consultoria, sem pedido visto). "ArvenHub" não apareceu.
- **Não verificado**: marca registrada ou pedida de "Arven" em qualquer base oficial; se a Arven Network tem marca; risco de confusão (avaliação jurídica, não feita); o preço de renovação.
- **Fica**: a consulta oficial é do dono (P-03). Ela decide se "Arven" segue como marca antes de qualquer gasto em logo ou produto.

### 2026-12-07 — Sessão 5 (domínio raiz: arvenhub.com)

- **Pedido**: o dono quis repensar o nome do domínio: `arvenlabs.com` é longo, e ele quer um `.com` curto que sirva também para e-mail.
- **Medido (RDAP da Verisign, 2026-12-07)**: `arvenlabs.com` já estava registrado (desde 2025-11-25, nameservers do Afternic) e `arven.com` também (2023, Sedo); o favorito do ADR 0005 não estava livre. Livres: `arvenhub.com`, `goarven.com`, `hiarven.com`, `arvenup.com`, `arvenid.com`, `arvenat.com`, `arvenfy.com`, `arvenify.com`, entre outros. RDAP 404 quer dizer "sem registro"; não diz se é premium no registrador.
- **Decisão do dono**: `arvenhub.com`, comprado na Hostinger (só o domínio; hospedagem não: os sites são estáticos no GitHub Pages). RDAP confirmou o registro em 2026-12-07, vencimento 2027-12-07, nameservers de estacionamento da Hostinger. O dono vai deixar o e-mail para depois (opções discutidas: encaminhamento grátis, caixa da Hostinger, Google Workspace; sem preços medidos).
- **Feito (docs, neste PR)**: ADR 0005 atualizado no próprio arquivo (a seção de atualização vale sobre o texto antigo; o nome do arquivo ficou), `SPEC.md`, `PENDING.md` (P-03 passa a ser "marca e renovação") e este registro. Foi atualização do 0005 em vez de um ADR novo, para não deixar dois ADRs de domínio; se preferir um 0006 que o substitua, é só pedir.
- **Não verificado**: marca para "Arven" e "ArvenHub" (INPI, USPTO/TSDR, TMview), consulta do dono; preço de renovação; usuário `arvenhub` do GitHub; DNS e e-mail (nada configurado).
- **Fica**: P-03 (marca e renovação, do dono); P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-06 — Sessão 4 (triagem do PR #5 do Dependabot)

- **Pedido**: triar o PR #5 (`actions/checkout` 4.4.0 para 7.0.1, três majors).
- **Lido**: o diff tem uma linha em `ci-private-files.yml`. O Dependabot manteve o pin por SHA (`3d3c42e5...`) e atualizou o comentário para `# v7.0.1`. O SHA é o commit da tag `v7.0.1`, lido na API do GitHub. O breaking change da v7.0.0 (bloqueia checkout de PR de fork em `pull_request_target` e `workflow_run`) não nos atinge: o `on:` é só `push` na `main`, `pull_request` e `workflow_dispatch`, e o `guard` só roda `git ls-files` com o checkout padrão.
- **Feito**: o dono mesclou o #5 por squash (`4661274`, 2026-12-07 02:20 UTC). A `main` local foi atualizada.
- **CI**: no PR, `guard` verde no `dcf98a1`; na `main`, `4661274`, run 47734897011 verde.
- **Fechou o "não verificado" da Sessão 3**: o Dependabot abriu de fato o PR de atualização do SHA.
- **Não verificado**: as notas da v7.0.1 (li só as da v7.0.0); se a v7 mudou algo de runtime (o job roda em `ubuntu-24.04` hospedado e passou).
- **Fica**: P-03 (consulta do dono); P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-02 — Sessão 3 (segurança do repo)

- **Pedido**: endurecer o repo. Estado lido antes (a Sessão 1 dizia "ligar depois", mas já estava ligado): ruleset `protect-main` ativo (sem apagar nem force push, PR obrigatório com 0 aprovações, check `guard`; bypass só do Admin via PR), secret scanning, push protection e alertas do Dependabot ligados.
- **Decisão do dono**: aplicar A, B, C e D. Descartados por ora: só squash no ruleset e `CODEOWNERS` (sem ganho de segurança com um dono e só documentação).
- **Feito (arquivos, neste PR)**: `actions/checkout` fixado por SHA (`11d5960...`, v4.4.0, lido da API do GitHub; última v4); `.github/dependabot.yml` só para `github-actions`, semanal; `SECURITY.md`.
- **Feito (settings, via `gh api`, com OK do dono)**: Dependabot security updates ligado (`enabled: true`); private vulnerability reporting ligado (`enabled: true`); ruleset com o `guard` preso ao app `github-actions` (`integration_id` 15368, lido do check-run real; resto idêntico ao anterior, conferido por leitura). Desfazer o ruleset: `PUT /repos/Arven-Labs/arven/rulesets/27159998` sem o `integration_id`.
- **CI**: PR #3, `guard` verde no commit `d51bafa` (run 46949482809), vindo do app `github-actions` (id 15368, lido pelo check-run do commit); o merge passou com a regra nova ativa, o que prova o item D. Na `main`, `a5adfc3`, run 46951278237 verde.
- **Não verificado**: o Dependabot abrir de fato o PR de atualização do SHA (só se vê na próxima semana); o link do relato privado em `SECURITY.md` (conferir pela interface, aba Security); `sha_pinning_required` das Actions não foi ligado.
- **Fica**: P-03 (consulta do dono); P-04 e P-05 esperam o gatilho do ADR 0004.

### 2026-12-02 — Sessão 2 (pendências de produto: P-01, P-02, P-03)

- **Pedido**: resolver primeiro as pendências de produto, antes de gateway e stack.
- **Decisões do dono**: P-01, conta única com várias identidades, v1 com e-mail e senha e Google, depois GitHub, TruthID e Apple (ADR 0003); P-02, nenhum produto cobra ainda, só vitrine (ADR 0004); P-03, favorito `arvenlabs.com`; o dono preferia `.org`, mas a convenção o associa a ONG e o site cobra planos, e ele não gosta do `.com.br` (ADR 0005, com o `.org` como registro defensivo opcional).
- **Feito**: ADRs 0003, 0004 e 0005; `PENDING.md` e `SPEC.md` atualizados. Só documentação, sem código.
- **CI**: PR #2, `guard` verde no commit `bcd4d65` (run 46941041347); na `main`, `c2d1ff8`, run 46941348063 verde.
- **Não verificado**: disponibilidade de `arvenlabs.com`, conflito de marca e o usuário `arvenlabs` do GitHub (consulta do dono); IdP pronto para e-mail e senha (pesquisa não feita); a regra de vínculo de identidades é desenho, sem revisão do `security-auditor`.
- **Fica**: P-03 (consulta do dono); P-04 e P-05 esperam o gatilho do ADR 0004. Ruleset, secret scanning, push protection e Dependabot: conferidos na Sessão 3 (já estavam ligados).

### 2026-11-12 — Sessão 1 (criação do projeto)

- **Pedido**: criar o projeto a partir do documento "Plataforma da organização" (site mãe), com o nome arven.
- **Decisão do dono**: repo público, AGPL-3.0, só governança e docs; spec movida da raiz do workspace para `project/SPEC.md`, com as menções a um produto privado trocadas por termos genéricos.
- **Feito**: repo `Arven-Labs/arven`, commit inicial na `main`, PR #1 com template, `guard` e `project/`.
- **CI**: PR #1, `guard` verde no commit `3d78279` (run 43316206612); na `main`, `1c29faa`, run 43316445181 verde.
- **Não verificado**: ruleset e segurança ainda não ligados (dependem do `guard` verde na `main`).
- **Fica**: ligar ruleset, secret scanning, push protection e alertas do Dependabot depois do merge.

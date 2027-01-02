# 0011: Contrato de login, emissão e renovação do token do backup (P-09)

**Data:** 2026-12-21. **Status: aceito** (dono, 2026-12-21, depois de um resumo do contrato e das sugestões para os pontos em aberto; escolhas nos itens 11 e 12). **Nenhum código escrito.** O bloqueio registrado no ADR 0007 ("ADR do contrato depois das validações de P-04/P-05") foi **dispensado pelo dono em 2026-12-21**; continuam abertos o Google real, a 4ª rodada do Keycloak e o cadastro de PF no Asaas (P-04) (ver "O que continua aberto"; o reset de senha por e-mail foi decidido no item 12).

## Contexto
O anchor vende backup cifrado como 1º serviço pago (ADR 0010). O gateway (`arca-gateway`, ADR 0019 do arca) só verifica o token de entitlement (ADR 0009) com chave pública. O anchor não tem login, conta nem cobrança (ADR 0008): consome um provedor de token injetado no `HubStore` e, pelo ADR 0013 do anchor (§5 e §9), **não inventa** o contrato. Este ADR é esse contrato: como o app obtém o primeiro acesso, como renova o token de 1 h e o que muda quando a conta muda de estado. O contorno vinha do ADR 0007 (item 4); aqui vira decisão detalhada, **com uma divergência assumida do 0007**: a credencial é fixa, não rotativa (item 7).

Fontes lidas em `origin/main` em 2026-12-21: ADR 0013 do anchor (§3, §4, §5, §8), ADR 0019 do arca (itens 3 a 7), ADR 0003, 0005, 0007, 0009 e 0010 do arven, `SPEC.md` e o relatório `docs/pesquisa/arven/2026-12-20-prototipo-keycloak-3.md` (no workspace). O anchor fixa `arca-core` no `rev` `ff7cdf0` (`desktop/src-tauri/Cargo.toml:54`).

## Decisão
1. **Forma: OAuth 2.0 com código de autorização e PKCE para cliente público nativo** (RFC 6749, RFC 7636, RFC 8252). O portal é o servidor de autorização; o anchor é cliente público, sem segredo. Não se inventa protocolo (`AGENTS.md` §4): o ADR lista só o que é fixado aqui e os desvios. Pontos de entrada: `authorize` (abre no navegador), `token` (`grant_type=authorization_code` e `refresh_token`, corpo `application/x-www-form-urlencoded`) e `revoke` (RFC 7009). **Caminhos** (decisão do dono, 2026-12-21, ao planejar o cliente no anchor): `/oauth/authorize`, `/oauth/token` e `/oauth/revoke`, com `client_id` `anchor-desktop`; a renovação já está escrita no anchor com eles (anchor#1172), e o portal precisa segui-los. **Host de produção: `conta.arvenhub.com`** (decisão do dono, 2026-12-21; domínio raiz do ADR 0005 atualizado em 2026-12-07; host de staging a definir), constante no código do anchor por ambiente, nunca lido do arquivo de destino (ADR 0013 §5).
2. **Três credenciais, três tempos.** (a) **code**: prova uma vez que a pessoa logou no portal; vive segundos. (b) **credencial de renovação** (o `refresh_token` do OAuth): a "chave do dispositivo", opaca, no keyring. (c) **token de entitlement** (ADR 0009): JWT/EdDSA de 1 h, verificado offline pelo gateway. O anchor troca o code pela credencial uma vez e depois só a usa para pedir token novo.
3. **Autorização no navegador do sistema** (nunca webview; RFC 8252 §5 e §8.12). O anchor abre o `authorize` com `response_type=code`, `client_id` fixo do anchor, `redirect_uri` de loopback, `code_challenge` `S256` (PKCE é obrigatório para app nativo, §6; `plain` e ausência de `code_challenge` são recusados, ADR 0003), `state` aleatório e **`device_id`** (parâmetro de extensão; item 6). **Regras que o portal aplica à `redirect_uri` (fronteira de confiança: um portal que aceite qualquer valor vira redirecionador aberto de code):** esquema `http`, host **literal `127.0.0.1`** (RFC 8252 §8.3 desaconselha `localhost`), qualquer porta (§7.3), caminho fixo, sem userinfo, sem query, sem fragmento, parsing estrito e comparação por igualdade; valor inválido mostra erro **no portal e nunca redireciona para ele**; o code sai só no `Location` do 302, nunca no HTML. **Consentimento explícito:** o portal **nunca** emite code automaticamente, mesmo com sessão aberta (o loopback não prova a identidade do cliente, RFC 8252 §8.6); mostra "Conectar o Anchor à conta <e-mail>?" (**redação a decidir pelo dono**) com botão que exige clique e proteção CSRF; **o `POST` do consentimento usa os parâmetros guardados no servidor quando o `GET` os validou** (ou os valida de novo), para um `POST` forjado não trocar `redirect_uri` nem `code_challenge`; as páginas do portal levam anti-framing (`frame-ancestors` ou `X-Frame-Options`, RFC 9700 §4.16). `client_id` ausente ou inválido também **não redireciona**. Cancelar, ou ser barrado, volta ao loopback com `error=access_denied` (RFC 6749 §4.1.2.1) e o anchor mostra uma mensagem para esse caso. **Pré-checagem de `device_limit` e `no_entitlement` (item 9) aqui, onde a pessoa pode revogar um dispositivo ou assinar:** `device_limit` conta as credenciais ativas **sem contar a do `device_id` do pedido** (esse dispositivo vai substituir a sua, item 6), e a troca confere de novo (corrida). Obrigações do cliente neste fluxo: item 4a.
4. **Code:** uso único, vinculado ao `code_challenge` e à `redirect_uri`, guardado só por hash, **TTL de poucos segundos, no máximo 60 s** (valor exato na implementação; o RFC 6749 recomenda no máximo 10 min). **Marcar o code como usado é uma operação atômica** (`UPDATE … WHERE hash = ? AND NOT usado RETURNING`): duas trocas simultâneas do mesmo code não emitem duas credenciais. **Reuso:** só conta como reuso a segunda tentativa com `code_verifier` **e** `redirect_uri` corretos sobre um code já usado; ela é negada e **revoga a credencial emitida no primeiro uso** (RFC 6749 §4.1.2). Tentativa com verifier errado **não consome o code e não revoga nada** (senão quem só viu o code, sem o verifier, derrubaria a credencial do dono ou o impediria de logar). Code usado, vencido, `redirect_uri` ou verifier que não batem respondem **o mesmo erro** (`invalid_grant`), sem oráculo.
4a. **Obrigações do cliente (anchor) neste fluxo.** O ADR 0013 do anchor não as contém (conferido por leitura em `origin/main` do anchor, `8f67bbe`: o §5 só traz as invariantes de transporte do provedor) e **não há item no PENDING do anchor**; ficam aqui como contrato e o anchor as herda na fatia (ii) (depois desta leitura o P44 do PENDING do anchor passou a citá-las; conferido em `b5ec40b`): o `state` é conferido e descartado depois de um uso; o listener de loopback escuta **só em `127.0.0.1`**, aceita **só `GET` no caminho exato e com `state` igual**, ignora o resto até o prazo (uma requisição qualquer não derruba o login) e fecha depois do code; a página que o listener devolve não ecoa parâmetros nem carrega recurso externo (o `Referer` levaria o code); o `code_verifier` vem de CSPRNG com o tamanho de RFC 7636 (não lido); **o anchor não repete a troca do code** (repetir com o mesmo code é reuso e revoga a credencial recém-emitida: em falha de rede, novo login).
5. **`token`, troca do code** (`grant_type=authorization_code`): `code`, `code_verifier`, `redirect_uri`, `client_id` e **`device_id`**. Resposta: `access_token` (o JWT do ADR 0009), `refresh_token` (a credencial), `expires_in` (**informativo; o anchor não o usa**, o provedor força renovação a cada chamada) e **`account_id`** (extensão; UUID v7 minúsculo com hífens). O `account_id` vem **só desta resposta** e entra no identificador do destino do anchor (ADR 0013 §3); **nunca é lido do `sub` do JWT**. **`token`, renovação** (`grant_type=refresh_token`): `refresh_token` e `client_id`; resposta só `access_token` e `expires_in`: **hoje o portal não manda novo `refresh_token`** e a resposta vem **sem `account_id`**. **Mas o anchor, se a renovação trouxer um `refresh_token`, grava o novo no keyring antes de descartar o velho** (RFC 6749 §6) e isso tem teste no provedor falso; se a gravação falhar, mantém o velho e trata como erro de keyring (se o servidor já girou, a renovação seguinte cai em `invalid_grant` e a pessoa entra de novo). É isso que torna verdadeira a reversibilidade do item 7. A credencial vai **no corpo, não em `Authorization`**: esse cabeçalho é o do token do gateway, e mantê-la fora evita mandá-la ao gateway por engano. Nunca em URL.
6. **Credencial de renovação:** opaca, **256 bits de CSPRNG**, **só o hash no backend** (SHA-256: a entrada já tem alta entropia, não precisa de hash lento nem de sal). **Fixa**: não gira a cada uso (decisão do dono, 2026-12-21). **Expira após 90 dias sem uso**, a janela andando a cada renovação (decisão do dono, 2026-12-21). **Até 5 credenciais ativas por conta** (decisão do dono, 2026-12-21); "ativa" é não revogada e não vencida por inatividade. **Identidade do dispositivo:** o anchor gera um **`device_id` aleatório** (hipótese: 128 bits de CSPRNG, 32 caracteres hexadecimais minúsculos; formato fora disso é `invalid_request`), **um por conta ligada**, persistente e **fora do backup** (o banco viaja para outro PC). No mesmo `device_id` e na mesma conta, **uma credencial nova substitui a anterior**, o que evita vagas órfãs por reinstalação ou por resposta perdida. **O `device_id` não é segredo nem prova de posse** (não amarra a credencial ao dispositivo; não é sender-constraint do RFC 9700): quem tem sessão no portal e o vê poderia, com um code próprio, substituir a credencial de um PC pela sua sob o mesmo id, e na lista pareceria o mesmo dispositivo (camuflagem; quem tem a sessão já pode revogar). Por isso a página de credenciais **não mostra o `device_id` inteiro**, e usar um id por conta evita o portal ligar duas contas do mesmo PC. Com 5 ativas de outros `device_id`, o 6º `token` recebe `device_limit` e a pessoa revoga uma no portal. A tabela de credenciais guarda hash, conta, `device_id`, rótulo (item 12), criação, último uso e `revogado_em`; **não guarda IP** (item 12). **Renovação atômica:** uma única operação (`UPDATE … SET ultimo_uso = agora WHERE hash = ? AND NOT revogado AND ultimo_uso > agora - 90 dias RETURNING conta`) e só se ela devolver linha se emite token; contagem e inserção do limite na mesma transação, com trava por conta (sem corrida entre dois logins).
7. **Divergência registrada: credencial fixa diverge do OAuth 2.0 Security BCP.** O RFC 9700 diz que refresh token de cliente público "MUST be sender-constrained or use refresh token rotation" (§2.2.2, repetido no §4.14.2). A decisão do dono (fixa) **não cumpre esse MUST** e também diverge do ADR 0007 item 4 e do P-09, que diziam "rotável". **Risco aceito:** uma credencial vazada renova até ser revogada ou ficar 90 dias sem uso. **Compensações:** keyring do SO, hash no backend, revogação (item 8), limite de 5, token de 1 h. Mudar de fixa para rotativa depois **não exige novo login só se o anchor já tratar o `refresh_token` que vier na renovação** (item 5); sem isso, as versões instaladas perdem a credencial na 1ª rotação e exigem novo login ou atualização. A rotação com tolerância (aceitar a anterior por uma janela curta, uma vez) é a saída de mercado para o caso da resposta perdida (prática de mercado, **não lida**; o RFC 9700 §4.14.2 não fala em janela).
8. **Revogação.** `revoke` (RFC 7009): **idempotente e sem oráculo** (mesma resposta para credencial desconhecida). O anchor o chama, como melhor esforço, **antes de apagar a credencial local** (logout, troca de destino ou de conta) e apaga a local mesmo sem rede. **Revogar não corta o token já emitido:** o acesso acaba em até 1 h e uma gravação já aceita pode ir até ~2 h 08 (ADR 0009 item 6). **Eventos de segurança revogam tudo:** troca ou reset de senha, recuperação de conta e desativação no portal revogam todas as credenciais da conta (o portal tem de saber desses eventos do Keycloak: não lido como). O portal tem lista de credenciais (rótulo, criação, último uso) e "revogar todas", e manda e-mail de aviso a cada credencial emitida por login, inclusive a que substitui a do mesmo `device_id` (item 12).
9. **Estados da conta e erros.** Conta **ativa**: token `backup:rw`. Conta **cancelada dentro dos 30 dias** de retenção (ADR 0009 item 6): **o `token` continua emitindo, também para um login novo** (PC novo, restauração), com `backup:ro` e `cota` 0. Conta **que nunca teve assinatura**: `no_entitlement`, **sem criar credencial**. **Depois dos 30 dias**: `account_closed`. Erros do `token`, corpo `{"error": "<código>"}` (RFC 6749 §5.2 responde 400 "unless specified otherwise"):
   | Endpoint | HTTP | `error` | quando |
   |---|---|---|---|
   | troca e renovação | 400 | `invalid_request` | corpo malformado ou campo fora do formato |
   | troca e renovação | 400 | `invalid_client`, `unsupported_grant_type` | `client_id` desconhecido; `grant_type` que o portal não aceita (padrão do RFC) |
   | troca e renovação | 400 | `invalid_grant` | troca: code usado, vencido, verifier ou `redirect_uri` errados; renovação: credencial desconhecida, revogada ou vencida por inatividade (um só código) |
   | só troca | 400 | `device_limit` (extensão, RFC 6749 §8.5) | já há 5 credenciais ativas de outros dispositivos |
   | só troca | 400 | `no_entitlement` (extensão) | a conta nunca teve assinatura |
   | troca e renovação | 400 | `account_closed` (extensão) | passaram os 30 dias |
   | troca e renovação | 429 | `rate_limited` + `Retry-After` | **desvio do RFC 6749 §5.2**: limite de taxa |
   | troca e renovação | 503 | `temporarily_unavailable` + `Retry-After` | **desvio**: esse código é do endpoint de autorização no RFC; aqui falha técnica do portal |

   **Ordem:** o estado da conta (`no_entitlement`, `account_closed`, `device_limit`) só é respondido **depois** de code, verifier e `redirect_uri` conferidos: quem tem o code sem o verifier não lê o estado da conta. Erros do `revoke` (RFC 7009, não lido) ficam para a implementação.

   **O mapa para `StoreError` e para a tela não é deste ADR.** O `HubStore` no `ff7cdf0` só carrega `Unavailable(io::ErrorKind)`, `Corrupt`, `IdMismatch` e `QuotaExceeded` (`hub.rs` e `store.rs` do arca no `rev`); distinguir "entrar de novo" de "assinar" na tela exige um canal do provedor até a tela, e isso é decisão do anchor na fatia (ii) (ADR 0013 do anchor §8). O provedor **não espera `Retry-After` do portal** (o `HubStore` só o lê em `507`/`503` do gateway): devolve `Unavailable`. **Separar `401` de `403` no `HubStore` não tem item no arca:** conferido em 2026-12-21 em `origin/main` do arca (`a134271`), o P-50 só trata da ordem de verificação do gateway; se o anchor precisar da separação, abrir item no arca.
10. **Invariantes do servidor** (as do cliente moram no ADR 0013 do anchor §5): corpo e cabeçalhos de `token` e `revoke`, e o `Location` do 302 com o code, **nunca em log** (nem do proxy, nem do rastreador de erros; na implementação, filtrar parâmetros sensíveis das views e do relatório de erro); os endpoints `token` e `revoke` **não aceitam cookie de sessão como autenticação e não habilitam CORS** (a isenção de CSRF só vale porque se autenticam pelo corpo); **limite de taxa** na troca e na renovação, por credencial e por IP, sem esquecer que muita gente divide IP em CGNAT, e com piso que caiba no uso normal do provedor (uma chamada na primeira requisição de cada `HubStore` e uma por `401`); números ficam para a implementação.
11. **Decisões do dono em 2026-12-21** (respostas às perguntas de opção, todas "Recomendada"): credencial **fixa e revogável**; **90 dias** sem uso; **5** credenciais por conta; host **`conta.arvenhub.com`**.
12. **Decisões do dono em 2026-12-21, na aceitação** (aceitou as sugestões em bloco): (a) **e-mail de aviso** a cada credencial emitida por login, **inclusive a que substitui** a de um dispositivo já listado (a substituição foi decidida depois da auditoria, porque é a camuflagem do item 6); (b) **rótulo digitado pela pessoa** para identificar o dispositivo na lista (não é o nome da máquina; onde se digita e se é obrigatório ficam para a implementação do portal), **sem guardar IP**. O rótulo é texto de quem tem a sessão, **não prova qual é o dispositivo**: teto curto, uma linha, sem caracteres de controle nem bidi, escapado na lista e no e-mail, nunca no assunto, em cabeçalho ou como link, e fora de log (recomendação do `security-auditor`, acrescentada depois da aceitação); (c) **reset de senha por e-mail é aceito na v1** como recuperação: quem toma a caixa de e-mail toma a conta. **O que isso custa (lido no código, nada executado):** o conteúdo do backup segue cifrado com a chave do anchor, e um token `backup:rw` não apaga nem troca objeto existente (o gateway não apaga, e o id é o hash do conteúdo). Mas quem tomou a conta loga de novo, baixa o texto cifrado e **grava objetos novos que a pessoa não consegue remover**: um único manifest forjado, com época mais nova, impede backup, lista e restauração até o operador tirá-lo (`arca-core` `engine.rs:645-650` no `rev` `ff7cdf0`; limite (k) do P44 do anchor), mesmo depois de a conta ser recuperada. Uma credencial de renovação vazada basta para isso, sem tomar a conta. **Antes de o destino remoto ir a um usuário pagante, isso precisa de saída** (decisão pendente; não é deste ADR). O reset feito pelo atacante ainda revoga os dispositivos da pessoa (item 8), que param de fazer backup, e o e-mail de aviso (a) vai para a caixa que o atacante controla, então não protege nesse caso. Se o portal permitir cancelar a assinatura só com a sessão (hipótese, o portal não existe), o atacante chega ao apagamento do prefixo 30 dias depois; (d) **sem prazo absoluto** de novo login na v1 (uma credencial copiada renova enquanto for usada, sem e-mail de aviso, item 7); (e) a regra de vínculo de contas **continua neste ADR**. A **redação** da tela de consentimento (item 3) segue em aberto.

## Pré-condição do portal: regra de vínculo de contas (ADR 0003, medições do Keycloak)
Seção separada de propósito: ela muda com as rodadas do Keycloak e **não altera o contrato acima**. O token só é emitido para sessão autenticada no portal, e a força dessa sessão é a da regra de vínculo. O vínculo por e-mail igual usa o **fluxo próprio** (reautenticação com a senha da conta existente, sem "Verify Existing Account By Email"), decisão do dono de 2026-12-20; o **fluxo padrão com SMTP é proibido** (a 3ª medição, 26.8.3, deixou o atacante vinculado à conta da vítima quando a vítima clicou "proceed" em outro navegador, com IdP de mentira). Configuração a fixar quando o realm existir: `firstBrokerLoginFlow` **do realm** apontado para a cópia (um IdP novo o herda); checagem de deriva que falhe se `idp-email-verification` não estiver `DISABLED`; `bruteForceProtected=true`; `ALWAYS_SET_PASSWORD_ON_REGISTER_FORM` ausente ou `false`. **Limites medidos:** isto vale só para a regra de vínculo, nos casos do relatório; o `bruteForceProtected` foi medido só no login direto, **não no formulário de reautenticação do vínculo** (o portão do fluxo próprio); depois de 40 falhas o R5 recusou também a senha certa, então quem sabe o e-mail pode trancar o dono fora do portal (os dispositivos já ligados seguem renovando, mas não dá para ligar novo nem revogar).

**2027-01-02 (fatia 2c-2a do [ADR 0016](0016-deploy-em-um-host-com-docker-compose.md)):** o realm existe **sem nenhum provedor de identidade**, e o fluxo próprio de vínculo **não foi criado**: o dono o adiou junto com o login pelo Google. A checagem do realm reprova se aparecer um provedor. A regra acima volta a valer, inteira, no PR que ligar o primeiro.

## Atualização em 2026-12-22 (login implementado no anchor, anchor#1198)
O cliente existe, sem chamador de produção e provado só contra portal falso. O que o portal precisa saber:
- **Gateway do backup:** `https://backup.arvenhub.com` (decisão do dono), fixo no anchor.
- **`redirect_uri`:** `http://127.0.0.1:<porta>/callback`; o caminho é `/callback`, sem barra final.
- **`authorize`:** 7 parâmetros (`response_type`, `client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method=S256`, `state`, `device_id`). O `code` do retorno tem de ser ASCII visível, de 1 a 512 bytes (teto do cliente).
- **`device_id` (item 6):** o id vai no `authorize`, antes de se saber qual conta vai entrar, então o anchor não garante "um por conta ligada". A regra do cliente será: reusar o id ao reconectar e gerar outro ao trocar de conta. O portal não deve supor que um id aparece numa conta só.
- **A conferir quando o portal existir (hipótese, não medida):** uma CSP `form-action` estrita na página de consentimento pode fazer o navegador bloquear o 302 para `127.0.0.1`.
- **Pedido em aberto, ligado ao "identificador de exibição da conta":** quem lê a URL do `authorize` na máquina (argumento do `xdg-open`) pode aprovar com a própria conta e ligar o anchor de outra pessoa a ela; o PKCE não cobre. A defesa no cliente é a tela mostrar a conta ligada, e para isso o contrato precisa devolver um identificador legível.

## Atualização em 2026-12-27 (Sessão 43: `/oauth/authorize`)
O endpoint existe (`portal/apps/oauth/authorize.py`). Onde difere dos itens acima, vale isto.

- **Consentimento sempre:** nunca sai um `code` sem o clique em "Conectar", mesmo com sessão aberta. A tela diz a conta (o e-mail) e pede para não enviar a ninguém o endereço seguinte. Sem e-mail confirmado, a conta não conecta.
- **Quem não pode conectar** (sem assinatura, encerrada, 5 outros aparelhos, sem e-mail) vê o motivo numa página e **não volta sozinho ao anchor**: volta pelo botão, com `error=access_denied`. A troca continua com os erros do item 9, para o que mudar no meio.
- **Erros:** `client_id` ou `redirect_uri` ruins ficam no portal, sem redirecionar. Os demais voltam ao loopback com `invalid_request` ou `unsupported_response_type`. Um `state` que não se aceita não é devolvido, e o anchor segue esperando até desistir.
- **O pedido não é guardado no consentimento:** o formulário volta para a mesma URL e o `POST` a valida de novo. Quem vai ao login (sem sessão, ou por "Usar outra conta") o leva no login pendente.
- **CSP sem `form-action`** (a hipótese da atualização de 2026-12-22): medido no Chromium 161, `'self'` sozinho barra o 302 para o loopback; `'self'` mais a origem do loopback passa. Com o emissor também na lista, os botões funcionaram. Ficou sem a diretiva porque "Usar outra conta" termina no emissor, cujo endereço só se conhece pelo discovery.
- **Risco aceito:** quem manda a própria URL do `authorize` à vítima e a convence a aprovar e a devolver o endereço do retorno liga o anchor dele à conta dela. O PKCE não cobre. O aviso na tela reduz; o **e-mail de aviso (item 8) segue bloqueando o deploy**.
- **Não medido:** Keycloak real (inclusive se "Usar outra conta" troca mesmo de usuário), Firefox e Safari.

## Atualização em 2026-12-26 (Sessão 35: base da renovação em `portal/`)
O "Nenhum código escrito" do cabeçalho deixou de valer para a regra da renovação (arven#106, sem HTTP). O que o item 9 não dizia e ficou fixado:
- **Fim da assinatura (decisão do dono):** a data guardada (`ends_at`) é **quando o acesso acaba**, isto é, o fim do período pago. Data no futuro continua `backup:rw`. Os 30 dias de `backup:ro` contam dela. ~~Reassinar é limpá-la.~~ **Errata (2026-12-27):** reassinar é gravar uma data nova. O dono decidiu que toda liberação tem data, e o `manage.py backup_subscription` nunca deixa `ends_at` nulo.
- **Limites:** no instante exato dos 30 dias a conta já está encerrada, e no instante exato dos 90 dias sem uso a credencial já venceu.
- **Credencial existente sem assinatura, ou com início no futuro:** a renovação responde `invalid_grant` (o `no_entitlement` é só da troca).
- **Uso:** o `UPDATE` de `last_used_at` vem antes do estado da conta, então uma tentativa de conta encerrada ou sem assinatura também adia o vencimento por inatividade.

## Atualização em 2026-12-26 (Sessão 36: `/oauth/token` de renovação)
Onde difere dos itens acima, vale isto ([ADR 0014](0014-token-com-authlib-e-chave-em-arquivo.md) tem a tabela inteira de respostas):
- A resposta da renovação traz também `token_type: Bearer` (item 5 citava só `access_token` e `expires_in`).
- Fora da tabela do item 9: `invalid_scope` (400, `scope` diferente do que a conta tem), 401 `invalid_client` com cabeçalho `Authorization` e 405 para outro método.
- Um `refresh_token` mal formado ou vazio responde `invalid_grant`, e não `invalid_request`.
- Host fora da lista e pedido sem HTTPS respondem 503 `temporarily_unavailable`, porque são defeito do portal.

## Atualização em 2026-12-26 (Sessão 37: `/oauth/revoke`)
Os "erros do `revoke`", que o item 9 deixou para a implementação, e um desvio do item 8 ([ADR 0014](0014-token-com-authlib-e-chave-em-arquivo.md) tem a tabela):
- Toda credencial de renovação, exista ou não, recebe 200 `{}`, e o `token_type_hint` é ignorado.
- **Um JWT (token de acesso) recebe 400 `unsupported_token_type`** (decisão do dono), em vez da "mesma resposta" do item 8: um 200 diria que ele foi cortado.
- O item 10 pede limite de taxa na troca e na renovação; ~~o `revoke` também precisa, com folga, porque o anchor apaga a cópia local mesmo sem 2xx~~ (trocado na Sessão 39: o `revoke` não tem limite no portal).

## Atualização em 2026-12-26 (Sessão 38: troca do `code`)
A troca dos itens 4, 5, 6 e 9 existe em `portal/`; o `authorize`, que cria o `code`, não (existe desde a Sessão 43) ([ADR 0014](0014-token-com-authlib-e-chave-em-arquivo.md) tem a tabela):
- **TTL do code:** 60 s, o teto do item 4. Formato: 43 caracteres base64url.
- **`no_entitlement`, `account_closed` e `device_limit` consomem o code.**
- **`device_id` no anchor (item 6):** não vale mais o "um por conta ligada" nem a regra da atualização de 2026-12-22. O anchor apaga o id quando a pessoa desconecta (depois de chamar o `revoke`), e o login seguinte cria outro, mesmo na mesma conta. A troca de conta feita no navegador, sem desconectar, reusa o id. O portal não supõe que um id aparece numa conta só: revogação e limite são por conta.
- **Ainda não feito:** ~~o e-mail de aviso (item 8)~~ (Sessão 54), ~~o rótulo (item 12)~~ (Sessão 50), ~~o limite de taxa (item 10)~~ (feito na Sessão 39) e o "revogar todas".

## Atualização em 2026-12-27 (Sessão 39: limite de taxa do item 10)
Existe no `POST /oauth/token`, contado no Postgres (`portal/apps/oauth/throttle.py`; desde a Sessão 44, `portal/apps/throttle/limiter.py`). Decisões do dono:
- **Janela fixa de 10 min:** 30 pedidos por credencial e 300 por endereço. **Hipótese, sem uso medido.**
- **`/oauth/revoke` sem limite no portal.** Um 429 ali deixaria viva uma credencial roubada que o dono tenta cortar. A inundação dele fica para o proxy.
- **IP nunca em claro:** a tabela guarda um HMAC-SHA256 do escopo, do valor e do início da janela. É pseudônimo, não anônimo, para quem tem o `SECRET_KEY`; backup e WAL o retêm além da limpeza. Os itens 6 e 12 ("sem guardar IP") valem com essa ressalva.
- IPv6 conta pelo /64; IPv4 mapeado conta como IPv4.

Desvios e limites:
- **A troca do code só é contada por endereço** (não há credencial ainda), contra o "por credencial e por IP" do item 10.
- **O 429 vem antes da detecção de reuso do code:** com o balde do endereço cheio, apresentar um code usado não revoga a credencial que ele emitiu. Exige o code e o verificador PKCE.
- Um 429 não gasta o code, mas ele dura 60 s e a janela até 10 min: na prática a pessoa faz o login de novo.
- O pedido recusado pelo balde da credencial já contou no do endereço: um aparelho em laço gasta os 300 e barra os vizinhos do mesmo CGNAT.
- Quem recebe um prefixo maior que /64 (um /48 tem 65.536 baldes) contorna o limite por endereço. Afeta volume, não adivinhação (a credencial tem 256 bits).
- Janela fixa deixa passar até o dobro na virada.

## Atualização em 2026-12-27 (Sessão 44: limite de taxa no começo do login)
O limitador saiu de `apps.oauth` para o app `portal/apps/throttle` (`limiter.py`, `RateWindow`), usado pelo `token` e pelo login. Os números do `token` não mudaram. Decisões do dono:
- **60 logins por endereço a cada 10 min**, em balde `login` próprio. **Hipótese, sem uso medido.** Vale para `/login`, o `authorize` anônimo e "Usar outra conta", porque conta no ponto comum (`start_login`), antes de falar com o emissor e de gravar sessão. Recusa: 429 com página e `Retry-After`.
- **Só a ida conta.** `/login/callback` e `/` ficam sem limite.
- **Pedido que não é uma página não começa login nem gasta o balde:** `Sec-Fetch-Dest` presente e diferente de `document`, ou `Sec-Purpose` com `prefetch`, recebem 403 sem corpo. Sem os cabeçalhos, segue.
- Sem endereço legível, ou com falha do banco na contagem: 503 e o login não começa.

**Ordem no deploy:** a migração `oauth/0004` apaga a tabela antiga de contadores, que o código anterior usa no `/oauth/token`. Não há deploy hoje. Voltar o código depois de migrar exige `migrate oauth 0003` antes (não executado).

## Atualização em 2026-12-27 (Sessão 47: aparelhos conectados e "Desconectar todos")
A lista de credenciais e o "revogar todas" dos itens 6 e 8 existem em `portal/` (`/devices`), sem migração. **Faltam** ~~o rótulo (item 12)~~ (Sessão 50), ~~o e-mail de aviso~~ (Sessão 54) e a revogação por troca ou recuperação de senha, recuperação de conta e desativação (item 8). Decisões do dono:
- **Desconectar um** revoga só aquela credencial. **Desconectar todos** revoga as não revogadas, gasta os codes pendentes e encerra as outras sessões do portal, mantendo a atual (com chave nova). Pede confirmação e aparece também com a lista vazia.
- A lista mostra as credenciais não revogadas e usadas há menos de 90 dias, só com "Conectado em" (a última conexão daquele aparelho) e "Último uso" (a última renovação aceita), em horário de São Paulo.

"Desconectar todos" trava a linha da conta (a mesma do consentimento e da troca) e reconfere a sessão depois da trava. Os codes são marcados como usados, não apagados: a troca em voo relê a linha.

**O que isto não faz:**
- Não corta o token já emitido (até cerca de 2 h 08).
- Desconectar **um** aparelho não encerra a sessão do portal aberta nele nem gasta um code pendente: contra um computador roubado, só "todos".
- Não recupera conta tomada: quem tem a senha entra de novo.
- Clique duplo em "Desconectar todos" pode deslogar quem clicou (lido no Django, não reproduzido).
- O corte é gravado antes da sessão atual: uma falha no meio desloga também quem clicou.
- Um "Sair" que caia exatamente entre gravar a sessão e trocar a chave ainda é desfeito: a sessão de quem clicou volta com a chave nova (poucos comandos SQL; lido, não medido).
- O número no formulário é o sequencial do banco.
- Falha do banco dá a página em inglês do Django. Desde a Sessão 51, o formulário com CSRF vencido fora do `authorize` mostra uma página em português com link para o início.
- Quem entra a partir de `/devices` cai na página inicial.

## Atualização em 2026-12-27 (Sessão 49: expurgo dos codes)

`manage.py purge_authorization_codes` apaga os codes com mais de 24 h desde a criação, usados ou não (decisão do dono). Isso **limita o item 4**: o reuso só revoga a credencial enquanto a linha do code existe, o que é garantido por 24 h e dura até o próximo expurgo. Depois, o code reapresentado recebe `invalid_grant` e a credencial continua valendo; sobra desconectar em `/devices`. A credencial não é apagada junto.

- **Nada é apagado até o comando ser agendado** (fatia 4 do deploy, ADR 0016).
- Um code travado por outra transação é pulado (`SKIP LOCKED`) e sai numa execução seguinte.
- Se o expurgo apagar o code no meio de uma troca repetida dele, a resposta é `invalid_grant`, sem revogar.
- Sem índice em `created_at`: cada lote lê a tabela. Não medido com volume.

## Atualização em 2026-12-28 (Sessão 50: rótulo do aparelho)

O item 12(b) existe em `portal/`: um nome **opcional**, digitado na tela de consentimento ("Nome deste computador (opcional)"), guardado no `code`, copiado para a credencial na troca e mostrado em `/devices` antes das datas. Migração `oauth/0005`, com padrão no banco: o código anterior segue conectando aparelhos num banco já migrado. Decisões do dono: digitar ao conectar; a recusa diz "Use até 40 letras, números ou sinais comuns.".

- O nome é composto (NFC) e aparado nas pontas; passa de 40 caracteres, ou tem controle, bidi, quebra de linha ou outro caractere das categorias Unicode `C*`, `Zl`, `Zp`: não emite `code`.
- Reconectar o mesmo aparelho traz o nome atual no campo, **só enquanto a credencial anterior não foi revogada**. Depois de "Desconectar" (no portal ou no Anchor, que também troca o `device_id`), o campo vem vazio e o nome tem de ser digitado de novo.

**O que isto não permite afirmar:**
- O nome não prova qual é o aparelho: é texto de quem tem a sessão, e pode imitar o resto da linha ("PC. Conectado em 01/01/2025").
- Alguns caracteres que não desenham nada passam (U+3164, U+2800, U+034F, seletores de variação); emoji composto com U+200D é recusado.
- O nome, que pode ter dado pessoal, **continua em claro nas credenciais revogadas**: nada as apaga hoje.
- O navegador conta emoji em dobro no `maxlength`. Aparelhos já conectados ficam sem nome até reconectar.
- Enter no campo conecta.

## Atualização em 2026-12-28 (Sessão 54: e-mail de aviso)

O aviso dos itens 8 e 12(a) existe em `portal/`. A troca do `code` grava o aviso (`IssueNotice`, migração `oauth/0006`) **na mesma transação** da credencial, e o `manage.py send_notices` envia, com `config.settings_notices` (`ARVEN_PORTAL_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD` e `ARVEN_PORTAL_MAIL_FROM`), por STARTTLS. Só este comando recebe a senha do SMTP.

Decisões do dono:
- **Fila e comando**, sem enviar dentro da troca.
- Remetente "Arven"; assunto "Um computador foi conectado à sua conta Arven"; corpo "Um computador foi conectado à sua conta Arven em <data> <hora>. Se foi você, não precisa fazer nada. Se não foi, troque a sua senha e depois use Desconectar todos em <origem>/devices." (hora de São Paulo). O nome do aparelho **não vai**.
- **Conta sem e-mail confirmado na troca não recebe credencial** (`invalid_grant`).
- Um aviso só é apagado sem ter saído com **24 h ou mais** e por recusa definitiva (5xx ou endereço que não serve) ou queda da conexão durante o envio dele. Erro temporário (4xx) e falha ao conectar nunca apagam.
- Exigir também uma tentativa anterior antes de apagar foi escolha da implementação, mais conservadora que a decisão.

**Nada é enviado até o comando ser agendado** (fatia 4 do deploy, ADR 0016).

**O que isto não permite afirmar:**
- Não foi testado contra um servidor SMTP real: os testes usam um backend em memória.
- Um aviso pode sair mais de uma vez (processo morto entre o envio e o apagamento; servidor que aceita e não responde no prazo, por até 24 h).
- **Um 5xx que valha para todos** (remetente não liberado, conta suspensa) apaga, na segunda rodada, todos os avisos com 24 h ou mais. Antes de agendar, mandar um e-mail real de teste.
- Um 4xx permanente nunca vence: o e-mail fica em claro na fila e o comando sai com erro a cada tentativa.
- Um servidor que aceite o login e caia no envio perde um aviso antigo por execução; um servidor sempre lento anda um aviso por execução.
- Cada aviso faz um TLS e um login. Se o provedor limitar, a execução para sem apagar.
- Um endereço que o login aceita e o envio recusa (`a..b@dominio`) conecta e nunca recebe o aviso.
- O comando sai com sucesso quando o que falhou ainda espera os 10 min: olhar a idade da linha mais antiga, e não só o código de saída.
- Quem trocou o e-mail da conta no emissor recebe o aviso no lugar do dono.

## Atualização em 2026-12-28 (Sessão 56: revogação por evento do emissor)

A parte do item 8 que faltava existe em `portal/`: o `manage.py revoke_on_account_events`, com `config.settings_events` (`ARVEN_PORTAL_KEYCLOAK_ADMIN_URL`, `_EVENTS_CLIENT_ID`, `_EVENTS_CLIENT_SECRET`), pergunta ao Keycloak pelos eventos das contas e corta o que veio de um login anterior a cada um. Só este comando recebe o segredo do leitor, e ele não recebe a chave de assinatura.

Decisões do dono:
- **O portal pergunta**, a cada 1 minuto, e o realm guarda os eventos por **7 dias**.
- **Só o login anterior ao evento cai.** O que decide é o `auth_time` do emissor contra a hora do evento, cortada ao segundo; no mesmo segundo, o login fica.
- **Bloqueio por tentativas e troca do segundo fator não desconectam.**
- **O login parado fica escrito como limite** (abaixo).

Desconectam: troca ou redefinição de senha pela pessoa; redefinição, remoção da senha, desativação e exclusão pelo admin; exclusão da conta pela pessoa. Cai o computador, a sessão do portal e o code ainda não trocado. Três colunas opcionais: `Account.logins_valid_after` e `authenticated_at` no code e na credencial (linha antiga vale a criação).

**Nada é desconectado até o realm guardar os eventos e o comando ser agendado** (fatias 2c e 4 do deploy, ADR 0016). No Keycloak 26.8.3, o fluxo foi conferido com o código da branch antes das correções da revisão; a versão final só foi testada contra um Keycloak de mentira.

**Limites:**
- **Login começado com a senha antiga e terminado depois do reset passa.** O `auth_time` é a hora em que o emissor **conclui** o login: quem digitou a senha antiga, parou numa tela do emissor e terminou depois conecta. Medido também com reset e logout feitos pelo admin; "sair das outras sessões" na troca feita pela própria pessoa bloqueia.
- O corte tem folga de 1 segundo, que dá para mirar entrando a cada segundo.
- Portal parado por mais de 7 dias perde os resets desse intervalo, **sem erro**. Pede alerta na fatia 4.
- O prazo de guarda dos eventos de **admin** (`adminEventsExpiration`) não é conferido pelo comando: entra na checagem do realm (2c).
- Um evento ilegível faz o comando sair com erro a cada execução até sair da guarda (7 dias); antes disso, só some se o operador apagar os eventos no Keycloak, o que apaga também os que ainda não foram lidos. O alerta não pode depender só do código de saída.
- A execução pode passar de 1 minuto (o token e um pedido em curso somam-se aos 45 s); duas ao mesmo tempo não recuam o corte, mas o agendador não deve empilhá-las (fatia 4).
- Passkey ou conta Google vinculada durante a invasão sobrevive ao reset (item para o realm, 2c).
- Conta já desativada pelo bloqueio permanente não gera evento quando o admin a desativa: usar "redefinir a senha".
- Quem só entra pelo Google, e a senha posta no "salvar usuário" do admin, não aparecem.
- O comando usa as configurações do login e por isso recebe o segredo do cliente OIDC, sem usá-lo.

## O que continua aberto (declarado, não decidido aqui)
- **Redação da tela de consentimento** (item 3): decisão do dono, pode esperar o portal.
- **Do relatório 3:** troca de e-mail no "Review profile" do IdP; vincular a conta diferente digitando outro `username` na reautenticação (R1, não medido); anti-lockout da conta criada só pelo IdP; a ação `UPDATE_PASSWORD` pendente depois do registro com `verifyEmail=true`; a força bruta no formulário de vínculo.
- **Google real** (`email_verified`, consentimento), que precisa do cliente OAuth de teste, seu; **4ª rodada do Keycloak** (2 IdPs, IdP novo, 26.8.2).
- **P-04:** cadastro real de PF no Asaas, PCI do checkout, tarifa pós-3-meses. A liberação do `scope` (`backup:rw` ou `backup:ro`) pelo emissor é o ponto de contato (P-08).
- **Identificador de exibição da conta** ("conectado como …") no anchor: opcional, sem decisão.
- Host de staging. ~~Números do limite de taxa~~ (Sessão 39; hipótese até haver uso).

## O que isto permite afirmar e o que NÃO permite
- **Permite:** o anchor pode ser implementado contra este contrato com provedor falso; o `account_id` do app vem do `token` da troca, nunca do JWT; a credencial de renovação nunca viaja no cabeçalho do gateway; o portal não emite code sem consentimento nem para `redirect_uri` fora da regra; revogar a credencial impede renovar.
- **Não permite:** afirmar que o login funciona (nada executado); que o Keycloak é o IdP final (condicionado ao Google real e ao servidor definitivo, ADR 0007); que o fluxo próprio "serve a um produto pago de backup cifrado" (o relatório 3 diz que não permite); que **revogar corta o acesso na hora** (até 1 h, gravação até ~2 h 08); que a credencial fixa segue o RFC 9700 (não segue, item 7); que o Asaas aceitou o cadastro; que o portal, o emissor ou o anchor consumindo este contrato existem.

## Alternativas descartadas
- **Endpoints e códigos de erro próprios em JSON** (primeira versão deste ADR): é protocolo inventado em área §4, sem biblioteca e com auditoria caso a caso. Trocados pelo formato do OAuth 2.0, com desvios listados.
- **Credencial com rotação a cada uso:** mais forte contra vazamento, mas uma resposta de renovação perdida deixa o dispositivo com a credencial velha, trancado (mitigável com janela de tolerância). Escolha do dono; ver item 7.
- **Credencial auto-contida (JWT longo):** não é revogável sem lista de bloqueio.
- **Device code ou custom scheme no lugar do loopback:** device code piora a UX num desktop que já tem navegador; custom scheme pode ser registrado por outro app (ADR 0007).
- **Token do Keycloak como credencial do anchor:** acopla o app ao IdP (ADR 0007, ADR 0009). O servidor OAuth aqui é o do portal, não o Keycloak.
- **Credencial em `Authorization`:** item 5. **`localhost` no redirect:** RFC 8252 §8.3.
- **Mover a "Pré-condição do portal" para ADR próprio** (achado do `arquiteto`: dois motivos de mudança num documento): mantida aqui porque o relatório 3 manda o ADR do P-09 incluir o fluxo próprio, e separada em seção. **O dono decidiu manter aqui (item 12).**

## Consequências
- Desbloqueia a fatia (ii) do ADR 0013 do anchor **com provedor falso**. O provedor real só roda quando o portal existir (P-05).
- O backend do portal ganha: tabela de credenciais (hash, conta, `device_id`, rótulo, criação, último uso, `revogado_em`), e-mail de aviso a cada credencial emitida por login, página de consentimento, página de credenciais com "revogar todas", emissor de code, limite de taxa e o emissor JWT do ADR 0009. Custo de reverter este ADR: **baixo** enquanto o anchor usa provedor falso; depois de existirem credenciais em keyrings de usuários, mudar o formato obriga a pedir login de novo.
- Anchor (conferido em `origin/main` `b5ec40b`): o ADR 0013 já não atribui ao P-50 do arca o pedido de separar `401`/`403`, e o P44 do PENDING cita as obrigações do cliente do item 4a.
- **Critério de pronto do portal (quando existir):** testes que recusam, na `redirect_uri`, no mínimo `http://127.0.0.1.evil.example/<caminho>`, `http://127.0.0.1:80@evil.example/<caminho>`, `http://localhost:<porta>/<caminho>`, `https://127.0.0.1:<porta>/<caminho>`, caminho diferente ou com barra a mais, com `?x=` ou `#f`, porta fora de 1 a 65535, `127.1`, `0x7f.0.0.1`, `[::ffff:127.0.0.1]`, esquema em maiúsculas e `%2e` no caminho, e aceitam `http://127.0.0.1:<qualquer porta>/<caminho fixo>` (lista de leitura, **nenhum caso foi executado**).
- Autenticação e chaves são §4 do `AGENTS.md`: nenhum código de portal antes de o dono confirmar e de o `security-auditor` ler o plano.

## Não verificado
- **Nada foi executado.** O portal, o emissor, os endpoints e o fluxo de loopback com o Keycloak não existem ou não foram exercidos.
- **Citações de RFC:** o RFC 8252 §5, §7.3, §8.3, §8.12 e §6 (um agente de leitura, no texto de rfc-editor.org) e o `security-auditor` (que baixou o texto do 6749, 8252 e 9700) conferiram: 8252 §5, §6, §7.3, §8.3, §8.6 e §8.12; 6749 §4.1.2, §4.1.2.1, §5.2, §6 e §8.5; 9700 §2.2.2, §4.14.2 e §4.16. **Eu não reli o 6749 nem o 9700**: as citações deles vêm do relatório do auditor. RFC 7009 e RFC 7636 **não** foram lidos; apêndices do 8252 não foram lidos.
- **Não conferi:** se o `reqwest` do anchor monta corpo `application/x-www-form-urlencoded` sem feature extra; se o keyring de cada SO isola a credencial de outros processos do mesmo usuário; como o portal saberia de uma troca de senha no Keycloak (evento ou webhook); o que Django, proxy e rastreadores de erro registram por padrão.
- **Os 90 dias, os 5 dispositivos, o TTL do code e os 128 bits do `device_id`** são escolhas, não medições.
- O `HubStore` no `ff7cdf0` foi lido só nas linhas citadas pelos revisores; o comportamento com este contrato não foi medido.
- Da 3ª medição do Keycloak: tudo o que o relatório lista como "Não permite" e "Não verificado" continua valendo (Google real, 26.8.2, fluxo próprio com `verifyEmail=true`, causa dos `IDENTITY_PROVIDER_FIRST_LOGIN_ERROR`).

## Revisão
**2ª leitura (security-auditor, 2026-12-21, sobre a versão reescrita em OAuth 2.0):** 0 críticos, 3 importantes e 7 sugestões. Aplicados nesta versão: N1 (o `device_id` vai também no `authorize`, a pré-checagem não conta o dispositivo do pedido, e barrar volta ao loopback com `access_denied`), N2 (item 4a, obrigações do cliente neste fluxo), N3 (o anchor grava o `refresh_token` novo se vier, item 5, e a reversibilidade do item 7 depende disso), S1 (reuso só com verifier e `redirect_uri` corretos, troca atômica do code), S2 (o que o `device_id` é e não é), S3 (coluna de endpoint, desvios, ordem), S4 (anti-framing, parâmetros presos ao consentimento), S5 (casos de contorno), S6 e S7 (registro e afirmações). **Esta rodada de correções não voltou aos revisores (critério de parada: o delta é detalhamento dentro do mesmo desenho, sem decisão nova do dono); o texto novo do item 4a e do item 3 é o que mais merece uma leitura sua.**

**1ª leitura:** `security-auditor` (0 críticos, 8 importantes, 11 sugestões) e `arquiteto` (0 críticos, 8 importantes, 7 sugestões) sobre a **primeira versão**, que usava endpoints e códigos próprios. Aplicados (os marcados "em parte" estão explicados na 2ª leitura): formato OAuth 2.0 (arquiteto I-3, auditor S2), endpoint de autorização e validação da `redirect_uri` (I-4, I1), consentimento (I2, em parte: rótulo e identificador de exibição ficaram "aberto"), `device_id` e substituição (I-6, I3, em parte: o último IP foi retirado), mapa de erros (I-1, em parte até a 2ª leitura), revogação por eventos de segurança (I4), texto de "revogada na hora" e renovação atômica (I5, S-5), logs do servidor (I6), frase falsa sobre o P-50 (I-2, I7), comportamento do `token` por estado da conta (I-5), mapa de erros fora do ADR (I-1), `account_id` só na troca (S-1), `Retry-After` e `expires_in` (S-2, S-3), invariantes do cliente por referência (S-4), reuso de code (S1), CGNAT e piso de taxa (S7), custo do `bruteForceProtected` e condição do ataque medido (S9, S10), itens (b) e (c) do relatório 3 (I8), desvio do RFC 9700 (I-8, discordância dos dois com a credencial fixa, **decisão do dono mantida**). **Não aplicado:** mover a "Pré-condição do portal" para outro ADR (arquiteto I-7; decisão do dono, ver "Alternativas descartadas"); tela com nome do dispositivo e identificador de exibição (viram "aberto").

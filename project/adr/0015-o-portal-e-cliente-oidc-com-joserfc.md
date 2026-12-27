# 0015: O portal é cliente OIDC, com `joserfc` e a biblioteca padrão

**Data:** 2026-12-27. **Status:** decidido pelo dono (plano da primeira fatia do login).

## Contexto
O ADR 0012 (item 3) pede que o portal entre pelas pessoas através de um emissor OIDC configurável, e o ADR 0013 (item 3) pede avaliação própria antes de verificar um token de terceiro. Sem login não há `authorize`, e o anchor já chama `/oauth/authorize`.

## Decisão
1. **Fluxo authorization code com PKCE `S256`**, escrito em `apps/accounts`: três pedidos HTTP (discovery, token, chaves) com `http.client` e a verificação do `id_token` com **`joserfc`**, que já vinha com o Authlib e passa a ser dependência direta. `RS256` fixo.
2. **Todo login pede a senha** (`prompt=login`, `max_age=0`) e o `auth_time` tem de ser posterior ao início do login, com **5 s** de folga de relógio (as outras claims de tempo têm 60 s). Portal e emissor precisam de NTP.
3. **Sessão do Django no banco, 12 h fixas**, sem `contrib.auth`; cookies `__Host-`. A sessão guarda a conta, a hora e o hash do `state` que entrou: só o "voltar" desse retorno vai para a página inicial. Qualquer outro retorno sem login em andamento mostra a falha, mesmo com alguém logado, para quem tentou entrar não cair na conta aberta. **A tela de consentimento do `authorize` precisa dizer de quem é a conta.**
4. **A identidade é o par (`issuer`, `subject`).** Nunca se vincula por e-mail. **Atualização de 2026-12-27 (decisão do dono):** o login pede o escopo `email` e a conta guarda o último e-mail em `Account.email`, só para mostrar (consentimento) e avisar (ADR 0011, item 8), nunca para achar ou vincular conta. Só entra com `email_verified` igual a `true` (booleano) e no formato de um endereço comum: `atext` da RFC 5322, um `@`, domínio com letras, números, ponto e hífen, até 254. Caracteres fora disso trocam o destinatário de um cabeçalho ou enganam quem lê; o custo é recusar e-mail internacional. Cada login substitui o valor, ou o apaga, e o log diz só o motivo (`missing`, `not verified`, `not usable`). O login continua valendo sem e-mail.
5. **O portal gera o `account_id`** (`Account.id`). Isso restringe o contrato dos produtos web (P-10).
6. **Sem exceção de desenvolvimento** para o emissor: https e host que não seja loopback.

## Alternativas descartadas
- **Cliente OIDC do Authlib ou `mozilla-django-oidc`:** trazem estado, redirecionamento e sessão com padrões que teríamos de desligar um a um; o que fica por nossa conta aqui são três pedidos e as conferências.
- **PyJWT para verificar:** o `joserfc` já estava na árvore e os avisos recentes do PyJWT ficam justamente na verificação e na leitura de JWK (ADR 0013).

## Consequências
- A validação do login é código nosso: um erro ali é tomada de conta. Os testes usam um emissor falso; **Keycloak real não foi medido** (P-05), e se ele não devolver `auth_time` o login falha fechado.
- **Trocar o emissor configurado dá conta nova a todo mundo.**
- `Account.sessions_valid_after` derruba as sessões de uma conta; hoje só se escreve à mão, e **não** revoga credencial de aparelho.
- O `authorize` volta para si depois do login: o destino vai dentro do login pendente, nunca num parâmetro `next` (Sessão 43). `start_login` só aceita `/` e `/oauth/authorize?`, e o destino é remontado dos campos já validados. O pendente vale 15 min, o que o anchor espera (decisão do dono, Sessão 43; antes eram 10).
- O "Sair" encerra só a sessão do portal. A do emissor continua, e por isso todo login pede a senha.
- **E-mail é dado pessoal** no banco, no WAL e nos backups; não há ainda regra de retenção nem de exclusão. Uma segunda identidade na mesma conta reabre a decisão, porque o último login sobrescreve o e-mail da outra. Quem tomar a conta no emissor troca o e-mail guardado, e o aviso não chega à pessoa.
- A conta vazia não diz **por que** está vazia: a tela que pedir para confirmar o e-mail erra quando o emissor não o manda ou quando ele não passa no formato.

## Divergências
- **ADR 0003** fala em provedor por identidade; aqui o que identifica é o emissor OIDC configurado, um só.
- **ADR 0012, item 3(a):** vale sem exceção de desenvolvimento.
- **ADR 0014** (Authlib) continua valendo só para o lado servidor (`token` e `revoke`).

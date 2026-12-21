# 0012: O login de pessoas nos produtos web vive no arven; os produtos não guardam senha de login

**Data:** 2026-12-21. **Status:** decisão do dono (2026-12-21, conversa no workspace sobre o MixRoom; self-host e `account_id` global decididos na mesma data); **proposto** até o dono ler o texto. Estende o [ADR 0008](0008-arven-e-o-unico-dono-de-conta-e-cobranca.md) de "conta e cobrança" para o login de pessoas nos produtos web. Nenhum código escrito. Lido por `security-auditor` e `arquiteto` em duas rodadas em 2026-12-21 (relatórios no scratchpad da sessão, não versionados); este texto aplica os achados, com as duas perguntas que sobraram (staff e Warden) respondidas pelo dono no mesmo dia.

## Contexto
O ADR 0008 fez do arven o único dono de conta, planos, cobrança e entitlements, pensando nos produtos que cobram (Warden hospedado e TruthID; o anchor é o primeiro pago, ADR 0010). Dois produtos web fora desse grupo precisam de usuário:
- **bahazar** (jogo de economia virtual): login próprio hoje, `django-allauth` headless com `accounts.User` (UUID) e senha no banco do bahazar (`bahazar/project/adr/0008`). Não vai a produção sem provedor de e-mail e verificação obrigatória.
- **MixRoom** (nome provisório; organizador de partidas de CS2): sem código; o repo existe só com documentação (`Arven-Labs/mixroom`, PR #1). Gratuito. A tentação era copiar o `accounts` do bahazar.

Sem uma regra escrita, cada produto traria sua base de senhas, reset, verificação de e-mail e proteção contra força bruta, que é a área de maior risco (AGENTS.md §4) e o que o [ADR 0003](0003-conta-unica-com-multiplas-identidades.md) manda não construir.

## Decisão
1. **Escopo: login de pessoa numa conta de produto web**: cadastro, senha, recuperação, verificação de e-mail, as identidades de login do ADR 0003 (e-mail e senha, Google, depois GitHub, TruthID e Apple) e a sessão do portal. Vale para produto web **com conta de usuário**, pago ou grátis.
2. **Fica fora desta decisão** (não é login de pessoa num produto web):
   - credenciais de máquina e de API (chave de API do Warden e do polis);
   - identidades criptográficas P2P (kin, herald, nodus) e o protocolo do TruthID;
   - **senhas e frases de cifra no cliente** (arca, anchor, kin): nunca vão ao arven nem ao IdP e **nunca derivam da senha de login**, porque o servidor não pode poder decifrar o backup (ADR 0010);
   - contas externas ligadas ao perfil do produto (por exemplo um SteamID no MixRoom): são dado do produto, não abrem sessão e, se usadas para algo de confiança, exigem prova de posse;
   - o **painel de operador do polis** (`django.contrib.auth` com TOTP, `polis/project/adr/0019`): admin de implantação. **Não é exceção genérica:** nos produtos web o staff (moderador, admin) entra por OIDC como qualquer pessoa. **Decidido pelo dono (2026-12-21, pergunta de opção, "Recomendada"):** o staff entra **só por OIDC**, com uma flag local de papel; nenhuma senha local, nem para o superusuário. Em produção o backend de senha do Django (`ModelBackend`) fica fora de `AUTHENTICATION_BACKENDS` e toda linha local tem senha inutilizável, com teste no CI que carrega o settings de produção.
3. **O produto web é cliente OIDC.** Fala **OIDC padrão (authorization code com PKCE `S256`, ADR 0003) com um emissor configurável**, sem tabela de senha de login nem tela de cadastro. Regra única (os outros itens a citam), em dois tempos:
   - **(a) Na subida:** em produção o produto recusa um emissor que não seja `https`, que seja loopback (`localhost`, `*.localhost`, `127.0.0.0/8`, `::1`, `0.0.0.0`) ou que traga `userinfo`, query ou fragmento, e confere o discovery (`issuer` igual ao configurado). A recusa vem **ligada por padrão** no settings base e só o settings de dev a desliga, por uma flag de nome explícito (falha fechada). O host é normalizado antes de comparar (minúsculas, sem ponto final, IP pelo `ipaddress`). Esta lista é esforço contra erro acidental, não fronteira: um falso com TLS em nome público passa. **Na implantação da Arven Labs a conferência forte é a igualdade com o emissor fixo** (`https://conta.arvenhub.com`, host do ADR 0011), num teste da configuração dessa implantação.
   - **(b) A cada login:** o produto recusa `id_token` cujo `iss`, `aud == client_id`, assinatura (JWKS do próprio emissor), `exp` ou `nonce` não conferem.
4. **Self-host (decisão do dono, 2026-12-21):** na implantação da Arven Labs o emissor é o arven. Quem hospeda por conta própria aponta o emissor para o próprio IdP. Isso preserva "self-host como cidadão de primeira classe" (`SPEC.md`).
5. **Chave do usuário.** A chave externa que o produto guarda é o par **(`iss`, `sub`)**, o `sub` como texto, nunca derivada de outro claim. O produto recusa o login cujo `iss` difere do gravado na linha; trocar de emissor é migração explícita, nunca reaproveitamento das linhas (um `sub` só é único dentro do seu emissor). **Na implantação da Arven Labs o emissor entrega `sub = account_id`** (decisão do dono, 2026-12-21: `account_id` global; UUID v7 minúsculo com hífens, ADR 0009), e a conferência de forma canônica é dessa implantação, não do produto. E-mail, nome de usuário e avatar não são chave. Dentro do produto, uma linha local por conta (chave primária local própria, que **não** vira o `account_id`) guarda o `account_id`, único e imutável **enquanto a conta existe**. O `account_id` só entra no produto por `id_token` validado; nunca por parâmetro da URL de retorno, cookie escrito pelo cliente ou cabeçalho; e não aparece em URL, tela nem API pública (o UUID v7 carrega a data de criação). O id local também não vai a outros produtos.
6. **Risco aceito: correlação entre produtos.** O mesmo `account_id` em todas as bases permite ligar a pessoa entre produtos, e o arca já usa `sha256(account_id)` como prefixo pseudônimo de backup (ADR 0019 do arca, "só pseudonimização"). **Contrapartida obrigatória no P-10:** quando a conta é excluída no arven, o produto **apaga ou desvincula** os dados ligados a ela: o `account_id` e os campos pessoais (nome, avatar, e-mail) saem da linha local; o que outra conta referencia (trocas, vendas, partidas de 10 jogadores, lançamentos append-only) permanece pelo id local. *Mudança minha, fora do pedido literal ("apaga"), reversível e dita ao dono: apagar tudo é impossível no bahazar (chaves estrangeiras `PROTECT` e ledger append-only) e destruiria o histórico de outras pessoas.* Mecanismo a definir no P-10; o Back-Channel Logout **encerra sessão, não exclui conta**, então não serve para isto (candidato: evento `account-purged` do OpenID RISC, não lido), e o produto precisa de reconciliação para quem estava fora do ar quando a conta foi excluída.
7. **Cada produto continua dono dos próprios dados** (ADR 0008): o arven guarda conta, plano e entitlement, não partidas, inventário nem saldo.
8. **Produtos sem login (anchor local, tier grátis offline)** continuam funcionando sem o arven (`SPEC.md`, "Entitlements offline-first").
9. **Provedor falso em desenvolvimento:** é **outro processo**, um servidor OIDC de teste, não um ramo de código do produto. O produto só troca o emissor pela configuração (item 3(a) vale em produção), e um teste no CI carrega o settings de produção e confere a recusa. O falso emite o `sub` no mesmo formato do real. Dados criados sob o falso nunca migram para produção. (Nos protótipos do Keycloak o falso era o IdP *upstream*, não um substituto do arven; a analogia é só de prática.)

## Riscos aceitos
O login único concentra a identidade, e `SPEC.md` já registra isso ("um bug de auth em um backend único expõe todos os projetos"; "ponto único de falha e de ataque"). Centralizar continua melhor que N bases de senha. O que passa a valer para todos os produtos:
- **Bloqueio:** depois de 40 falhas o R5 recusou também a senha certa (ADR 0011), então quem sabe o e-mail pode trancar o dono fora de todos os produtos.
- **Posse da caixa de e-mail** dá a conta (K4 do 2º protótipo, ADR 0011), agora com alcance maior.
- **Disponibilidade:** com o arven ou o IdP fora do ar ninguém faz login novo. O produto mantém **sessão própria** depois do login, com teto de vida, sem consultar o IdP a cada requisição, para a queda barrar só logins novos.
- **Sessão sobrevive à recuperação da conta:** quem tomou a conta pela caixa de e-mail continua logado nos produtos depois que a vítima recupera. Mitigação exigida no P-10: os eventos de segurança do arven (reset, recuperação, desativação, exclusão) encerram as sessões dos produtos, por Back-Channel Logout ou evento. Trade-off: mais acoplamento de disponibilidade (OIDC Back-Channel Logout, citado de memória; conferir em openid.net).
- **Token de outro produto:** um cliente por produto e o item 3(b) impedem que um token emitido ao MixRoom valha no bahazar.

## O que isto permite afirmar e o que NÃO permite
- **Permite:** que, quando o arven tiver login, MixRoom e bahazar não construam senha, reset nem verificação de e-mail; que o allauth do bahazar é **provisório**; que o MixRoom nasce sem tabela de senhas de login.
- **Não permite:**
  - dizer que o login do arven existe ou quando existirá: sem código; P-05 (IdP) e P-09 abertos; Google real e memória do servidor não medidos (ADR 0007, "Não verificado");
  - dizer que o contrato web está fechado. **Há direção, não contrato:** `SPEC.md` (OIDC com código e PKCE, cookies host-only, sem cookie em `.dominio`) e ADR 0003 (PKCE `S256` em todo cliente). O ADR 0011 cobre só o anchor. Falta o contrato web, item **P-10**;
  - dizer quem **gera** o `account_id` num fluxo web: o `sub` padrão do Keycloak não é o `account_id` sem mapper ou sem o portal como emissor, e o caso difícil é o 1º login iniciado por um produto, por quem nunca abriu o portal. É a pergunta central do P-10;
  - dizer que o Keycloak é o IdP final (ADR 0007: condicionado);
  - dizer que a migração do bahazar tem custo medido: não está implantado e as contas são de desenvolvimento; a migração toca `accounts.User`, a autenticação da API e o frontend de login (as chaves estrangeiras para o `User` **não** precisam mudar, item 5). O mapa para `account_id` **nunca** é por igualdade de e-mail (ADR 0003): o e-mail do bahazar é `optional` e não prova posse.

## Inventário (o que existe fora do arven hoje, lido em 2026-12-21)
- **polis:** operador com senha e TOTP (`polis/project/adr/0019-autenticacao.md`): **fora**, é admin de implantação (item 2).
- **trellis:** ponte OIDC própria do TruthID para o login web do Forgejo (`trellis/project/adr/0004` e `0006`): **não decidido aqui**; é uma 2ª ponte de TruthID além da prevista no ADR 0003. Se entrar, item no repo do trellis.
- **warden (hub hospedado):** a senha com que o membro entra no hub **também embrulha a chave de cifra dele** (`warden/crates/warden-bootstrap/src/member_crypto.rs:4-9`); tem ainda pareamento e TruthID (`warden/project/HOSPEDAGEM.md:307`). **Decidido pelo dono (2026-12-21, pergunta de opção, "Recomendada"): fica fora por enquanto.** A regra do item 2 (senha de cifra nunca vai ao arven nem deriva da senha de login) vale e o hub **não** é migrado por este ADR. Se entrar, é decisão e item próprios no repo do Warden, depois de separar a senha de login da chave de cifra (`member_crypto.rs:4-9`). Item no PENDING do Warden: **não aberto por este PR** (o arven não escreve no repo dele).
- **truthid/site:** `Customer` e `Identity` com login por Google, congelado (ADR 0008): continua congelado; entra pelo arven quando houver cobrança.
- **bahazar:** allauth (provisório; ADR 0025 do bahazar). **MixRoom:** sem login (ADR 0001 do MixRoom, PR #1).

## Alternativas descartadas
- **Copiar o `accounts` do bahazar para o MixRoom:** 2ª base de senhas, contra os ADR 0003 e 0008.
- **Fazer o MixRoom dentro do bahazar:** acopla um organizador de partidas a um jogo de economia virtual sem resolver a identidade.
- **Cada produto com seu IdP:** o usuário teria N contas.
- **Contrato próprio do arven para produtos web:** protocolo inventado em área §4, como a 1ª versão do ADR 0011; preferimos OIDC padrão.
- **`account_id` = id do usuário no Keycloak:** contraria o ADR 0009 ("nunca id de provedor") e prende a chave do ecossistema ao IdP.
- **Identificador por produto (pairwise):** fecharia a correlação, mas muda o ADR 0009 e cria mapa extra; descartado pelo dono em 2026-12-21 (item 6 registra o risco).

## Consequências
- **O MixRoom só entra em produção com usuários reais depois que o arven tiver login.** O arven hoje trabalha para o anchor (produto da vez do dono, registrado no repo do workspace), que vem antes; o MixRoom atrasa junto. Em desenvolvimento vale o item 9.
- **O bahazar mantém o allauth até a migração** e só sai do desenvolvimento depois dela (ADR 0025 do bahazar, item 3). A migração tem ADR próprio no bahazar, depois do P-10, e leva a exclusão do item 6.
- **Custo de reverter:** (a) o endereço do emissor e o cadastro do cliente são baratos de trocar porque o produto fala OIDC padrão; (b) a coluna `account_id` no banco do produto custa um remapeamento; (c) a sessão do produto muda com o P-10. Hoje nada está implementado.
- **Item P-10** no `PENDING.md`: contrato de login para produtos web.
- Registros irmãos: ADR 0025 do bahazar (bahazar#1692, rascunho) e ADR 0001 do MixRoom (mixroom#1, rascunho).

## Não verificado
- Nada executado; só documentos. Lidos em 2026-12-21: `SPEC.md`, ADR 0003, 0007, 0008, 0009 e 0011 deste repo; ADR 0008 do bahazar; ADR 0019 do polis, 0004 e 0006 do trellis, 0010 do anchor, 0019 do arca e `member_crypto.rs` do Warden (via revisores, `origin/main`).
- De memória, não conferido em openid.net: `sub` único só dentro do `iss`, Back-Channel Logout, RISC `account-purged`, Discovery (RFC 8414), Steam OpenID 2.0. Do Keycloak 26.x: se aceita `sub` por mapper, se o atributo `account_id` pode ser editável pelo próprio usuário (tem de ser só de administrador, com teste) e se gera UUID aleatório. Do Forgejo como provedor: o `sub` numérico.
- A sonda da recusa do emissor mediu só o parser de URL do Python (lista de casos no scratchpad); não há código de produto.
- `UUIDField` do Django no PostgreSQL: tipo `uuid` nativo, `str(uuid.UUID)` canônico (documentado, não medido). Comparar pelo ORM, nunca como texto cru.

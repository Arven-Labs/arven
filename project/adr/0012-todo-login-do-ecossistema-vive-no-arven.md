# 0012: O login de pessoas nos produtos vive no arven; os produtos não guardam senha de login

**Data:** 2026-12-21. **Status:** decisão do dono (2026-12-21, conversa no workspace sobre o MixRoom; self-host e `account_id` global decididos na mesma data); **proposto** até o dono ler o texto. Estende o [ADR 0008](0008-arven-e-o-unico-dono-de-conta-e-cobranca.md) de "conta e cobrança" para o login de pessoas. Nenhum código escrito. Revisado por `security-auditor` e `arquiteto` em 2026-12-21 (relatórios no scratchpad da sessão, não versionados); este texto aplica os achados.

## Contexto
O ADR 0008 fez do arven o único dono de conta, planos, cobrança e entitlements, pensando nos produtos que cobram (anchor, Warden hospedado, TruthID). Dois produtos de web fora desse grupo precisam de usuário:
- **bahazar** (jogo de economia virtual): login próprio hoje, `django-allauth` headless com `accounts.User` (UUID) e senha no banco do bahazar (`bahazar/project/adr/0008`). Não vai a produção sem provedor de e-mail e verificação obrigatória.
- **MixRoom** (nome provisório; organizador de partidas de CS2): ainda sem código; o repo existe só com documentação (`Arven-Labs/mixroom`, PR #1). Gratuito. A tentação era copiar o `accounts` do bahazar.

Sem uma regra escrita, cada produto traria sua base de senhas, reset, verificação de e-mail e proteção contra força bruta, que é a área de maior risco (AGENTS.md §4) e o que o [ADR 0003](0003-conta-unica-com-multiplas-identidades.md) manda não construir.

## Decisão
1. **Escopo: login de pessoa numa conta de produto**, isto é, cadastro, senha, recuperação, verificação de e-mail, as identidades de login do ADR 0003 (e-mail e senha, Google, depois GitHub, TruthID e Apple) e a sessão do portal. Vale para produto de web **com conta de usuário**, pago ou grátis.
2. **Fica fora desta decisão** (não é login de pessoa):
   - credenciais de máquina e de API dos produtos (chave de API do Warden, do polis);
   - identidades criptográficas P2P (kin, herald, nodus) e o protocolo do TruthID;
   - **senhas e frases de cifra no cliente** (arca, anchor, kin): nunca vão ao arven nem ao IdP e **nunca derivam da senha de login**, porque o servidor não pode poder decifrar o backup (ADR 0010);
   - contas externas ligadas ao perfil do produto (por exemplo um SteamID no MixRoom): são dado do produto e não abrem sessão;
   - contas de operador de uma implantação (polis, `django.contrib.auth` com TOTP, `polis/project/adr/0019`).
3. **Os produtos de web (MixRoom, bahazar) são clientes OIDC.** Eles não têm tabela de senha de login nem tela de cadastro. O produto fala **OIDC padrão (authorization code com PKCE `S256`, ADR 0003) com um emissor configurável**: o endereço do emissor vem da configuração da implantação, e o produto recusa subir em produção se o emissor não for `https` e se o `iss`, o `aud` do `id_token` e a assinatura (JWKS do próprio emissor) não conferirem.
4. **Self-host (decisão do dono, 2026-12-21):** na implantação da Arven Labs o emissor é o arven. Quem hospeda o produto por conta própria aponta o emissor para o próprio IdP. Isto preserva "self-host como cidadão de primeira classe" (`SPEC.md`). Em self-host a chave do usuário é o `sub` do emissor configurado; na implantação da Arven Labs é o `account_id`.
5. **O `account_id` é global entre os produtos da Arven Labs (decisão do dono, 2026-12-21):** UUID v7 minúsculo com hífens (ADR 0009), a única chave de usuário entre projetos. E-mail, nome de usuário e avatar não são chave. Dentro do produto, uma linha local por conta com `account_id` **único e imutável** é permitida e recomendada (o id local não sai do produto; a chave primária local não precisa mudar). **O `account_id` só entra no produto por `id_token` validado** (ou pela troca do code em canal de servidor), nunca por parâmetro da URL de retorno, cookie escrito pelo cliente ou cabeçalho; a entrada aceita só a forma canônica. O `account_id` não aparece em URL, tela nem API pública do produto (o UUID v7 carrega a data de criação).
6. **Risco aceito: correlação entre produtos.** O mesmo `account_id` em todas as bases permite ligar a pessoa entre produtos, e o arca já usa `sha256(account_id)` como prefixo pseudônimo de backup (ADR 0019 do arca, "só pseudonimização"). **Contrapartida obrigatória no P-10:** quando a conta é excluída no arven, o produto apaga os dados ligados a ela (mecanismo a definir: evento do arven ou OpenID Connect Back-Channel Logout).
7. **Cada produto continua dono dos próprios dados** (ADR 0008): o arven guarda conta, plano e entitlement, não partidas, inventário nem saldo.
8. **Produtos sem login (anchor local, tier grátis offline)** continuam funcionando sem o arven (`SPEC.md`, "Entitlements offline-first").
9. **Provedor falso em desenvolvimento:** é **outro processo**, um servidor OIDC de teste, não um ramo de código do produto. O produto só troca o emissor pela configuração; em produção recusa emissor `http`, `localhost` ou `127.0.0.1`, e um teste no CI de cada produto carrega o settings de produção e confere essa recusa. O falso emite o `account_id` no mesmo formato do real. Dados criados sob o falso nunca migram para produção. (Nos protótipos do Keycloak o falso era o IdP *upstream*, não um substituto do arven; a analogia é só de prática.)

## Riscos aceitos
O login único concentra a identidade, e `SPEC.md` já registra isso ("um bug de auth em um backend único expõe todos os projetos"; "ponto único de falha e de ataque"). Centralizar continua melhor que N bases de senha, e o que passa a valer para todos os produtos:
- **Bloqueio:** depois de 40 falhas o R5 recusou também a senha certa (ADR 0011), então quem sabe o e-mail pode trancar o dono fora de todos os produtos.
- **Posse da caixa de e-mail** dá a conta (K4 do 2º protótipo, ADR 0011), agora com alcance maior.
- **Disponibilidade:** com o arven ou o IdP fora do ar ninguém faz login novo. Mitigação exigida no P-10: o produto mantém **sessão própria** depois do login, sem consultar o IdP a cada requisição, para a queda barrar só logins novos.
- **Token de outro produto:** o P-10 exige um cliente por produto e a validação de `iss`, `aud == client_id`, assinatura, `exp` e `nonce` (OpenID Connect Core 1.0, citado de memória; conferir em openid.net), para um token emitido ao MixRoom não valer no bahazar.

## O que isto permite afirmar e o que NÃO permite
- **Permite:** que, quando o arven tiver login, MixRoom e bahazar não construam senha, reset nem verificação de e-mail; que o allauth do bahazar é **provisório**; que o MixRoom nasce sem tabela de senhas.
- **Não permite:**
  - dizer que o login do arven existe ou quando existirá: sem código; P-05 (IdP) e P-09 abertos; Google real e memória do servidor não medidos (ADR 0007, "Não verificado");
  - dizer que o contrato de login para produtos web está fechado. **Há direção, não contrato:** `SPEC.md` (OIDC com código e PKCE, cookies host-only, sem cookie em `.dominio`) e ADR 0003 (PKCE `S256` em todo cliente). O ADR 0011 cobre só o anchor (OAuth do portal com loopback, sem falar direto com o IdP). Falta o contrato web, item **P-10**;
  - dizer de onde nasce o `account_id` num fluxo web: o `sub` padrão do Keycloak não é o `account_id` do arven (`identities`, ADR 0003) sem um mapper ou sem o portal como emissor. É a pergunta central do P-10;
  - dizer que o Keycloak é o IdP final (ADR 0007: condicionado);
  - dizer que a migração do bahazar tem custo medido: o bahazar não está implantado e as contas são de desenvolvimento; a migração toca `accounts.User`, a autenticação da API, o frontend de login e 18 chaves estrangeiras (contagem do arquiteto, não reconferida). O mapa para `account_id` **nunca** se faz por igualdade de e-mail (ADR 0003): o e-mail do bahazar é `optional` e não prova posse; vale vínculo com as duas sessões autenticadas ou recriar as contas de dev.

## Inventário (o que existe fora do arven hoje, lido em 2026-12-21)
- **polis:** contas de operador com senha e TOTP (`polis/project/adr/0019-autenticacao.md`): **fora**, é admin de implantação (item 2).
- **trellis:** ponte OIDC própria do TruthID para o login web do Forgejo (`trellis/project/adr/0004` e `0006`): **não decidido aqui**; é uma 2ª ponte de TruthID além da prevista no ADR 0003. Se entrar, item no repo do trellis.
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
- **O MixRoom só entra em produção com usuários reais depois que o arven tiver login.** O arven hoje trabalha para o anchor (produto da vez, `docs/produto-da-vez.md`), que vem antes; o MixRoom atrasa junto. Em desenvolvimento vale o item 9.
- **O bahazar mantém o allauth até a migração** e só sai do desenvolvimento depois dela (ADR 0025 do bahazar, item 3: proposto, não mesclado). A migração tem ADR próprio no bahazar, depois do P-10.
- **Custo de reverter:** (a) o endereço do emissor e o cadastro do cliente são baratos de trocar porque o produto fala OIDC padrão; (b) a coluna `account_id` no banco do produto custa um remapeamento; (c) a sessão do produto muda com o P-10. Hoje nada está implementado.
- **Item P-10** no `PENDING.md`: contrato de login para produtos web (onde nasce o `account_id` e como chega ao `id_token`, `redirect_uri`, sessão, logout, exclusão de conta, consentimento por cliente).
- Registros irmãos: ADR 0025 do bahazar (PR bahazar#1692, rascunho) e ADR 0001 do MixRoom (PR mixroom#1, rascunho).

## Não verificado
- Nada executado; só documentos. Lidos em 2026-12-21: `SPEC.md`, ADR 0003, 0007, 0008, 0009 e 0011 deste repo; ADR 0008 do bahazar; ADR 0019 do polis, 0004 e 0006 do trellis, 0010 do anchor, 0019 do arca (via revisores, `origin/main`).
- Se o Keycloak 26.x gera o id de usuário como UUID aleatório, aceita `account_id` como atributo ou `sub` por mapper, e se o Back-Channel Logout cobre a exclusão de conta: não lidos.
- `UUIDField` do Django no PostgreSQL: o tipo é `uuid` nativo e o `str(uuid.UUID)` do Python sai canônico (documentado, não medido aqui). Comparar pelo ORM, nunca como texto cru.
- Se o MixRoom vai precisar de SteamID ou login pela Steam: sem decisão; seria dado do produto (item 2), não login.

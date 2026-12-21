# 0012: Todo login do ecossistema vive no arven; os produtos não guardam senha

**Data:** 2026-12-21. **Status:** decisão do dono (2026-12-21, conversa no workspace sobre o MixRoom); **proposto** até o dono ler o texto. Estende o [ADR 0008](0008-arven-e-o-unico-dono-de-conta-e-cobranca.md) de "conta e cobrança" para "toda autenticação". Nenhum código escrito.

## Contexto
O ADR 0008 fez do arven o único dono de conta, planos, cobrança e entitlements, mas pensando nos produtos que cobram (anchor, Warden hospedado, TruthID). Dois projetos fora desse grupo precisam de usuário:
- **bahazar** (jogo de economia virtual): tem hoje login próprio, `django-allauth` em modo headless com `accounts.User` (UUID) e senha no banco do bahazar (`bahazar/project/adr/0008`). Não está pronto para produção (e-mail `optional`, D3 aberto).
- **MixRoom** (nome provisório; organizador de partidas de CS2 entre amigos): ainda sem repo, e gratuito. A tentação óbvia era copiar o `accounts` do bahazar.

Sem uma regra escrita, cada produto novo traria sua própria base de senhas, reset de senha, verificação de e-mail e proteção contra força bruta, que é a área de maior risco (AGENTS.md §4) e justamente o que o [ADR 0003](0003-conta-unica-com-multiplas-identidades.md) manda não construir.

## Decisão
1. **Toda autenticação do ecossistema vive no arven**: cadastro, login, senha, recuperação, verificação de e-mail, vínculo de identidades (ADR 0003) e sessão do portal. Isto vale para **qualquer produto, pago ou grátis**, existente ou futuro.
2. **Nenhum outro produto guarda senha nem tem fluxo de login próprio.** Produto de web (MixRoom, bahazar) é *cliente* do arven: redireciona para o portal, recebe o resultado e guarda só o `account_id` (UUID v7 minúsculo com hífens, ADR 0009) como chave do usuário, mais os dados de perfil que são do próprio produto.
3. **O `account_id` é a única chave de usuário entre projetos.** E-mail, nome de usuário e avatar não são chave (o e-mail muda; o Apple pode devolver e-mail relay, ADR 0003).
4. **Cada produto continua dono dos próprios dados** (ADR 0008 e `SPEC.md`): o arven guarda conta, plano e entitlement, não partidas, inventário nem saldo.
5. **Produtos sem login (anchor local, tier grátis offline)** continuam funcionando sem o arven (`SPEC.md`, "Entitlements offline-first"). Esta decisão não obriga ninguém a ter conta para usar o que roda local.
6. **Em desenvolvimento**, um produto pode usar um **provedor de identidade falso** (como nos protótipos do Keycloak), nunca em produção. O falso é descartável e não vira o login do produto.

## O que isto permite afirmar e o que NÃO permite
- **Permite:** que, quando o arven tiver backend, MixRoom e bahazar não precisam (e não devem) construir senha, reset ou verificação de e-mail; que o allauth do bahazar é **provisório**; que o MixRoom nasce sem tabela de senhas.
- **Não permite:**
  - dizer que o login do arven existe ou quando existirá: o backend segue sem código, e o P-05 (IdP) e o P-09 (contrato) seguem abertos, com Google real e memória do servidor ainda não medidos (ADR 0007, "Não verificado");
  - dizer qual **protocolo** os produtos web usam com o arven. O ADR 0011 (proposto) define o contrato do **anchor** (OAuth 2.0 com código, PKCE e loopback, credencial de renovação do próprio arven, sem falar direto com o IdP). Para produtos de web (cliente confidencial ou público, sessão por cookie, `redirect_uri`, tempo de vida) **não há contrato escrito**; vira o item P-10;
  - prometer que o Keycloak é o IdP final (ADR 0007: condicionado);
  - dizer que a migração do bahazar tem custo conhecido: o bahazar tem usuários e dados ligados ao `User` local, e o mapeamento para `account_id` não foi desenhado.

## Alternativas descartadas
- **Copiar o `accounts` (allauth) do bahazar para o MixRoom:** cria a 2ª base de senhas do ecossistema, contra o ADR 0008 e o ADR 0003, e duplica correções de segurança de autenticação em dois repos.
- **Fazer o MixRoom dentro do bahazar para reaproveitar o login:** acopla um organizador de partidas a um jogo de economia virtual (domínio, CI e público diferentes) sem tirar o problema de fundo, que é a identidade ser local ao bahazar.
- **Cada produto com seu IdP:** o oposto de conta única; o usuário teria N contas e o vínculo entre produtos não existiria.

## Consequências
- **O MixRoom só entra em produção com usuários reais depois que o arven tiver login.** Se o arven atrasar, ele atrasa junto; o arven hoje trabalha para o anchor (produto da vez, `docs/produto-da-vez.md`), que vem antes. Em desenvolvimento vale o provedor falso (item 6).
- **O bahazar mantém o allauth até a migração** e não ganha usuários reais de produção antes disso, porque o ADR 0008 dele já o barra (e-mail obrigatório e provedor ainda pendentes). A migração precisa de ADR próprio no bahazar (mapa `User` local para `account_id`, quem faz o vínculo dos dados), escrito quando o P-10 existir.
- **Custo de reverter:** baixo agora (nada implementado); alto depois de haver contas e produtos ligados ao `account_id`, o mesmo juízo do ADR 0007 para o IdP.
- **Novo item P-10** no `PENDING.md`: contrato de login para produtos de web (MixRoom, bahazar), depois do P-05 e do P-09.
- Registros irmãos: ADR 0008 do bahazar (marcado provisório) e ADR 0001 do MixRoom.

## Não verificado
- Nada executado; só documentos. O texto do ADR 0008 do bahazar foi lido em 2026-12-21 (`bahazar/project/adr/0008-autenticacao-allauth-headless-e-usuario-uuid.md`), e o ADR 0011 deste repo foi lido na mesma data; o item P-09 do `PENDING.md` foi lido na linha inteira.
- Se o `account_id` UUID v7 serve de chave em Django (UUIDField) sem custo: esperado, não medido.
- O `security-auditor` e o `arquiteto` ainda não leram este ADR (devem ler antes de o PR sair de rascunho, AGENTS.md §4).

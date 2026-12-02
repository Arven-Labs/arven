# 0003: Conta única com múltiplas identidades de login

**Data:** 2026-12-02

## Contexto
O `SPEC.md` deixava em aberto se o TruthID seria obrigatório ou se o e-mail seria a porta de entrada (P-01). O trade-off é fricção para o usuário comum contra uma base de usuários própria. Entitlements são tokens assinados e verificáveis offline, então o login só importa para o portal de conta e a cobrança, não para rodar os produtos.

## Decisão
- Uma **conta interna** (`account_id`) com **várias identidades** ligadas a ela: `identities(account_id, provider, subject)`. `provider` é `password`, `google`, `github`, `truthid` ou `apple`; `subject` é o id estável do provedor (nunca o e-mail).
- **v1:** e-mail e senha, e Google.
- **Depois da v1, sem migração de conta:** GitHub, TruthID e Apple.
- **Regra de vínculo:** uma identidade nova só se liga a uma conta existente (a) com a sessão já autenticada nessa conta, ou (b) quando o provedor garante que o e-mail é verificado. Igualdade de e-mail sozinha nunca vincula.
- **Anti-lockout:** perder o acesso a um provedor não pode trancar a conta; a conta precisa de uma segunda identidade ou de um caminho de recuperação definido antes de a v1 sair.

## Alternativas descartadas
- **TruthID obrigatório:** uma identidade só e nenhuma senha, mas exclui quem não tem wallet e depende de o TruthID estar pronto para uso real.
- **Só e-mail e senha:** mais simples, mas fecha a porta para o TruthID como identidade da organização, que o `SPEC.md` descreve como o ideal.
- **Auto-vínculo por e-mail igual:** conveniente, mas é vetor de account takeover quando o provedor não verifica o e-mail.

## Consequências
- Uma tabela de identidades em vez de colunas por provedor; novo provedor não muda o esquema.
- E-mail e senha traz hash de senha, reset e proteção contra força bruta. Isso favorece IdP pronto (Keycloak, Authentik, Ory) em vez de construir. **A pesquisa de IdP não foi feita** (`docs/pesquisa/reuso/arven.md`) e é a etapa 0 do P-05.
- Apple pode devolver e-mail "relay" privado; por isso o e-mail não é chave de vínculo.
- Fluxo entre subdomínios segue o `SPEC.md`: OIDC com authorization code e PKCE, cookies host-only no portal.
- **Gatilho de construção:** o primeiro produto decidir cobrar (ADR 0004). Até lá, nada é construído.
- Autenticação é área de AGENTS.md §4: antes de qualquer código de login, confirmação do dono e `security-auditor` antes de o PR sair de rascunho.

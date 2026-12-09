# 0003: Conta única com múltiplas identidades de login

**Data:** 2026-12-02

## Contexto
O `SPEC.md` deixava em aberto se o TruthID seria obrigatório ou se o e-mail seria a porta de entrada (P-01). O trade-off é fricção para o usuário comum contra uma base de usuários própria. Entitlements são tokens assinados e verificáveis offline, então o login só importa para o portal de conta e a cobrança, não para rodar os produtos.

## Decisão
- Uma **conta interna** (`account_id`) com **várias identidades** ligadas a ela: `identities(account_id, provider, subject)`. `provider` é `password`, `google`, `github`, `truthid` ou `apple`; `subject` é o id estável do provedor (nunca o e-mail).
- **v1:** e-mail e senha, e Google.
- **Depois da v1, sem migração de conta:** GitHub, TruthID e Apple.
- **Regra de vínculo:** uma identidade nova só se liga a uma conta existente (a) com a sessão já autenticada nessa conta, ou ~~(b) quando o provedor garante que o e-mail é verificado~~ (**(b) retirada da v1 pela errata de 2026-12-08, abaixo**). Igualdade de e-mail sozinha nunca vincula.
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

## Errata de 2026-12-08 (P-07)
**Contexto:** o protótipo de 2026-12-08 (`docs/pesquisa/arven/2026-12-08-prototipo-vinculo-de-contas.md` no repo do workspace; Keycloak 26.8.2 e Kratos v26.2.0, sem SMTP, com provedor OIDC de mentira) mostrou que nenhum dos dois realiza a regra (b) por padrão: o Keycloak exige fluxo montado pelo admin (a doc o chama de risco) e o `account_linking_mode: automatic` do Kratos só vale no Ory Network (schema lido, não testado). Realizá-la seria fluxo próprio na área mais arriscada (§4), da mesma classe dos avisos `gc94` (Logto) e `992q` (Zitadel).
- **Decisão (dono, "segue a recomendação", 2026-12-08):** a regra (b) sai da v1. Só se vincula (a) com a sessão já autenticada na conta, ou confirmando com a credencial já existente (padrão dos dois IdPs). Igualdade de e-mail continua nunca vinculando.
- **Reversível:** pode voltar depois de um teste com Google real e SMTP, que não foram medidos (nem o `email_verified` do Google, nem o atrito para o usuário).
- **Custo:** quem entra com Google usando o mesmo e-mail de uma conta de senha cai numa conta nova ou numa tela de confirmação, em vez de entrar direto. Nenhum IdP foi escolhido por isto.
- **TruthID (direção, não confirmada pelo dono do truthid):** a ponte fica do lado do arven (tela com QR mais o SDK, emitindo um `id_token` com `sub` estável para o IdP), porque o TruthID não faz redirecionamento de navegador (`truthid/project/AUTH_FLOW.md`, `truthid/sdk/README.md`). Não se sabe que valor estável ele entrega (wallet ou dispositivo) nem o custo. Fica depois da v1, como já era.
- **PKCE (dono, "pode ser", 2026-12-08):** PKCE com `S256` é obrigatório em todo cliente OIDC do portal; `plain` e a ausência de `code_challenge` são recusados. O critério de pronto de cada cliente inclui um teste que prova a recusa sem `code_challenge`. No Keycloak isso é configuração por cliente (`pkce.code.challenge.method=S256`, medido no S7 do protótipo); o padrão dele aceita sem. No Ory Hydra v26.2.0 é configuração global do servidor, `oauth2.pkce.enforced: true` (todos os clientes; `enforced_for_public_clients` cobre só os públicos), e o `plain` é sempre recusado (`GetEnablePKCEPlainChallengeMethod` devolve `false` fixo). **Lido no código do tag v26.2.0, não executado:** `spec/config.json` (bloco `oauth2.pkce`, sem atributo por cliente), `fosite/handler/pkce/handler.go` (`validateNoPKCE`, linhas 105-117) e `fositex/config.go:160-162`. A global atende "todo cliente"; o que o Hydra não permite é abrir exceção para um cliente. Se o IdP escolhido (P-05) não permitir exigir PKCE em todo cliente (por cliente ou global), a decisão volta ao dono; Authentik, Zitadel e Logto não foram lidos. Descartado: PKCE opcional para clientes confidenciais, porque os produtos podem ter clientes públicos (SPA, desktop).

# 0014: o `/oauth/token` usa o Authlib e a chave privada vem de um arquivo

**Data:** 2026-12-26. **Status: aceito** (escolhas do dono no chat e no plano aprovado; o que é escolha de implementação está marcado). **Sem deploy.**

## Contexto
A renovação do [ADR 0011](0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md) precisava de um endpoint HTTP e de um lugar para a chave privada que o [ADR 0009](0009-formato-do-token-de-entitlement-do-backup.md) assina. O `AGENTS.md` §4 pede padrão estabelecido em autenticação.

## Decisão
1. **Authlib 1.9.12** (decisão do dono) para o despacho do `grant_type` e o formato OAuth. Só `apps/oauth/server.py` o importa. A regra de renovação (`renewal.py`) não o conhece.
2. **A view recusa antes do Authlib**, que não faz estas conferências: método, Host, HTTPS, cabeçalho `Authorization` e a forma do formulário (`x-www-form-urlencoded` UTF-8, sem query, até 8 KiB e 20 campos, cada um uma vez, `grant_type` presente). Lido no código da 1.9.12: a checagem de transporte dele aceita `http` em `localhost` e em `127.0.0.1`, e com cliente `none` o `Authorization` é ignorado.
3. **Cliente fixo `anchor-desktop`, público**, com `refresh_token` e, desde a Sessão 38, `authorization_code`. A credencial é fixa: a renovação não grava nada além do último uso e não responde `refresh_token`.
4. **Credencial de renovação:** 32 bytes aleatórios em base64url sem preenchimento (43 caracteres), guardada como SHA-256 em hexadecimal. Nasce na troca do `code` (abaixo).
5. **Chave privada em arquivo** (decisão do dono), apontado por `ARVEN_PORTAL_SIGNING_KEY_FILE`, com `ARVEN_PORTAL_KID`, `_ISS` e `_AUD`. PEM PKCS8 Ed25519 sem senha, arquivo regular de até 4 KiB, não gravável por grupo ou outros, e diferente das duas chaves de teste públicas (P-11). Leitura ampla é aceita, porque segredo montado costuma ser `0644`. O processo do token não sobe sem ela (`config/wsgi_token.py`), e o do login não sobe **com** `ARVEN_PORTAL_SIGNING_KEY_FILE` (Sessão 48, [ADR 0016](0016-deploy-em-um-host-com-docker-compose.md), item 2).
6. **HTTPS:** `ARVEN_PORTAL_ALLOWED_HOSTS` sem padrão e sem curinga; `X-Forwarded-Proto` só com `ARVEN_PORTAL_BEHIND_TLS_PROXY=1`; o servidor não sobe se `AUTHLIB_INSECURE_TRANSPORT` existir.
7. **Fim da assinatura** (decisão do dono): é quando o acesso acaba; detalhe na atualização do ADR 0011.

## Respostas
O corpo de erro leva só `{"error": "<código>"}`: a descrição do Authlib diria qual conferência falhou.

| Situação | Resposta |
|---|---|
| token emitido | 200 `access_token`, `token_type: Bearer`, `expires_in: 3540`, sem `refresh_token` |
| forma do pedido errada | 400 `invalid_request` |
| `client_id` errado, ausente ou com `client_secret` | 400 `invalid_client` |
| com cabeçalho `Authorization` | 401 `invalid_client` |
| outro `grant_type` | 400 `unsupported_grant_type` |
| `scope` diferente do que a conta tem agora | 400 `invalid_scope` |
| credencial desconhecida, mal formada, vazia, revogada ou parada há 90 dias | 400 `invalid_grant` |
| conta encerrada | 400 `account_closed` |
| método diferente de `POST` | 405 |
| Host fora da lista, pedido sem HTTPS, sem endereço de cliente legível ou falha do banco | 503 `temporarily_unavailable` + `Retry-After: 30` |
| balde do endereço ou da credencial cheio (Sessão 39, ADR 0011) | 429 `rate_limited` + `Retry-After` (segundos até a janela virar) |

**Ordem (Sessão 39):** o limite é conferido depois da forma do pedido e antes do Authlib. Um pedido que seria `invalid_client` ou `invalid_grant` recebe 429 se o balde estiver cheio, e 503 se o banco estiver fora.

**Escolhas de implementação:**
- Host e HTTPS errados são defeito do portal. Com `invalid_request`, o anchor diria ao assinante que a conta foi recusada (achado do `security-auditor`).
- Um `refresh_token` vazio responde `invalid_grant`, o padrão do Authlib.
- Um pedido recusado por `scope` já contou como uso da credencial, como o da conta encerrada.

`no-store` vale para as respostas da view. Um 500 ou 404 do Django sai em HTML, e desde a Sessão 51 também com esse cabeçalho (ADR 0016).

## `POST /oauth/revoke` (RFC 7009, acrescentado em 2026-12-26, Sessão 37)

As mesmas conferências da decisão 2 antes do Authlib, com `token` no lugar de `grant_type`, o mesmo cliente `anchor-desktop` e o mesmo 503.

| Situação | Resposta |
|---|---|
| credencial revogada agora, já revogada, desconhecida, mal formada, parada há 90 dias ou de conta encerrada | 200 `{}`, sempre igual |
| qualquer `token_type_hint` | ignorado |
| `token` com exatamente dois pontos (um JWT) | 400 `unsupported_token_type` (decisão do dono) |
| `token` ausente ou vazio, ou forma do pedido errada | 400 `invalid_request` |
| `client_id` errado, ausente ou com `client_secret` | 400 `invalid_client` |

- A revogação é um `UPDATE` só, com `revoked_at IS NULL`: repetir não muda a data e uma renovação em andamento é esperada.
- Vale também para a credencial vencida por inatividade: a linha passa a ficar revogada.
- O JWT é reconhecido só pela forma, sem banco. Não vira oráculo: a credencial de renovação não tem ponto. Ele continua valendo até expirar (ADR 0011, item 8).
- A resposta não diz se a credencial existia. Quem tem uma credencial roubada ainda descobre em `/oauth/token`; o que impede adivinhação são os 256 bits.

## Troca do `code` (`grant_type=authorization_code`, acrescentado em 2026-12-26, Sessão 38)

`apps/oauth/exchange.py` guarda a regra e o `AuthorizationCodeGrant` do Authlib faz o formato. Quem cria o `code` é o `authorize` (Sessão 43, [ADR 0011](0011-contrato-de-emissao-e-renovacao-do-token-do-backup.md)), que valida o pedido sem o Authlib.

| Situação | Resposta |
|---|---|
| troca feita | 200 `access_token`, `token_type: Bearer`, `expires_in: 3540`, `refresh_token`, `account_id` |
| `redirect_uri`, `device_id` ou `code_verifier` ausente ou mal formado | 400 `invalid_request`, exista o `code` ou não |
| `code` desconhecido, mal formado, vencido ou usado; `redirect_uri` ou verifier que não batem | 400 `invalid_grant` |
| conta sem assinatura | 400 `no_entitlement` |
| conta encerrada | 400 `account_closed` |
| 5 credenciais ativas de outros aparelhos | 400 `device_limit` |

- **O `code`** tem 43 caracteres base64url, é guardado só por SHA-256 e vale 60 s a partir de `created_at`. Quem o gerar tem de usar esse formato (o padrão do Authlib tem 48).
- **Errar o verifier ou a `redirect_uri` não consome o `code`** nem revoga nada.
- **`no_entitlement`, `account_closed` e `device_limit` consomem o `code`:** a pessoa refaz o login. Só aparecem com o verifier certo.
- **Reuso** (mesmo `code` com as duas provas certas, mesmo depois dos 60 s) revoga a credencial do primeiro uso. Desde a Sessão 49 isso vale enquanto a linha do `code` existe: o expurgo apaga as de mais de 24 h (ADR 0011, atualização da Sessão 49).
- **Na retenção de 30 dias** a troca emite, com `backup:ro` e cota 0.
- **`scope` no pedido de troca é ignorado.**
- **PKCE só `S256`**, qualquer que seja o método gravado: não há coluna de método.
- A troca trava a linha da conta, então duas trocas da mesma conta não passam juntas do limite. A credencial nova revoga toda linha não revogada daquela conta com o mesmo `device_id`.
- Uma falha ao assinar o token de acesso depois do `commit` responde 500, com o `code` gasto e a credencial criada.

## Alternativas descartadas
- `django-oauth-toolkit`: guarda o `code` em texto puro.
- `oauthlib` direto: sem integração com o Django.
- Endpoint próprio sem biblioteca: protocolo de autenticação escrito do zero.
- Chave em variável de ambiente (ADR 0002): vaza em dumps de ambiente e de processo com mais facilidade.

## Consequências
- O Authlib faz pouco além do formato; o ganho esperado vinha com o `authorize`, que na Sessão 43 ficou fora dele (validação à mão em `apps/oauth/authorize.py`). **Para essa fatia:** o PKCE dele aceita `plain`, método ausente e falta de `code_challenge` no `authorize`, e o ADR 0011 (item 3) manda recusar os três. A troca já exige `S256`; o resgate atômico é nosso (o fluxo padrão dele não é).
- Entram `authlib`, `joserfc` e, na fatia anterior, `psycopg` (LGPL-3.0).
- A conferência é só do modo do próprio arquivo: quem grava na pasta troca a chave. Dono e pasta são assunto do deploy (P-13).
- Trocar o handler de log por um formatador que serialize os extras, ou pôr um rastreador de erros, exige rever o que vaza: o Django anexa o `request` ao registro de todo 4xx e 5xx.

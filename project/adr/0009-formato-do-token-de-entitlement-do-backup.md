# 0009: Token de entitlement do backup: JWT/EdDSA, `aud` e chave por ambiente, `account_id` canônico

**Data:** 2026-12-17. **Status:** decisão do dono (fechada em 2026-12-16 nas Sessões 195 a 198 do arca; registrada aqui no P-08). **Nenhum código escrito.** O backend do arven ainda não existe: P-04 e P-05 seguem esperando o gatilho do ADR 0004. Este ADR fixa o formato que o `arca-gateway` (ADR 0019 do arca) verifica offline e que o arven emitirá.

## Errata (2026-12-22, decisão do dono): o token vale 3540 s, não 3600 s
O "nenhum código escrito" do status acima deixou de valer: o emissor existe desde a Sessão 34 (`portal/`, [ADR 0013](0013-o-backend-mora-em-portal-e-assina-com-pyjwt.md)).

O item 4 diz `exp` = `iat + 3600 s`. **Passa a ser `exp` = `iat + 3540 s`.** O gateway recusa `exp > agora + 3600 s` sem tolerância: com vida de 3600 s, um relógio do gateway 1 s atrás do relógio do emissor recusaria todo token recém-emitido, e a tolerância de 60 s de `nbf`/`iat` nunca seria alcançada. Com 3540 s o gateway pode estar até 60 s atrás. O gateway não muda (continua aceitando até 3600 s). O `expires_in` da renovação (ADR 0011) é o mesmo 3540, e o corte por cancelamento do item 6 fica 1 min mais curto. A rotação (item 7) continua com a sobreposição de 1 h + 60 s, que sobra.

## Contexto
O anchor vai vender backup cifrado como 1º serviço pago (ADR 0010 do anchor) e o gateway é o crate `arca-gateway` do arca (ADR 0019 do arca). O gateway só verifica o token com chave pública; o arven é o único dono de conta, plano e entitlement (ADR 0008). O P-08 pedia o formato, a emissão e a rotação do token; as decisões do dono de 2026-12-16 no arca (I3 e S1 a S6, e a releitura do `security-auditor`) fecharam os requisitos, e este ADR os adota como formato do arven. É a decisão que o ADR 0019 do arca já aponta como "formato final é ADR do arven".

## Decisão
1. **Formato: JWT/EdDSA, só.** Padrão estabelecido, não inventar protocolo. PASETO v4.public foi descartado: `typ`, `kid` e claims são vocabulário JOSE. Algoritmo **fixo no código** (`EdDSA`), nunca lido do cabeçalho; sem `none`, sem HMAC; sem `jwk`/`jku`/`x5u`.
2. **Cabeçalho JOSE:** `typ` = `arca-entitlement+jwt` (parâmetro de cabeçalho, **não** claim; ausente ou errado = `401` no gateway); `kid` obrigatório (ausente = `401`, sem chave padrão). As chaves públicas ficam num mapa `kid → chave` por ambiente; `kid` desconhecido = `401` sem tentar outras chaves. Teto de tamanho do token antes de decodificar.
3. **Chaves por ambiente:** cada ambiente (produção/staging) tem `aud` próprio e chave de assinatura própria, **dedicada** só a `arca-entitlement` (não compartilhada com entitlements de produto local nem entre ambientes). Durante a rotação pode haver mais de um `kid` verificável no mesmo ambiente.
4. **Claims obrigatórias:**
   - `iss` = emissor do arven;
   - `aud` = identificador fixo do gateway daquele ambiente;
   - `sub` = `account_id` interno do arven, em forma canônica **UUID v7 em minúsculas com hífens** (36 caracteres, ex.: `0190f3a2-...`; nunca e-mail nem id de provedor). O `account_id` é **imutável e nunca reutilizado**, nem depois do cancelamento e da exclusão (ADR 0019 do arca, item 3 e P-50 S3); o `sha256` do prefixo de conta é calculado sobre os bytes UTF-8 exatos dessa forma, sem normalização no gateway — duas representações do mesmo id dariam dois prefixos e dados partidos;
   - `exp` = `iat + 3600 s` (vida de 1 h), `nbf` = `iat`, `iat`; o gateway recusa `exp > agora + 3600 s` mesmo com assinatura válida (sem tolerância no `exp`) e aplica tolerância de **60 s** só para `nbf`/`iat` (relógio adiantado); o host do gateway exige NTP;
   - `scope` = `backup:rw` ou `backup:ro`;
   - `cota` = inteiro não negativo em bytes (limite da conta; o gateway não tem outra configuração de cota; rebaixar a cota só vale na próxima renovação, e uso acima do novo limite recusa `PUT` com `507` até o uso caber).
5. **Emissão e renovação:** o arven emite o token para o app autenticado; o token é opaco para o app. O app renova enquanto houver assinatura ativa, e o cliente do gateway (`HubStore`) ganha provedor de token que, no `401`, força renovação e repete a requisição uma vez com os mesmos bytes/id (ADR 0019 do arca, §4.2). O gateway verifica offline por requisição, sem chamar o arven. Token e `Authorization` nunca vão para log nem para texto de erro.
6. **Cancelamento (decisão do dono, 2026-12-13; retenção de 30 dias em 2026-12-15):** conta cancelada recebe token `backup:ro` com `cota` 0 durante o período de retenção de 30 dias, para restaurar e exportar; depois o operador apaga o prefixo da conta (ferramenta de exclusão do arca, ADR 0019 item 7). A gravação corta em até ~2 h 08 (1 h de vida do token + um `PUT` já aceito de até ~68 min); a leitura continua pela retenção.
7. **Rotação:** chave de assinatura nova por ambiente com sobreposição de pelo menos 1 h + 60 s (as duas públicas no mapa `kid` durante a janela); chave comprometida sai do mapa imediatamente. A chave privada fica só no emissor (arven), nunca no gateway, no app ou no repositório.

## O que isto permite afirmar e o que NÃO permite
- **Permite:** o gateway verificar `arca-entitlement+jwt` offline com as chaves públicas do ambiente; um token de staging não vale em produção (`aud` e chave distintos); um token de produto local não vale no gateway (`typ`, `aud` e chave dedicada); o prefixo `acct-<sha256>/` é estável porque `sub` tem uma forma canônica única e nunca é reutilizado.
- **Não permite:** escolher a biblioteca de JWT, onde a chave privada mora, o endpoint de emissão/renovação, a stack do backend (P-05) nem o gateway de pagamento (P-04); afirmar que cancelar corta na hora; afirmar que o operador do gateway não vê metadados (ADR 0019 do arca, "Não permite").

## Alternativas descartadas
- **PASETO v4.public:** `typ`, `kid` e claims são JOSE; ficou fora quando o dono fixou JWT/EdDSA.
- **Chave única para todos os ambientes ou compartilhada com entitlements de produto local:** um token de staging valeria em produção e a chave dedicada é requisito (P-50 I3).
- **`account_id` livre com normalização no gateway:** duas formas do mesmo id gerariam dois prefixos; a forma canônica UUID v7 minúsculo com hífens é única.
- **Tolerância de relógio também no `exp`:** mudaria o pior caso de cancelamento para ~2 h 09; `exp` é estrito e a tolerância de 60 s vale só para `nbf`/`iat`.
- **Formatos de claim diferentes de `scope`/`cota`:** `cota` já é o nome usado no ADR 0019 do arca; `scope` segue o vocabulário JWT usual.

## Consequências
- Desbloqueia o módulo de verificação de token do `arca-gateway` e a emissão no arven quando o backend nascer (P-04/P-05); **não** dispara o gatilho do ADR 0004.
- Uma chave privada e um `aud` por ambiente para configurar e operar; o mapa `kid → pública` precisa existir no gateway desde o primeiro ambiente.
- `account_id` passa a ser gerado como UUID v7 em minúsculas com hífens desde a criação da conta (não há contas ainda: o backend não existe) e nunca é reemitido nem reaproveitado.
- O P-08 continua aberto só para a implementação; o formato em si está decidido aqui.
- **Não verificado:** nada executado nem testado; o ADR 0019 do arca foi relido pelo `security-auditor` antes destas decisões, mas o código de verificação/emissão ainda não existe; a escolha da biblioteca de JWT e a geração de UUID v7 ficam para quando o backend for implementado.

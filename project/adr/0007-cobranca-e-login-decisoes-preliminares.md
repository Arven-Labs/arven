# 0007: Cobrança e login: decisões preliminares, sem gatilho disparado

**Data:** 2026-12-08. **Status:** preliminar. Vale até o gatilho do ADR 0004 disparar; nesse momento é revisto, não herdado. **Atualização de 2026-12-17:** o gatilho disparou ([ADR 0010](0010-o-anchor-backup-cifrado-e-o-primeiro-produto-pago.md)); este ADR fica para revisão e suas decisões não são herdadas.

## Contexto
O ADR 0004 decidiu que nenhum produto cobra ainda e que gateway, motor de cobrança, IdP e stack só se decidem quando o dono escolher um produto que cobre. O relatório `docs/pesquisa/arven/2026-12-07-cobranca-identidade-e-stack.md` (repo do workspace) fechou com 4 perguntas ao dono e todos os vereditos "não sei". O dono as respondeu em 2026-12-08, **sem o gatilho ter disparado**: são decisões antecipadas, não o passo 3 do `SPEC.md`. O ADR 0004 continua valendo.

## Decisão
1. **Pix Automático não é requisito da v1.** Cartão recorrente basta. Pix entra só como pagamento avulso, se entrar.
2. **O gateway é contratado por pessoa física** (o dono não tem CNPJ nem MEI hoje).
3. **IdP: nenhum escolhido.** Antes de decidir, prototipar o fluxo de vínculo do ADR 0003 com 1 ou 2 candidatos self-hosted (nenhum foi testado com vínculo de contas nem com o TruthID como provedor). SaaS hospedado e login fino construído não foram pesquisados e ficam fora por ora.
4. **Cobrança: gateway mais tabela própria** de assinaturas e entitlements, **sem motor de cobrança** (Lago, OpenMeter, Kill Bill). O gateway continua sendo a fonte da verdade do dinheiro (`SPEC.md`).

## O que isto permite afirmar e o que NÃO permite
- **Permite:** o gateway precisa aceitar pessoa física e cartão recorrente com webhook verificável e idempotente; o backend não depende de um motor de cobrança.
- **Não permite:** escolher entre Stripe BR e Asaas (a aceitação de PF dos dois vem só de snippet e as tarifas não têm data); dizer que o motor "não serve" (nada foi testado em instância real); definir IdP, linguagem ou formato do entitlement.

## Alternativas descartadas
- **Adotar um motor:** nenhum dos três pesquisados tem integração pronta com Asaas ou Pagar.me, nenhum documenta entitlement assinado e verificável offline (a parte própria do arven), e todos acrescentam serviços a operar. O Lago ainda traz AGPL e a dúvida de entitlements pagos. Descartado com confiança média-baixa: pode ser revisto se surgir necessidade de pro-rata ou dunning que não compense escrever.
- **Pagar.me:** exige CNPJ ou MEI (decisão 2). **Efí:** o Pix Automático exige PJ, irrelevante com a decisão 1.
- **Login fino construído agora:** área de risco (autenticação, vínculo, anti-lockout) sem custo pesquisado.

## Consequências
- Quem escreve a tabela de assinaturas assume renovação, falha de cobrança e idempotência de webhook; isso exige testes de propriedade e o `security-auditor` quando chegar (AGENTS §4).
- **Premissas a confirmar antes do gatilho:** que Asaas ou Stripe aceitam PF de fato (cadastro real, do dono); tarifas vigentes; que cartão basta para o produto que for cobrar. **Atualização de 2026-12-08:** o relatório `docs/pesquisa/arven/2026-12-08-gateway-asaas-vs-stripe-br.md` (workspace, #327) leu as páginas oficiais: o Asaas afirma admitir PF para cartão (conta aprovada); a Stripe BR não confirma e proíbe uso pessoal; as tarifas seguem sem custo total comparável. As três premissas continuam abertas; a decisão acima não muda.
- P-04 e P-05 continuam abertos, com o gatilho do ADR 0004. O protótipo de vínculo vira tarefa própria (P-05).
- A decisão 2 muda se o dono abrir MEI ou PJ; a 1, se o produto exigir Pix recorrente.

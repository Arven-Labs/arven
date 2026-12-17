# 0010: O anchor/backup cifrado é o primeiro produto pago; gatilho do ADR 0004 disparado

**Data:** 2026-12-17. **Status:** decisão do dono (tomada em 2026-12-13 no workspace, registrada neste repo em 2026-12-17); **substitui o [ADR 0004](0004-nenhum-produto-cobra-ainda.md)**. Nenhum código escrito.

## Contexto
O [ADR 0004](0004-nenhum-produto-cobra-ainda.md) manteve nenhum produto cobrando e mandou substituí-lo quando o dono escolhesse o primeiro produto pago; nesse momento se decidiriam, nesta ordem: (1) qual produto e o formato mínimo do entitlement dele; (2) IdP pronto ou construído; (3) gateway e motor de cobrança; (4) stack do backend.

Em 2026-12-13 o dono definiu no workspace (`docs/produto-da-vez.md`): produto **anchor**, marco "1º usuário pagante" até 2027-12-31, 1º serviço pago = **backup cifrado no cliente** (banco e anexos), com o servidor sem decifrar os dados, cobrança por **assinatura**, canal **site próprio e release do GitHub**, público investidor brasileiro com carteira e DARF. O anchor registrou em [ADR 0010](https://github.com/Arven-Labs/anchor/blob/main/project/adr/0010-servico-pago-backup-cifrado.md) e [ADR 0013](https://github.com/Arven-Labs/anchor/blob/main/project/adr/0013-cliente-remoto-do-backup.md); o arca, no [ADR 0019](https://github.com/Arven-Labs/arca/blob/main/project/adr/0019-gateway-hospedado-do-contrato-arca-v1.md) e no P-50; este repo, no ADR 0008 (dono de conta/cobrança/entitlement), no ADR 0009 (formato do token) e nos itens P-08/P-09. Faltava registrar **aqui** o gatilho e substituir o ADR 0004 — o próprio ADR 0010 do anchor dizia que "um ADR do anchor não dispara sozinho o gatilho de outro repo".

## Decisão
1. **Gatilho disparado; produto escolhido.** O primeiro (e por ora único) produto pago é o **anchor**, e o 1º serviço pago é o **backup cifrado no cliente** (banco SQLite e anexos; o servidor vê bytes opacos e nunca a chave ou a frase; ver ADR 0010/0013 do anchor e ADR 0019 do arca). Cobrança por assinatura; canal site próprio e release do GitHub. Este ADR substitui o ADR 0004.
2. **Formato mínimo do entitlement.** Fica o do [ADR 0009](0009-formato-do-token-de-entitlement-do-backup.md): JWT/EdDSA (`typ` = `arca-entitlement+jwt`), `kid` obrigatório, `aud` e chave de assinatura por ambiente, `sub` = `account_id` em UUID v7 minúsculo com hífens, `exp` de 1 h, `scope` `backup:rw` (assinatura ativa) ou `backup:ro` (30 dias após cancelar; depois o operador apaga o prefixo) e `cota` em bytes. Não há segundo produto nem plano definido; preço e valor de `cota` são decisão do dono ainda em aberto.
3. **O que o gatilho libera e o que continua aberto.** P-04 (gateway/motor de cobrança) e P-05 (IdP e stack) deixam de esperar o gatilho; as decisões preliminares do [ADR 0007](0007-cobranca-e-login-decisoes-preliminares.md) ficam para revisão e **não são herdadas** (o status do próprio 0007 já dizia "revisto, não herdado"). A implementação do P-08 (emissor no arven) e o contrato do P-09 (endpoint, credencial de renovação, login e `account_id`) podem andar quando P-04/P-05 forem decididos; o anchor implementa a fatia (ii) do ADR 0013 depois do contrato do P-09. A ordem do ADR 0004 se cumpre assim: (1) produto e entitlement mínimo = este ADR + ADR 0009; (2) IdP e (4) stack = P-05; (3) gateway/motor = P-04.

## O que isto permite afirmar e o que NÃO permite
- **Permite:** o gatilho do ADR 0004 está disparado e o anchor/backup cifrado é o primeiro produto pago; P-04, P-05, P-08 e P-09 não esperam mais o gatilho; o entitlement mínimo do primeiro produto é o do ADR 0009.
- **Não permite:** escolher Asaas × Stripe (P-04), IdP ou stack (P-05), preço ou `cota`, nem decidir endpoint/credencial/login (P-09); afirmar que o portal de conta já existe (o backend continua sem código); dizer que o Warden ou o TruthID cobram (continuam sem cobrança até decisão própria; conta e cobrança deles, quando houver, entram por este repo, ADR 0008).

## Alternativas descartadas
- **Manter o ADR 0004 (nenhum produto cobra)** apesar do produto da vez: contradiz a decisão do dono de 2026-12-13 e o próprio ADR 0004 manda substituí-lo quando o gatilho dispara.
- **Escolher outro produto (TruthID/Warden):** não foi decidido; a decisão registrada é o anchor com o backup cifrado.
- **Reabrir o formato do entitlement aqui:** já decidido no ADR 0009; este ADR só confirma que ele é o entitlement mínimo do primeiro produto.

## Consequências
- O gatilho fica registrado como disparado em 2026-12-17 neste repo; `PENDING.md` (P-04, P-05, P-08, P-09 e a linha de resolvidas do P-02), `SPEC.md` e `OVERVIEW.md` deixam de dizer "espera o gatilho"; o ADR 0004 fica marcado como substituído e o ADR 0007 como pendente de revisão.
- O backend (conta, cobrança, entitlements) pode começar a ser escolhido/implementado na ordem de P-05/P-04/P-09, sob o §4 do AGENTS (autenticação, chaves, dinheiro, infra), com o `security-auditor` antes dos PRs saírem de rascunho.
- Nada muda no site estático nem cria backend neste PR.

## Não verificado
- Nada executado; só documentos. Preço/`cota`, gateway (P-04), stack/IdP (P-05) e contrato do P-09 continuam abertos; que o pagante-alvo pague por backup cifrado continua hipótese (nenhuma conversa registrada; `docs/produto-da-vez.md`).

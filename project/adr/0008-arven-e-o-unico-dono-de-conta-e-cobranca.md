# 0008: O arven é o único dono de conta, planos, cobrança e entitlements

**Data:** 2026-12-09

## Contexto
Uma revisão entre os projetos do workspace achou três lugares que diziam ser, ou ir ser, o dono do mesmo papel ("site mãe": conta, planos, pagamento, entitlements):
- **este repo** (`SPEC.md`, ADR 0003, 0004, 0006 e 0007): site mãe da organização, com a vitrine estática no ar e o backend esperando o gatilho do ADR 0004;
- **`warden/project/HOSPEDAGEM.md`, decisão 2**: dizia que, desde a Sessão 272 (2026-10), o site mãe passaria a morar numa pasta `site/` do repo do Warden. A frase é anterior a este repo (criado em 2026-12);
- **`truthid/site/`** (Rails + Next): esqueleto com `Customer` e `Identity` e login por Google, com billing só desenhado no `ROADMAP.md` do TruthID (Tier facilitado).

Sem decisão, a cobrança do Warden hospedado e a do TruthID poderiam nascer cada uma no seu repo, com contas, planos e webhooks duplicados, contra a regra do `SPEC.md` ("se dois projetos precisarem escrever no mesmo banco, o limite entre eles está errado").

## Decisão
Este repo (`arven`) é o **único** dono de conta, catálogo de planos, assinaturas, checkout e faturas (via gateway) e entitlements da organização, como já diz o `SPEC.md`. Decidido pelo dono em 2026-12-09.

- `warden/site` é só landing e documentação do Warden: **sem conta e sem pagamento**. O contrato do Warden hospedado (`HOSPEDAGEM.md`, seção B) continua válido; só o lado do site mãe mora aqui.
- `truthid/site` fica como **esqueleto congelado**: sem billing nem plano novo lá. Quando o gatilho do ADR 0004 disparar, conta e cobrança do TruthID entram por este repo. O `Customer` e o `Identity` de lá são **insumo** para o P-05, não base escolhida.
- Cada produto continua dono dos próprios dados e da própria lógica; este repo guarda só conta, plano e entitlement (`SPEC.md`, "Responsabilidades do site mãe"). O dinheiro de uso (por exemplo o ledger de créditos do `warden-gateway`) fica no produto que o mede.

## Alternativas descartadas
- **`warden/site` como site mãe** (a direção da Sessão 272): deixaria dois donos do mesmo papel e contradiz a licença AGPL, a conta única com várias identidades (ADR 0003) e o "backend por projeto" do `SPEC.md`.
- **Reaproveitar o Rails do `truthid/site` como backend deste repo:** antecipa o P-05 (stack não decidida, e o ADR 0007 manda prototipar o vínculo de contas antes de escolher IdP) e acopla a conta da organização a um produto.

## Consequências
- Os outros repos não constroem conta nem cobrança até o gatilho do ADR 0004; isso evita retrabalho, e o custo é que o Warden hospedado e o tier pago do TruthID só têm uso real depois do P-04 e do P-05.
- **Não decide** stack, IdP nem gateway: P-04 e P-05 seguem abertos.
- Este ADR não muda o ADR 0004; o gatilho continua sendo o dono dizer qual produto cobra primeiro. O Warden hospedado é o candidato mais adiantado (contrato B e gateway já escritos), mas isso não está decidido aqui.

# 0004: Nenhum produto cobra ainda; o site mãe começa só como vitrine

**Data:** 2026-12-02. **Substituído pelo [ADR 0010](0010-o-anchor-backup-cifrado-e-o-primeiro-produto-pago.md) em 2026-12-17** (gatilho disparado: o anchor/backup cifrado é o primeiro produto pago).

## Contexto
O `SPEC.md` pedia saber qual produto cobra primeiro (P-02), porque isso define o formato mínimo dos entitlements e o perfil de quem cria conta.

## Decisão
Nenhum produto da organização cobra por enquanto. O site mãe sai **estático** (passo 2 da "Ordem sugerida" do `SPEC.md`): landing da organização e sites dos produtos, sem conta, sem cobrança e sem backend.

**Gatilho para o passo 3 (portal de conta e cobrança):** o dono decidir que um produto específico vai cobrar. Nesse momento se decidem, nesta ordem:
1. qual produto, e o formato mínimo do entitlement dele;
2. IdP pronto ou construído (ADR 0003, pesquisa pendente);
3. gateway e motor de cobrança (P-04);
4. stack do backend (P-05).

## Alternativas descartadas
- **Escolher agora um produto (Anchor, TruthID ou outro):** definiria os entitlements sem um pagante real; o formato seria um palpite.
- **Construir o portal antes:** contraria a ordem do `SPEC.md` e cria uma superfície de ataque (identidade e cobrança) sem uso.

## Consequências
- P-04 e P-05 ficam sem prazo, com o gatilho acima.
- Sem backend, sem banco e sem segredos no repo por enquanto; a superfície de ataque é só o site estático.
- Quando o gatilho disparar, este ADR é substituído por outro que registre o produto escolhido.

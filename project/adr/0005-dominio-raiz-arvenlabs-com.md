# 0005: Domínio raiz: arvenlabs.com (favorito, não confirmado)

**Data:** 2026-12-02

## Contexto
O `SPEC.md` prevê um domínio raiz com subdomínios por produto (`conta.`, `anchor.`, `truthid.`...), e o domínio entra no issuer do OIDC e nos links dos produtos, então trocá-lo depois é caro (P-03). O site mãe existe para conta e cobrança, ou seja, é a face comercial da organização, mesmo com o código aberto (ADR 0002).

## Decisão
Domínio raiz favorito: **`arvenlabs.com`**, por casar com o nome da organização no GitHub (`Arven-Labs`), ser o padrão para quem cobra e não prender a marca ao Brasil. **`arvenlabs.org`** é registro defensivo opcional, redirecionando para o principal.

**Status: não confirmado.** Esta decisão só vale depois de o dono conferir:
1. disponibilidade e preço de `arvenlabs.com` (e do `.org`, se quiser o defensivo) num registrador;
2. conflito de marca para "Arven" / "Arven Labs" (INPI, USPTO/TSDR e TMview, direto nos buscadores oficiais);
3. que o usuário `arvenlabs` do GitHub, sem relação com a organização, não é um conflito de identidade da marca.

## Alternativas descartadas
- **`arvenlabs.org`** (a 1ª escolha do dono): sem restrição de uso, mas a convenção o associa a ONG e comunidade, e o site mãe cobra planos. Fica como registro defensivo e como reserva se o `.com` estiver ocupado ou caro.
- **`arvenlabs.com.br`:** exige CPF ou CNPJ no Registro.br e sinaliza mercado só brasileiro; o dono não gosta. Não é o `.com`.
- **`arven.dev` e `arven.org`:** mais curtos, mas não consultados; reserva.

## Consequências
- Enquanto o domínio não for registrado, o site estático roda em GitHub Pages, sem domínio próprio.
- Se a consulta falhar, este ADR é atualizado com o próximo candidato; nenhuma URL de produto deve ser publicada com o domínio antes disso.
- A percepção do `.org` como "sem fins lucrativos" foi pesada e é o motivo de ele não ser o principal.

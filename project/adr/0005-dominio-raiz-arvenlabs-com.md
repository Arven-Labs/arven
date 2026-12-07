# 0005: Domínio raiz: arvenhub.com (comprado em 2026-12-07; antes, arvenlabs.com como favorito)

**Data:** 2026-12-02. **Atualizado:** 2026-12-07.

## Atualização de 2026-12-07 (vale sobre o resto do texto)
- **O favorito `arvenlabs.com` não estava livre.** O RDAP da Verisign (registro do `.com`) mostrava o domínio registrado desde 2025-11-25, com nameservers do Afternic (revenda). `arven.com` também estava registrado (2023, Sedo). Os dois foram descartados: o dono quer comprar na Hostinger, que só vende nome livre, e quer um endereço mais curto para a URL e o e-mail.
- **Decisão do dono: `arvenhub.com`.** Comprado pelo dono na Hostinger em 2026-12-07; o RDAP mostra registro em 2026-12-07 e vencimento em 2027-12-07. Só o domínio: sem plano de hospedagem, porque os sites são estáticos no GitHub Pages (`SPEC.md`). O e-mail (`support@arvenhub.com`) fica para depois, sem decisão.
- **Alternativas livres no RDAP de 2026-12-07 e não escolhidas:** `goarven.com` (a mais curta), `hiarven.com`, `arvenup.com`, `arvenid.com`, `arvenat.com`, `arvenfy.com`, `arvenify.com`. O motivo de "hub": o dono gostou.
- **Risco aceito e dito:** "hub" é genérico e `support@arvenhub.com` lê como "Arven Hub". A marca é "Arven"; o nome da organização no GitHub continua `Arven-Labs` (não aparece para o usuário e pode ser renomeado, com redirecionamento).
- **Renovação:** R$95 por ano, informado pelo dono em 2026-12-07 (sem print do painel).
- **Marca "Arven" mantida pelo dono (2026-12-07), com risco conhecido:** uma busca na web achou a Arven Network (blockchain, nome idêntico) e a ARVIN (Arvin Labs LLC, pedido pendente nos EUA, classe 42); detalhes no P-03. A consulta oficial segue aberta e deve vir antes de gastar com logo ou produto da marca.
- **E-mail (a configurar):** `support@arvenhub.com` por encaminhamento para o Gmail do dono, sem caixa paga; o Workspace só entra se houver mais gente ou necessidade de Drive no domínio. Nada configurado ainda.
- **Continua não verificado:** conflito de marca para "Arven" e "ArvenHub" (INPI, USPTO/TSDR, TMview), consulta do dono. O nome `arvenhub` está livre no GitHub (2026-12-07). O RDAP prova só que o nome estava sem registro, não que não há marca.
- O restante deste ADR é o texto de 2026-12-02 sobre `arvenlabs.com`, mantido como histórico.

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

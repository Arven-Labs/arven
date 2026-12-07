# arven: Pendências

Vindas do "Pontos em aberto" do `SPEC.md`. Marque como resolvida citando o ADR.

## Em aberto

| ID | Pendência | Observação |
|---|---|---|
| P-03 | Domínio raiz `arvenhub.com`: conferir marca e renovação | Domínio **comprado** pelo dono em 2026-12-07 (ADR 0005, atualizado); `arvenlabs.com` estava registrado por terceiro. **Busca web de 2026-12-07 (não é consulta oficial):** o nome "Arven" já é usado pela **Arven Network** (blockchain L1 EVM, token ARVN, `arvennetwork.gitbook.io`), idêntico e perto de cripto e identidade; **ARVIN** (Arvin Labs LLC, pedido pendente nos EUA, classe 42, SaaS de imposto, depositado em 2023-11-25), grafia a uma letra de distância. "ArvenHub" não apareceu. Não se sabe se a Arven Network tem marca registrada. **Depende do dono:** consulta oficial por "ARVEN" e "ARVIN" (classes 9, 35, 36 e 42) no INPI, USPTO/TSDR e TMview; renovação de R$95 por ano (informado pelo dono, sem print). **O dono decidiu manter "Arven" em 2026-12-07, sabendo desses achados;** a consulta oficial segue aberta e vem antes de gastar com logo ou produto. **GitHub (`gh api users/<nome>`, 2026-12-07):** `arvenhub` livre (404); `arven` ocupado (usuário de 2015, 0 repos públicos) e `arvenlabs` ocupado (conta de 2025-12-01, 1 repo); donos desconhecidos. As bases oficiais de marca não são consultáveis por comando (páginas de aplicação). O e-mail (`support@`) não está decidido |
| P-04 | Gateway e motor de cobrança | Candidatos: Asaas, Stripe, Pagar.me; Lago self-hosted. **Gatilho:** o primeiro produto decidir cobrar (ADR 0004) |
| P-05 | Stack do backend | **Gatilho:** o mesmo do P-04. Etapa 0: pesquisar IdP pronto (Keycloak, Authentik, Ory), que a pesquisa de 13/nov não cobriu (ADR 0003) |

Resolvidas: licença (ADR 0002); P-01, login com conta única e várias identidades (ADR 0003); P-02, nenhum produto cobra ainda (ADR 0004; o gatilho dispara o P-04 e o P-05).

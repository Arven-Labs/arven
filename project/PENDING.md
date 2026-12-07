# arven: Pendências

Vindas do "Pontos em aberto" do `SPEC.md`. Marque como resolvida citando o ADR.

## Em aberto

| ID | Pendência | Observação |
|---|---|---|
| P-03 | Domínio raiz `arvenhub.com`: conferir marca e renovação | Domínio **comprado** pelo dono em 2026-12-07 (ADR 0005, atualizado); `arvenlabs.com` estava registrado por terceiro. **Depende do dono:** conflito de marca para "Arven" e "ArvenHub" no INPI, USPTO/TSDR e TMview; preço de renovação na Hostinger; o usuário `arvenhub` do GitHub não ser conflito. O e-mail (`support@`) não está decidido |
| P-04 | Gateway e motor de cobrança | Candidatos: Asaas, Stripe, Pagar.me; Lago self-hosted. **Gatilho:** o primeiro produto decidir cobrar (ADR 0004) |
| P-05 | Stack do backend | **Gatilho:** o mesmo do P-04. Etapa 0: pesquisar IdP pronto (Keycloak, Authentik, Ory), que a pesquisa de 13/nov não cobriu (ADR 0003) |

Resolvidas: licença (ADR 0002); P-01, login com conta única e várias identidades (ADR 0003); P-02, nenhum produto cobra ainda (ADR 0004; o gatilho dispara o P-04 e o P-05).

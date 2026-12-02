# arven: Pendências

Vindas do "Pontos em aberto" do `SPEC.md`. Marque como resolvida citando o ADR.

## Em aberto

| ID | Pendência | Observação |
|---|---|---|
| P-03 | Domínio raiz: confirmar `arvenlabs.com` | Favorito no ADR 0005 (`.org` só defensivo). **Depende do dono:** disponibilidade e preço no registrador; conflito de marca no INPI, USPTO/TSDR e TMview; o usuário `arvenlabs` do GitHub não ser conflito |
| P-04 | Gateway e motor de cobrança | Candidatos: Asaas, Stripe, Pagar.me; Lago self-hosted. **Gatilho:** o primeiro produto decidir cobrar (ADR 0004) |
| P-05 | Stack do backend | **Gatilho:** o mesmo do P-04. Etapa 0: pesquisar IdP pronto (Keycloak, Authentik, Ory), que a pesquisa de 13/nov não cobriu (ADR 0003) |

Resolvidas: licença (ADR 0002); P-01, login com conta única e várias identidades (ADR 0003); P-02, nenhum produto cobra ainda (ADR 0004; o gatilho dispara o P-04 e o P-05).

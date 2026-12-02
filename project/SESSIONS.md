# arven: Log de sessões

Mais recente no topo.

### 2026-12-02 — Sessão 2 (pendências de produto: P-01, P-02, P-03)

- **Pedido**: resolver primeiro as pendências de produto, antes de gateway e stack.
- **Decisões do dono**: P-01, conta única com várias identidades, v1 com e-mail e senha e Google, depois GitHub, TruthID e Apple (ADR 0003); P-02, nenhum produto cobra ainda, só vitrine (ADR 0004); P-03, favorito `arvenlabs.com`; o dono preferia `.org`, mas a convenção o associa a ONG e o site cobra planos, e ele não gosta do `.com.br` (ADR 0005, com o `.org` como registro defensivo opcional).
- **Feito**: ADRs 0003, 0004 e 0005; `PENDING.md` e `SPEC.md` atualizados. Só documentação, sem código.
- **CI**: a conferir no PR (`guard`).
- **Não verificado**: disponibilidade de `arvenlabs.com`, conflito de marca e o usuário `arvenlabs` do GitHub (consulta do dono); IdP pronto para e-mail e senha (pesquisa não feita); a regra de vínculo de identidades é desenho, sem revisão do `security-auditor`.
- **Fica**: P-03 (consulta do dono); P-04 e P-05 esperam o gatilho do ADR 0004; ligar ruleset, secret scanning, push protection e Dependabot, ainda sem confirmação.

### 2026-11-12 — Sessão 1 (criação do projeto)

- **Pedido**: criar o projeto a partir do documento "Plataforma da organização" (site mãe), com o nome arven.
- **Decisão do dono**: repo público, AGPL-3.0, só governança e docs; spec movida da raiz do workspace para `project/SPEC.md`, com as menções a um produto privado trocadas por termos genéricos.
- **Feito**: repo `Arven-Labs/arven`, commit inicial na `main`, PR #1 com template, `guard` e `project/`.
- **CI**: a conferir no PR #1 (`guard`).
- **Não verificado**: ruleset e segurança ainda não ligados (dependem do `guard` verde na `main`).
- **Fica**: ligar ruleset, secret scanning, push protection e alertas do Dependabot depois do merge.

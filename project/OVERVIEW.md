# arven: Visão geral

## O que é
Site mãe da Arven Labs e seu backend: conta, planos, cobrança e entitlements. Os produtos mantêm backends independentes e falam com este só por API; os sites dos produtos são estáticos (vitrine, instalação, docs). Entitlements são tokens assinados, verificáveis offline. Detalhes no `SPEC.md`.

## Stack
- **Site estático (`site/`):** Next.js com export estático (`next 16.4.6`, `react 19.3.1`, Node 24, JavaScript, `node --test`), igual ao `polis/web` mas sem servidor; publicado no GitHub Pages por Actions (`.github/workflows/site.yml`).
- **Backend (conta, cobrança, entitlements):** direção decidida na revisão do ADR 0007 (Sessão 26, 2026-12-18): Python/Django com PostgreSQL próprio; IdP Keycloak 26.8.2 condicionado a um 2º protótipo (SMTP, Google real, recuperação/anti-lockout, registro, PKCE); cobrança do 1º pagante via Asaas com checkout/link hospedado e liberação manual do entitlement, condicionada ao cadastro PF aprovado e à leitura do checkout/PCI. De código, existem o emissor do token do backup, a base da renovação, o `POST /oauth/token` que troca o `code` pela credencial e a renova, e o `POST /oauth/revoke` (`portal/`, Python 3.14 com `uv`, ADR 0013 e 0014: Django, PostgreSQL, Authlib, chave em arquivo); o `POST /oauth/token` tem limite de taxa (Sessão 39), o login por emissor OIDC (Sessão 40) e o `/oauth/authorize` com consentimento (Sessão 43); sem e-mail de aviso, realm nem deploy. P-04 e P-05 seguem abertos nas validações; o P-09 foi resolvido pelo ADR 0011.

## Login de pessoas nos produtos web
O login de pessoas (cadastro, senha, recuperação, vínculo) vive aqui para os produtos de web, pagos ou grátis (ADR 0012, proposto). MixRoom e bahazar são clientes OIDC com emissor configurável e guardam só o `account_id` (na implantação da Arven Labs); o contrato para eles é o P-10, ainda aberto. Credenciais de máquina, identidades P2P e senhas de cifra no cliente ficam fora.

## Licença
AGPL-3.0 (ADR 0002).

## Status
Pré-projeto: governança (ruleset, `guard`, template de PR), o documento de design e, a partir da fatia 1 do site (PR #14), uma landing em `site/`, no ar em `arven-labs.github.io/arven/` desde 2026-12-07 (com `noindex`), que desde a fatia 1b (PR #36, 2026-12-08) lista os projetos com site no ar (TruthID e Warden) e leva a eles. Sem backend em execução. Ordem sugerida no `SPEC.md`: site mãe estático e docs dos projetos primeiro; portal de conta e cobrança só quando o primeiro produto for cobrar — gatilho disparado no ADR 0010 em 2026-12-17 (P-04/P-05 em aberto, com a direção registrada no ADR 0007 revisado em 2026-12-18).

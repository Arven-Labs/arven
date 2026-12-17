# arven: Visão geral

## O que é
Site mãe da Arven Labs e seu backend: conta, planos, cobrança e entitlements. Os produtos mantêm backends independentes e falam com este só por API; os sites dos produtos são estáticos (vitrine, instalação, docs). Entitlements são tokens assinados, verificáveis offline. Detalhes no `SPEC.md`.

## Stack
- **Site estático (`site/`):** Next.js com export estático (`next 16.4.6`, `react 19.3.1`, Node 24, JavaScript, `node --test`), igual ao `polis/web` mas sem servidor; publicado no GitHub Pages por Actions (`.github/workflows/site.yml`).
- **Backend (conta, cobrança, entitlements):** não decidida; o gatilho do ADR 0004 foi disparado no ADR 0010 em 2026-12-17 (o anchor/backup cifrado é o 1º produto pago), P-04 e P-05 abertos.

## Licença
AGPL-3.0 (ADR 0002).

## Status
Pré-projeto: governança (ruleset, `guard`, template de PR), o documento de design e, a partir da fatia 1 do site (PR #14), uma landing em `site/`, no ar em `arven-labs.github.io/arven/` desde 2026-12-07 (com `noindex`), que desde a fatia 1b (PR #36, 2026-12-08) lista os projetos com site no ar (TruthID e Warden) e leva a eles. Sem backend ainda. Ordem sugerida no `SPEC.md`: site mãe estático e docs dos projetos primeiro; portal de conta e cobrança só quando o primeiro produto for cobrar — gatilho disparado no ADR 0010 em 2026-12-17 (P-04/P-05 abertos).

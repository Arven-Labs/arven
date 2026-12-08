# 0006: Site mãe estático em Next.js (export), em `site/`, publicado no GitHub Pages por Actions

**Data:** 2026-12-07

## Contexto
O ADR 0004 decidiu que o site mãe sai **estático** (passo 2 da "Ordem sugerida" do `SPEC.md`): landing da organização, sem conta, sem cobrança, sem backend. Faltava decidir como construí-lo e onde ele roda. O dono quis o mesmo stack dos outros projetos (o único que usa Next é o `polis/web`) e uma primeira fatia sem o domínio `arvenhub.com`, porque a consulta de marca (P-03) segue aberta (ADR 0005).

## Decisão
- **Next.js com `output: "export"`**, em JavaScript, no diretório `site/` deste repo. Versões iguais às do `polis/web`: `next 16.4.6`, `react` e `react-dom 19.3.1`, Node 24. Testes com `node --test`, lendo o `out/` gerado de verdade.
- **Publicação no GitHub Pages por Actions** (`.github/workflows/site.yml`): build e teste em todo PR que toca `site/`; deploy só na `main` (push ou `workflow_dispatch`). `contents: read` no topo, e `pages: write` e `id-token: write` só no job `deploy`. Actions fixadas por SHA, `npm ci --ignore-scripts`, `timeout-minutes: 10`.
- **Fatia 1** (PR #14): uma landing em inglês, com `noindex`, na URL `https://arven-labs.github.io/arven/`. O prefixo `/arven` vem de `SITE_BASE_PATH` (`next.config.mjs`).
- **Fatia 1b** (PR #36, 2026-12-08): a landing passa a listar os projetos que **já têm site no ar** (hoje TruthID e Warden), com link para o site de cada um, e continua com `noindex`. A lista é um array em `site/app/page.js`; só entra projeto com site (o `usebolsai.com` do anchor é uma API, não site dele). As frases vêm dos próprios sites dos projetos (a do TruthID funde o eyebrow e o título; a do Warden é literal) e **a conferência é manual**: nada no CI prova que o link responde ou que a frase continua fiel. **Adicionar um projeto muda 4 lugares:** `page.js`, `URLS_PERMITIDAS_NO_PAYLOAD` em `tests/externos.mjs`, e as URLs escritas por extenso e o texto aprovado em `tests/pagina.test.mjs`.
- **Configurações do GitHub:** Pages com fonte "GitHub Actions"; ambiente `github-pages` só aceita deploy da `main`; `sha_pinning_required: true` no repo.
- **Fatia 2** (P-06, gatilho: consulta de marca): domínio `arvenhub.com`. O `SITE_BASE_PATH` fica vazio, o `noindex` sai e os testes passam a esperar caminhos sem `/arven/`.

## Alternativas descartadas
- **HTML e CSS escritos à mão, sem build:** zero dependência e nada para atualizar. Descartado porque o dono preferiu o stack dos outros projetos; o custo aceito é a superfície de npm (Next, React e 54 pacotes no lock, nenhum com script de instalação) e um passo de build.
- **Gerador diferente (Astro, Eleventy, VitePress):** não avaliados a fundo; exigiriam a avaliação de `padrao/dependencias-novas.md` de uma dependência que nenhum projeto já usa.
- **Deploy direto da pasta `/docs`:** sem workflow novo, mas o site iria ao ar sem build nem teste e o nome `docs` se confunde com `project/`.
- **Repo separado para o site:** isola o código futuro do backend, mas é mais um repo, e o `SPEC.md` chama este de "repo da plataforma".
- **Domínio próprio já na fatia 1:** poria "Arven" no `arvenhub.com` antes da consulta de marca.
- **`next` no servidor (`standalone`, como no polis):** exigiria hospedar um processo Node; o site não precisa de nada que dependa de servidor.

## Consequências
- O site não pode usar nada que precise de servidor (server actions, middleware, ISR, rotas dinâmicas sem `generateStaticParams`). Se o produto pedir isso, este ADR é substituído.
- O `basePath` `/arven` existe só até a fatia 2; ele é uma variável de ambiente no workflow, e os testes de prefixo precisam mudar junto.
- O Dependabot abre PRs de `npm` em `/site` (semanal, minor e patch agrupados; major em PR própria). O PR #25 (`next` 16.5.0) mostra que o `next` do site pode divergir do `polis/web`.
- **Limites dos testes:** o JavaScript do framework (`out/_next/**/*.js`) não é varrido pelos testes de recurso externo, porque traz URLs de mensagens de erro; o que carrega algo de fora é pego no HTML e no CSS. **Lista de URLs no payload (fatia 1b):** o detector aceita só a igualdade exata com as 3 URLs que a página emite (GitHub da organização e os 2 sites); um prefixo aceitaria `.../Arven-Labsevil`, e um subcaminho de `github.io` pode servir JS. Limite: a URL exata dentro de **qualquer** script inline passa, porque o payload não é analisado; o teste de links externos de `recursos.test.mjs` tem controle próprio com fixtures (S-2, PR #42), mas só varre `<a href="...">` com aspas duplas; link sem esse formato é recusado. O workflow, as permissões e o deploy não têm mutação possível: a prova deles é o run na `main` (Sessão 12).
- O ambiente `github-pages` nasceu restrito à `main` quando o Pages foi ativado; isso foi lido pela API, mas o comportamento padrão do GitHub não foi verificado em outras situações.
- A fatia 1 tem `noindex`: o site não aparece em buscadores até a fatia 2.

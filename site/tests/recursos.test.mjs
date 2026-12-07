import assert from "node:assert/strict";
import test from "node:test";
import { BASE, ler, listar } from "./helpers.mjs";

const TAGS_DE_RECURSO = /<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*>/g;
const ATRIBUTO = /\s(?:src|href|data)="([^"]*)"/g;

function recursos(html) {
  return (html.match(TAGS_DE_RECURSO) ?? []).flatMap((tag) =>
    [...tag.matchAll(ATRIBUTO)].map((m) => m[1]),
  );
}

const paginas = () => listar(".html");

test("há páginas e recursos para conferir (premissa dos testes abaixo)", () => {
  assert.ok(paginas().length >= 1, "nenhuma página em out/");
  assert.ok(recursos(ler("index.html")).length >= 1, "index.html não referencia nenhum recurso");
});

test("nenhuma página carrega script, folha, fonte ou imagem de fora", () => {
  const externos = paginas().flatMap((p) =>
    recursos(ler(p))
      .filter((r) => /^(https?:)?\/\//.test(r))
      .map((r) => `${p}: ${r}`),
  );
  assert.deepEqual(externos, []);
});

test("nenhuma folha de estilo importa ou referencia URL externa", () => {
  const externos = listar(".css").flatMap((c) => {
    const css = ler(c);
    return [...css.matchAll(/(?:@import\s+(?:url\()?|url\()\s*["']?(https?:)?\/\/[^)"'\s]+/g)].map(
      (m) => `${c}: ${m[0]}`,
    );
  });
  assert.deepEqual(externos, []);
});

test("todo recurso local começa com o prefixo /arven/", () => {
  const sem = paginas().flatMap((p) =>
    recursos(ler(p))
      .filter((r) => r.startsWith("/") && !r.startsWith("//") && !r.startsWith(`${BASE}/`))
      .map((r) => `${p}: ${r}`),
  );
  assert.deepEqual(sem, []);
});

test("o prefixo /arven/ aparece de fato nos recursos de index.html", () => {
  const comPrefixo = recursos(ler("index.html")).filter((r) => r.startsWith(`${BASE}/_next/`));
  assert.ok(comPrefixo.length >= 1, "nenhum recurso /arven/_next/ (SITE_BASE_PATH estava definido?)");
});

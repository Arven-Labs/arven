import assert from "node:assert/strict";
import test from "node:test";
import { ler, textoVisivel } from "./helpers.mjs";

const TEXTO =
  "Arven Open-source software, built in the open. " +
  "This site is a placeholder while the first products get ready. GitHub";

test("o título da aba é Arven", () => {
  assert.match(ler("index.html"), /<title>Arven<\/title>/);
});

test("há um único h1, e ele diz Arven", () => {
  const html = ler("index.html");
  // Conta o elemento, não a substring: o payload RSC repete o texto no HTML.
  assert.equal((html.match(/<h1[\s>]/g) ?? []).length, 1);
  assert.match(html, /<h1>Arven<\/h1>/);
});

test("o texto visível é exatamente o aprovado, nem mais nem menos", () => {
  assert.equal(textoVisivel(ler("index.html")), TEXTO);
});

test("o único link da página é o do GitHub da organização, com rel noopener", () => {
  const links = ler("index.html").match(/<a\s[^>]*>/g) ?? [];
  assert.equal(links.length, 1, `links encontrados: ${JSON.stringify(links)}`);
  assert.match(links[0], /href="https:\/\/github\.com\/Arven-Labs"/);
  assert.match(links[0], /rel="[^"]*noopener[^"]*"/);
});

test("a página pede para não ser indexada até a fatia 2", () => {
  assert.match(ler("index.html"), /<meta name="robots" content="[^"]*noindex[^"]*"\/?>/);
});

import assert from "node:assert/strict";
import test from "node:test";
import { INDEXAVEL, ler, textoVisivel } from "./helpers.mjs";

const ORG = "https://github.com/Arven-Labs";
const TRUTHID = "https://arven-labs.github.io/truthid/";
const WARDEN = "https://arven-labs.github.io/warden/";

// `textoVisivel` troca cada tag por um espaço: o ":" colado ao link aparece como " :".
// Na tela o texto é "TruthID: Self-sovereign identity. ...".
const TEXTO =
  "Arven Open-source software, built in the open. Projects " +
  "TruthID : Self-sovereign identity. Your keys, your identity, no company in the middle. " +
  "Warden : A personal AI agent that lives on your own devices. GitHub";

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

test("os links da página são, em ordem, TruthID, Warden e o GitHub da organização, cada um com rel noopener", () => {
  const links = ler("index.html").match(/<a\s[^>]*>/g) ?? [];
  const hrefs = links.map((l) => /href="([^"]*)"/.exec(l)?.[1]);
  assert.deepEqual(hrefs, [TRUTHID, WARDEN, ORG], `links encontrados: ${JSON.stringify(links)}`);
  const semNoopener = links.filter((l) => !/rel="[^"]*noopener[^"]*"/.test(l));
  assert.deepEqual(semNoopener, []);
});

test("cada projeto é um item de lista cujo link é o nome dele", () => {
  const html = ler("index.html");
  // Conta o elemento, não a substring: o payload RSC repete o texto.
  assert.equal((html.match(/<li[\s>]/g) ?? []).length, 2);
  assert.ok(html.includes(`<li><a href="${TRUTHID}" rel="noopener">TruthID</a>`));
  assert.ok(html.includes(`<li><a href="${WARDEN}" rel="noopener">Warden</a>`));
});

test("a página só deixa de pedir noindex quando SITE_INDEXABLE=1 (fatia 2)", () => {
  const noindex = /<meta name="robots" content="[^"]*noindex[^"]*"\/?>/.test(ler("index.html"));
  assert.equal(noindex, !INDEXAVEL);
});
